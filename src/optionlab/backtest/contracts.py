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

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from optionlab.backtest.config import CountByPriceParams, DynamicFloorParams

STANDARD_MULTIPLIER = 10000.0


def resolve_floor(spot: float, config: DynamicFloorParams) -> float:
    """根据标的 ETF 价格计算动态下限比例（价格越高，下限越低）。

    band 模式按价格区间查表；formula 模式用 floor(K / price × 100) / 100。

    Args:
        spot: 标的 ETF 收盘价
        config: 动态下限配置

    Returns:
        下限比例（0~1）。

    Raises:
        ValueError: 动态下限未启用、无档位、价格非正或模式未知。
    """
    if not config.enabled:
        raise ValueError("动态下限未启用")
    if config.mode == "band":
        if not config.bands:
            raise ValueError("band 模式下 bands 不可为空")
        for band in config.bands:
            if spot < band.upper:
                return band.ratio
        return config.bands[-1].ratio
    if config.mode == "formula":
        if spot <= 0:
            raise ValueError("标的价格必须为正")
        if config.formula_type == "reciprocal":
            # 旧行为：floor(K / price × 100) / 100，保持历史回测可复现
            return math.floor(config.formula_k / spot * 100) / 100.0
        x = spot / config.formula_ref
        c = config.formula_c
        lam = config.formula_lambda
        if config.formula_type == "constant":
            return c
        if config.formula_type == "rational":
            # c / (1 + λx)：双曲线衰减，介于线性与幂律之间
            return c / (1 + lam * x)
        if config.formula_type == "exponential":
            # c·exp(−λx)：等比衰减，无分段无截断
            return c * math.exp(-lam * x)
        if config.formula_type == "power":
            # c/(1+x)^α：幂律长尾，x=0 时为 c，天然有界（纯 x^(−α) 在 x<1 会爆）
            return c / (1 + x) ** config.formula_alpha
        if config.formula_type == "logistic":
            # c / (1 + exp(λ(x−x₀)))：S 型，前缓后陡
            # 指数项溢出防护：λ(x−x₀)>700 时 exp 溢出，此时分母极大、结果≈0
            z = lam * (x - config.formula_x0)
            return c / (1 + math.exp(z)) if z < 700 else 0.0
        if config.formula_type == "gompertz":
            # c·exp(−b·exp(λ(x−x₀)))：非对称 S 型，下降快尾部慢
            # 指数项溢出防护：λ(x−x₀)>700 时内层 exp 溢出，结果≈0
            z = lam * (x - config.formula_x0)
            return c * math.exp(-config.formula_b * math.exp(z)) if z < 700 else 0.0
        if config.formula_type == "probit":
            # c·(1−Φ(λ(x−x₀)))：薄尾对称 S 型
            z = lam * (x - config.formula_x0)
            return c * 0.5 * math.erfc(z / math.sqrt(2))
        raise ValueError(f"未知 formula_type: {config.formula_type}")
    raise ValueError(f"未知动态下限模式: {config.mode}")


def resolve_count(spot: float, config: CountByPriceParams) -> int | None:
    """按标的价格区间查表返回固定张数。

    Args:
        spot: 标的 ETF 收盘价
        config: 按价格定张数配置

    Returns:
        张数；配置未启用或表为空时返回 None（回退到资金比例计算）。
    """
    if not config.enabled or not config.bands:
        return None
    for band in config.bands:
        if spot < band.upper:
            return band.count
    return config.bands[-1].count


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
    pre_settle: float = 0.0  # 合约前结算价（元/份）
    spot_pre_close: float = 0.0  # 标的前收盘价（元）
    margin_buffer: float = 0.0  # 券商上浮比例（如 0.2 = 在交易所基础上下浮 20%）

    @property
    def premium_per_contract(self) -> float:
        """每张合约的权利金（元）。"""
        return self.settle * self.multiplier

    @property
    def collateral_per_contract(self) -> float:
        """每张合约的开仓保证金（元），按上交所 ETF 期权公式。

        认沽义务仓开仓保证金 =
            min[前结算价 + max(12%×标的前收盘价 − 认沽虚值, 7%×行权价), 行权价] × 合约单位
        认沽虚值 = max(标的前收盘价 − 行权价, 0)
        来源：上海证券交易所期权交易规则（ETF 期权保证金），参数 12%/7% 可调整。

        券商通常在交易所标准上上浮，margin_buffer 为上浮比例（0.2 即上浮 20%）。
        当缺少 pre_settle/spot_pre_close 时（如合成测试数据）退化为名义市值 K×乘数，
        保证向后兼容。参数 12%/7% 来自上交所现行规则，可按规则调整。
        """
        buffer = 1.0 + self.margin_buffer
        if self.pre_settle <= 0 or self.spot_pre_close <= 0:
            return self.exercise_price * self.multiplier * buffer
        k = self.exercise_price
        s_prev = self.spot_pre_close
        if self.call_put == "P":
            otm = max(s_prev - k, 0.0)
            per_share = min(
                self.pre_settle + max(0.12 * s_prev - otm, 0.07 * k), k
            )
        else:
            otm = max(k - s_prev, 0.0)
            per_share = self.pre_settle + max(0.12 * s_prev - otm, 0.12 * s_prev)
        return per_share * self.multiplier * buffer

    def moneyness(self, spot: float) -> float:
        """价内外程度：K/S - 1。负为 OTM，正为 ITM（认沽）。"""
        return self.exercise_price / spot - 1.0


def is_standard(name: str, multiplier: float) -> bool:
    """判断是否为标准合约（未进行分红调整）。"""
    return "A" not in name.upper() and multiplier == STANDARD_MULTIPLIER


def frame_to_contracts(
    frame: pd.DataFrame, name_column: str = "name", margin_buffer: float = 0.0
) -> list[Contract]:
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
                pre_settle=float(getattr(row, "pre_settle", 0.0) or 0.0),
                spot_pre_close=float(getattr(row, "spot_pre_close", 0.0) or 0.0),
                margin_buffer=margin_buffer,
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
    etf: pd.DataFrame | None = None,
    prepared: dict | None = None,
) -> pd.DataFrame:
    """取某交易日可交易的合约，已完成流动性过滤。

    prepared: 预处理的按日字典 {date: 已merge已过滤的合约DataFrame}；
        提供时直接按日 O(1) 取数，跳过全表扫描/merge/过滤。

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
        etf: ETF 日线（含 date/pre_close），用于算标的前收盘价与保证金

    Returns:
        合并后的 DataFrame，含 name/opt_multiplier/settle 等列。
    """
    ts = pd.Timestamp(trade_date)
    if prepared is not None:
        # 预处理缓存已含 P 腿 + 流动性过滤 + spot_pre_close，直接按日取
        day = prepared.get(ts)
        if day is None:
            return pd.DataFrame(columns=["ts_code", "settle", "exercise_price", "maturity_date"])
        return day

    day = daily.loc[daily["trade_date"].eq(ts)].copy()
    if day.empty:
        # 返回带列的空帧，避免调用方 frame["ts_code"] 抛 KeyError
        return day.iloc[0:0]
    if etf is not None and not etf.empty:
        prev_close = etf.loc[etf["date"].eq(ts), "pre_close"]
        if not prev_close.empty:
            day["spot_pre_close"] = float(prev_close.iloc[0])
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
    margin_buffer: float = 0.0,
    strike_offset: int = 0,
) -> Contract | None:
    """选择严格平值合约（ATM, At-the-Money）。

    取 |K - S| 最小的合约；等距时按 tie_break 决定（otm 取 K < S）。
    若 prefer_standard 为 True，标准合约优先（仅在标准合约存在时）。

    Args:
        frame: available_contracts 返回的候选表
        spot: 标的收盘价
        prefer_standard: 标准合约优先
        tie_break: 等距时的取向，"otm" 或 "itm"
        strike_offset: 选约偏移档数，正数表示选更虚值的 put（K 更低）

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
    if strike_offset > 0:
        # 虚值 put：从低于 spot 的行权价中取第 offset 档（按距 spot 由近到远）
        otm_candidates = candidates[candidates["exercise_price"] < spot].copy()
        if otm_candidates.empty:
            return None
        otm_candidates["distance"] = (spot - otm_candidates["exercise_price"]).abs()
        levels = sorted(otm_candidates["distance"].round(6).unique())
        if strike_offset > len(levels):
            return None
        target_dist = levels[strike_offset - 1]
        closest = otm_candidates[
            otm_candidates["distance"].round(6).eq(target_dist)
        ].copy()
    else:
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
    return frame_to_contracts(
        closest[closest["ts_code"].eq(chosen["ts_code"])],
        margin_buffer=margin_buffer,
    )[0]


def select_roll(
    frame: pd.DataFrame,
    spot: float,
    close_cost: float,
    collateral_budget: float,
    prefer_standard: bool = True,
    buffer: float = 0.0,
    max_steps: int = 12,
    min_collateral_ratio: float = 0.3,
    max_collateral_ratio: float = 0.8,
    fixed_count: int | None = None,
    margin_buffer: float = 0.0,
    max_contracts: int | None = None,
) -> tuple[Contract | None, int]:
    """净贷记滚仓（Net Credit Roll / Roll Up and Out）。

    张数在现金担保（Cash-Secured）区间内确定：
        N_min = floor(equity × min_ratio ÷ K × Multiplier)   保底仓位
        N_max = floor(equity × max_ratio ÷ K × Multiplier)   张数硬顶
        N_need = ceil(平仓成本 × (1+buffer) ÷ 每张权利金)
        N = min(max(N_min, N_need), N_max)

    上涨时平仓成本极低，N_need 很小，取 N_min 保底仓位；
    下跌时 N_need 上升，在区间内加张数凑净贷记，不超 N_max。

    注意：净贷记是滚仓当日现金流，不代表旧仓亏损被修复。

    Args:
        frame: 候选合约表（已限定目标到期月）
        spot: 标的收盘价
        close_cost: 买回旧仓总成本（元）
        collateral_budget: 当前权益（用于计算上下限）
        prefer_standard: 标准合约优先
        buffer: 权利金缓冲比例
        max_steps: 最多向上试多少档
        min_collateral_ratio: 担保下限比例
        max_collateral_ratio: 担保上限比例
        fixed_count: 保底张数（按价格定张数时传入），非硬顶；
            凑净贷记不足时可在其上加张数，但不超过资金硬顶。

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
    contracts = frame_to_contracts(candidates, margin_buffer=margin_buffer)
    if not contracts:
        return None, 0

    # 从最接近平值的合约开始，逐档向上（提高行权价 = Roll Up）
    start = min(range(len(contracts)), key=lambda i: abs(contracts[i].exercise_price - spot))
    required = close_cost * (1.0 + buffer)
    for idx in range(start, min(start + max_steps + 1, len(contracts))):
        contract = contracts[idx]
        per_collateral = contract.collateral_per_contract
        n_max = int(collateral_budget * max_collateral_ratio // per_collateral)
        if max_contracts is not None:
            n_max = min(n_max, max_contracts)
        if n_max < 1:
            continue
        if fixed_count is not None:
            # 按价格定张数是保底，不是硬顶；凑净贷记时在其上加到资金硬顶。
            n_min = fixed_count
        else:
            n_min = int(collateral_budget * min_collateral_ratio // per_collateral)
        # 凑净贷记所需张数
        n_need = int(-(-required // contract.premium_per_contract))
        # 区间内取：保底与所需取大，不超硬顶
        count = min(max(n_min, n_need), n_max)
        if count >= 1 and contract.premium_per_contract * count >= required:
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
