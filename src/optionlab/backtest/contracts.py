"""合约表示与选择逻辑。

术语：ATM（平值）、OTM（虚值）、ITM（实值）、Premium（权利金）、
Contract Multiplier（合约乘数）、Standard / Adjusted Contract（标准/调整合约）。

调整合约（分红后）的特征：
- 名称带 A 后缀（如 "300ETF沽1月4540A"）
- opt_multiplier ≠ 10000
- 行权价被缩放（非 0.1 整数倍）

选约规则：
1. 标准合约优先（prefer_standard_contract）
2. 严格平值：|K - S| 最小，等距时取 OTM
3. 净贷记滚仓：Roll Up and Out，逐档提高行权价
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

STANDARD_MULTIPLIER = 10000.0


@dataclass(frozen=True)
class Contract:
    """单个期权合约的精简表示。

    Attributes:
        ts_code: 合约代码
        exercise_price: 行权价 (Strike Price)
        multiplier: 合约乘数 (Contract Multiplier)
        maturity_date: 到期日
        settle: 结算价 (Premium per share)
        volume: 成交量
        open_interest: 持仓量 (OI)
        is_standard: 是否标准合约（无分红调整）
        call_put: C 或 P
    """

    ts_code: str
    exercise_price: float
    multiplier: float
    maturity_date: pd.Timestamp
    settle: float
    volume: float
    open_interest: float
    is_standard: bool
    call_put: str = "P"
    name: str = ""  # 合约名称，如"创业板ETF沽10月2300"

    @property
    def premium_per_contract(self) -> float:
        """每张合约的权利金（元）。"""
        return self.settle * self.multiplier

    @property
    def collateral_per_contract(self) -> float:
        """每张合约的现金担保（元）。"""
        return self.exercise_price * self.multiplier

    def moneyness(self, spot: float) -> float:
        """价内外程度：K/S - 1。负为 OTM，正为 ITM（认沽）。"""
        return self.exercise_price / spot - 1.0


def is_standard(name: str, multiplier: float) -> bool:
    """判断是否为标准合约（未进行分红调整）。"""
    return "A" not in name.upper() and multiplier == STANDARD_MULTIPLIER


def frame_to_contracts(frame: pd.DataFrame, name_column: str = "name") -> list[Contract]:
    """把合并后的行情表转为 Contract 列表。

    Args:
        frame: 含 ts_code/exercise_price/opt_multiplier/maturity_date/
            settle/vol/oi/call_put 列的 DataFrame。
        name_column: 合约名称列名，用于判断标准/调整合约。

    Returns:
        Contract 列表，按行权价升序。
    """
    if frame.empty:
        return []
    result: list[Contract] = []
    for row in frame.itertuples(index=False):
        name = getattr(row, name_column, "")
        result.append(
            Contract(
                ts_code=str(row.ts_code),
                exercise_price=float(row.exercise_price),
                multiplier=float(row.opt_multiplier),
                maturity_date=pd.Timestamp(row.maturity_date),
                settle=float(row.settle),
                volume=float(row.vol),
                open_interest=float(row.oi),
                is_standard=is_standard(str(name), float(row.opt_multiplier)),
                call_put=str(row.call_put),
                name=str(name),
            )
        )
    return sorted(result, key=lambda c: c.exercise_price)


def available_contracts(
    daily: pd.DataFrame,
    contracts: pd.DataFrame,
    trade_date: pd.Timestamp,
    call_put: str = "P",
    min_settle: float = 0.0001,
    min_volume: float = 1.0,
    min_open_interest: float = 1.0,
) -> pd.DataFrame:
    """取某交易日可交易的合约，已完成流动性过滤。

    过滤掉 settle=0（到期归零）、零成交、零持仓的合约。
    保留标准/调整合约信息，由后续选约函数决定优先级。

    Args:
        daily: 期权日线（日期已归一）
        contracts: 合约主表（日期已归一）
        trade_date: 交易日
        call_put: C 或 P
        min_settle: 最小结算价
        min_volume: 最小成交量
        min_open_interest: 最小持仓量

    Returns:
        合并后的 DataFrame，含 name/opt_multiplier/settle 等列。
    """
    day = daily.loc[daily["trade_date"].eq(pd.Timestamp(trade_date))].copy()
    if day.empty:
        return pd.DataFrame()
    merged = day.merge(
        contracts[
            [
                "ts_code",
                "name",
                "call_put",
                "exercise_price",
                "opt_multiplier",
                "maturity_date",
            ]
        ],
        on="ts_code",
        how="inner",
        validate="many_to_one",
    )
    merged = merged.loc[merged["call_put"].eq(call_put)]
    merged = merged.loc[
        merged["settle"].ge(min_settle)
        & merged["vol"].ge(min_volume)
        & merged["oi"].ge(min_open_interest)
        & merged["exercise_price"].notna()
        & merged["maturity_date"].notna()
    ]
    return merged.reset_index(drop=True)


def select_atm(
    frame: pd.DataFrame,
    spot: float,
    prefer_standard: bool = True,
    tie_break: str = "otm",
) -> Contract | None:
    """选择严格平值合约（ATM, At-the-Money）。

    取 |K - S| 最小的合约；等距时按 tie_break 决定（otm 取 K < S）。
    若 prefer_standard 为 True，标准合约优先（仅在标准合约存在时）。

    Args:
        frame: available_contracts 返回的候选表
        spot: 标的收盘价
        prefer_standard: 标准合约优先
        tie_break: 等距时的取向，"otm" 或 "itm"

    Returns:
        选中的 Contract，无候选时返回 None。
    """
    if frame.empty:
        return None
    candidates = frame.copy()
    if prefer_standard:
        standard = candidates[
            ~candidates["name"].str.contains("A", case=False, na=False)
            & candidates["opt_multiplier"].eq(STANDARD_MULTIPLIER)
        ]
        if not standard.empty:
            candidates = standard
    candidates["distance"] = (candidates["exercise_price"] - spot).abs()
    min_distance = candidates["distance"].min()
    # 浮点容差：2.20-2.10 与 2.30-2.20 存在表示误差，需视为等距
    tolerance = 1e-9 * max(1.0, abs(spot))
    closest = candidates[candidates["distance"].le(min_distance + tolerance)].copy()
    if len(closest) > 1:
        if tie_break == "otm":
            otm = closest[closest["exercise_price"] < spot]
            if not otm.empty:
                closest = otm
        else:
            itm = closest[closest["exercise_price"] > spot]
            if not itm.empty:
                closest = itm
    chosen = closest.sort_values("oi", ascending=False).iloc[0]
    return frame_to_contracts(closest[closest["ts_code"].eq(chosen["ts_code"])])[0]


def select_roll(
    frame: pd.DataFrame,
    spot: float,
    close_cost: float,
    collateral_budget: float,
    prefer_standard: bool = True,
    buffer: float = 0.0,
    max_steps: int = 12,
) -> tuple[Contract | None, int]:
    """净贷记滚仓（Net Credit Roll / Roll Up and Out）。

    张数由现金担保（Cash-Secured）预算决定，与开仓一致：
        N = floor(collateral_budget ÷ K × Multiplier)
    净贷记只作校验条件：从平值起逐档提高行权价（Roll Up），
    找第一个"满额张数下权利金 >= 平仓成本 × (1+buffer)"的合约。

    这样上涨时平仓成本极低，满额张数自然满足净贷记，仓位不缩水；
    下跌时通过提高行权价凑足权利金，仍保持净贷记。

    注意：净贷记是滚仓当日现金流，不代表旧仓亏损被修复。

    Args:
        frame: 候选合约表（已限定目标到期月）
        spot: 标的收盘价
        close_cost: 买回旧仓总成本（元）
        collateral_budget: 可用担保预算（元）
        prefer_standard: 标准合约优先
        buffer: 权利金缓冲比例
        max_steps: 最多向上试多少档

    Returns:
        (选中的合约, 张数)；找不到满足条件的返回 (None, 0)。
    """
    if frame.empty:
        return None, 0
    candidates = frame.copy()
    if prefer_standard:
        standard = candidates[
            ~candidates["name"].str.contains("A", case=False, na=False)
            & candidates["opt_multiplier"].eq(STANDARD_MULTIPLIER)
        ]
        if not standard.empty:
            candidates = standard
    contracts = frame_to_contracts(candidates)
    if not contracts:
        return None, 0

    # 从最接近平值的合约开始，逐档向上（提高行权价 = Roll Up）
    start = min(range(len(contracts)), key=lambda i: abs(contracts[i].exercise_price - spot))
    required = close_cost * (1.0 + buffer)
    for idx in range(start, min(start + max_steps + 1, len(contracts))):
        contract = contracts[idx]
        # 张数由担保预算决定（与开仓一致），不由权利金反推
        count = int(collateral_budget // contract.collateral_per_contract)
        if count < 1:
            continue
        # 净贷记只作校验：满额张数下权利金是否覆盖平仓成本
        if contract.premium_per_contract * count >= required:
            return contract, count
    return None, 0


def target_expiry(
    expiries: list[pd.Timestamp], current: pd.Timestamp, allow_quarterly: bool = True
) -> pd.Timestamp | None:
    """确定移仓目标到期月：下月（next month），不可用时取季月。

    Args:
        expiries: 当日挂牌的到期日列表（已排序）
        current: 当前持仓到期日
        allow_quarterly: 是否允许向后展期到季月

    Returns:
        目标到期日，无可用时返回 None。
    """
    later = [e for e in sorted(expiries) if e > current]
    if not later:
        return None
    # 始终优先下月；季月兜底在策略层的 select_roll 失败后处理
    return later[0]
