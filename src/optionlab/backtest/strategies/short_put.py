"""卖沽移仓策略（Short Put Rolling）。

规则摘要（详见 docs/options/glossary.md 与 config/options/backtest.yaml）：

1. 开仓：严格平值（ATM），|K - S| 最小，等距取 OTM。
2. 现金担保（Cash-Secured）：担保资金 = K × Multiplier × 张数，
   张数受 collateral_ratio × 可用资金约束。
3. 移仓（Roll Out）：到期前 N 个交易日，N 默认 5。
4. 目标月：下月（next month），优先标准合约（Standard Contract）。
5. 净贷记滚仓（Net Credit Roll）：若开启，从 ATM 逐档向上（Roll Up）
   提高行权价，找满足新仓权利金 >= 平旧仓成本 × (1+buffer) 的合约；
   下月不满足则向后展期到季月（Roll Out to quarterly）。
6. 分红：持仓期间不因分红移仓（hold_through_dividend）。
7. 无止损（纯日历移仓）。

注意：净贷记是滚仓当日现金流，不代表旧仓亏损被修复。
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from optionlab.backtest.config import BacktestConfig
from optionlab.backtest.contracts import (
    Contract,
    available_contracts,
    resolve_count,
    resolve_floor,
    select_atm,
    select_roll,
)
from optionlab.backtest.costs import TradeCost, calculate_cost


@dataclass
class Position:
    """当前持仓（Short Put）。"""

    contract: Contract
    contracts_count: int
    entry_date: pd.Timestamp
    entry_premium: float  # 开仓权利金总额（元）
    entry_cost: float = 0.0  # 开仓时支付的成本（手续费+滑点），计入首笔 pnl
    collateral: float = 0.0  # 现金担保（元）
    spot_at_entry: float = 0.0  # 开仓日标的 ETF 收盘价
    roll_count: int = 0  # 同一仓位已滚动次数


@dataclass
class TradeRecord:
    """逐笔记录。

    closed_ts_code / opened_ts_code 分别为平仓与开仓合约代码；
    closed_maturity / opened_maturity 为其到期日。移仓时两者属不同到期月。
    spot_at_roll / spot_at_entry 为移仓日与开仓日的标的 ETF 收盘价。
    """

    entry_date: str
    exit_date: str
    entry_strike: float
    exit_strike: float
    contracts_count: int
    entry_premium: float
    close_cost: float
    new_premium: float
    net_roll_cash_flow: float
    fee: float  # 该笔移仓的双边手续费（平旧仓 + 开新仓）
    slippage: float
    pnl: float
    roll_target: str
    entry_fee: float = 0.0  # 本批头寸开仓时付的手续费（平仓时计入其损益）
    spot_at_entry: float = 0.0
    spot_at_roll: float = 0.0
    closed_ts_code: str = ""
    opened_ts_code: str = ""
    closed_name: str = ""
    opened_name: str = ""
    closed_maturity: str = ""
    opened_maturity: str = ""


class ShortPutStrategy:
    """卖沽移仓策略实现。"""

    def __init__(self, config: BacktestConfig) -> None:
        """初始化策略。

        Args:
            config: 回测配置
        """
        self.config = config
        self.position: Position | None = None
        self._cash: float = config.backtest.capital
        self.trades: list[TradeRecord] = []
        self._roll_log: list[dict] = []
        self._etf: pd.DataFrame | None = None
        self._prepared: dict | None = None  # 预处理按日字典（回测提速用）
        self._settle_history: dict[str, pd.Series] = {}  # 合约 → 日期结算价序列（平仓兜底用）
        # 由引擎注入：{移仓日: 对应到期日}；用于排除移仓日已过的合约
        self.roll_dates: dict = {}

    @property
    def cash(self) -> float:
        """可用现金。"""
        return self._cash

    @cash.setter
    def cash(self, value: float) -> None:
        self._cash = value

    @property
    def equity(self) -> float:
        """当前权益 = 可用现金 + 冻结担保（Cash-Secured）。

        担保资金仍属账户所有，只是被冻结，因此计入权益；
        权利金收入已体现在现金增加中，不重复计入。
        """
        if self.position is None:
            return self.cash
        return self.cash + self.position.collateral

    def _available(self, trade_date: pd.Timestamp) -> pd.DataFrame:
        """取当日可交易合约。"""
        return available_contracts(
            daily=self._daily,
            contracts=self._contracts,
            trade_date=trade_date,
            call_put="P",
            min_settle=self.config.filters.min_settle,
            min_volume=self.config.filters.min_volume,
            min_open_interest=self.config.filters.min_open_interest,
            etf=self._etf,
            prepared=self._prepared,
        )

    def set_data(
        self, daily: pd.DataFrame, contracts: pd.DataFrame, etf: pd.DataFrame | None = None,
        prepared: dict | None = None,
    ) -> None:
        """注入行情数据（ETF 日线用于保证金公式的标的前收盘价）。

        prepared: 预处理按日字典，提供时 _available 直接按日取数。
        """
        self._daily = daily
        self._contracts = contracts
        self._etf = etf
        self._prepared = prepared
        # 结算价历史按需惰性构造：数据完整时 _settle_fallback 几乎不触发，
        # 提前为全部合约建 Series（2000+ 个）是纯浪费（实测占单次回测 1/3 耗时）。
        # 测试仍可直接注入 _settle_history 字典。

    def _floor_ratio(self, spot: float) -> float:
        """当前下限比例：动态开启时按标的价格算，否则用静态配置。"""
        floor_cfg = self.config.strategy.dynamic_floor
        if floor_cfg.enabled:
            return resolve_floor(spot, floor_cfg)
        return self.config.strategy.collateral_ratio

    def _contract_count(self, spot: float, collateral_per_contract: float) -> int:
        """开仓张数：下限张数（按价格查表或资金比例）受 80% 保证金上限约束。

        下限只保证最低仓位，不是硬顶；实际张数不得超过 80%  equity 能担保的张数。
        移仓时凑净贷记可在此下限之上加张数，上限同样是 80%（见 select_roll）。
        """
        fixed = resolve_count(spot, self.config.strategy.count_by_price)
        if fixed is None:
            fixed = int(
                self.equity * self._floor_ratio(spot) // collateral_per_contract
            )
        budget = self.equity * self.config.strategy.max_collateral_ratio
        cap = int(budget // collateral_per_contract)
        if self.config.strategy.max_contracts is not None:
            cap = min(cap, self.config.strategy.max_contracts)
        return min(fixed, cap)

    def _settle_fallback(self, ts_code: str, trade_date: pd.Timestamp) -> float | None:
        """合约当日无有效结算价时，取"当日及之前"的最近结算价兜底。

        只使用过去的数据，避免用到未来价格（前视偏差）。
        """
        series = self._settle_history.get(ts_code)
        if series is None and self._daily is not None and not self._daily.empty:
            # 惰性构造单个合约的结算价序列（仅兜底触发时执行）
            group = self._daily.loc[
                self._daily["ts_code"].eq(ts_code) & self._daily["settle"].notna()
            ].sort_values("trade_date")
            if not group.empty:
                series = pd.Series(
                    group["settle"].to_numpy(),
                    index=pd.to_datetime(group["trade_date"]),
                )
                self._settle_history[ts_code] = series
        past = series.loc[series.index <= trade_date] if series is not None else None
        price = float(past.iloc[-1]) if past is not None and not past.empty else None
        if price is None:
            print(
                f"[WARN] {trade_date.date()} {ts_code} 无当日行情且无历史结算价，"
                "无法兜底平仓成本"
            )
        else:
            print(
                f"[WARN] {trade_date.date()} {ts_code} 当日无有效行情，"
                f"按最近结算价 {price:.4f} 平仓"
            )
        return price

    def _has_future_roll(self, expiry, trade_date: pd.Timestamp) -> bool:
        """该到期月是否还有未来移仓日（严格晚于今天）。

        无未来移仓日的合约开仓后永远等不到移仓，会持有到数据末端。
        引擎未注入 roll_dates 时（如独立单测）不做过滤。
        """
        if not self.roll_dates:
            return True
        roll_days = [
            roll_day for roll_day, exp in self.roll_dates.items() if exp == expiry
        ]
        if not roll_days:
            # 到期日不在已加载日历内（如远月季月，数据尚未延伸到那个月）：
            # 引擎原本就不会为它生成移仓日，属于正常持有到期，不过滤。
            return True
        return max(roll_days) > trade_date

    def open_position(self, trade_date: pd.Timestamp, spot: float) -> None:
        """开仓：严格平值（ATM），现金担保。

        排除移仓日已过的到期月：这些合约开仓后永远等不到自己的移仓日，
        会一直持有到数据末端（正常首笔开仓在月初，不受影响）。
        """
        frame = self._available(trade_date)
        if self.roll_dates:
            valid_expiries = {
                exp for exp in frame["maturity_date"].unique()
                if self._has_future_roll(exp, trade_date)
            }
            if not valid_expiries:
                # 所有到期月的移仓日都已过，开仓后永远等不到移仓日
                return
            frame = frame[frame["maturity_date"].isin(valid_expiries)].copy()
        chosen = select_atm(
            frame,
            spot,
            prefer_standard=self.config.strategy.prefer_standard_contract,
            tie_break=self.config.strategy.tie_break,
            margin_buffer=self.config.strategy.margin_buffer,
            strike_offset=self.config.strategy.strike_offset,
        )
        if chosen is None:
            return
        count = self._contract_count(spot, chosen.collateral_per_contract)
        if count < 1:
            return
        premium = chosen.premium_per_contract * count
        cost = calculate_cost(premium, count, self.config.costs)
        collateral = chosen.collateral_per_contract * count
        # 开仓：现金担保被冻结（从可用现金扣除），权利金收入计入现金
        self.cash += premium - cost.total - collateral
        self.position = Position(
            contract=chosen,
            contracts_count=count,
            entry_date=trade_date,
            entry_premium=premium,
            entry_cost=cost.total,
            collateral=collateral,
            spot_at_entry=spot,
        )
        self._roll_log.append(
            {
                "date": trade_date.strftime("%Y-%m-%d"),
                "action": "OPEN",
                "strike": chosen.exercise_price,
                "maturity": chosen.maturity_date.strftime("%Y-%m-%d"),
                "count": count,
                "premium": premium,
                "net_cash_flow": premium - cost.total,
                "note": "ATM entry, strict |K-S| minimum",
            }
        )

    def roll_position(self, trade_date: pd.Timestamp, spot: float) -> None:
        """移仓（Roll Out）：平旧仓、开新仓，可选净贷记滚仓。"""
        if self.position is None:
            return
        pos = self.position
        frame = self._available(trade_date)

        # 买回旧仓（Buy to Close）
        old_row = frame[frame["ts_code"].eq(pos.contract.ts_code)]
        if old_row.empty:
            return
        close_settle = float(old_row["settle"].iloc[0])
        close_cost = close_settle * pos.contract.multiplier * pos.contracts_count
        close_tx_cost = calculate_cost(close_cost, pos.contracts_count, self.config.costs)

        # 出场规则（可选）：滚动次数上限 / 浮亏达初始权利金 N 倍
        # 触发则平仓离场，不再开新仓，防止"越救越深"。
        rules = self.config.strategy.exit_rules
        if rules.enabled:
            exit_reason = None
            if rules.max_rolls is not None and pos.roll_count >= rules.max_rolls:
                exit_reason = f"MAX_ROLLS({pos.roll_count})"
            if rules.stop_loss_premium_multiple is not None and pos.entry_premium > 0:
                loss = close_cost - pos.entry_premium
                if loss >= rules.stop_loss_premium_multiple * pos.entry_premium:
                    exit_reason = f"STOP_LOSS({rules.stop_loss_premium_multiple}x)"
            if exit_reason:
                # 出场规则触发时尚未释放担保，此处补释放
                self.cash += pos.collateral - close_cost - close_tx_cost.total
                self._finalize_no_roll(pos, trade_date, close_cost, close_tx_cost)
                return

        # 释放旧仓担保，支付平仓成本；旧仓已平，清空持仓
        # 此后 self.equity == self.cash，作为新仓张数的预算基数（避免重复计入旧担保）
        self.cash += pos.collateral - close_cost - close_tx_cost.total
        self.position = None

        # 依次尝试更远到期月：下月 → 季月 → 远季月（Roll Out 兜底）
        expiries = sorted(frame["maturity_date"].unique().tolist())
        candidates = [
            e for e in expiries
            if e > pos.contract.maturity_date and self._has_future_roll(e, trade_date)
        ]
        if not candidates:
            # 担保已在上方释放，此处只记录离场，不再重复释放
            self._finalize_no_roll(pos, trade_date, close_cost, close_tx_cost)
            return
        if not self.config.strategy.allow_quarterly_fallback:
            candidates = candidates[:1]  # 只允许下月

        new_contract: Contract | None = None
        new_count = 0
        roll_note = "Net Debit Roll (credit not achievable)"
        params = self.config.strategy.net_credit_roll
        if params.enabled:
            equity = self.equity
            for target in candidates:
                target_frame = frame[frame["maturity_date"].eq(target)].copy()
                new_contract, new_count = select_roll(
                    target_frame,
                    spot,
                    close_cost,
                    equity,
                    prefer_standard=self.config.strategy.prefer_standard_contract,
                    buffer=params.buffer,
                    max_steps=params.max_strike_steps,
                    min_collateral_ratio=self._floor_ratio(spot),
                    max_collateral_ratio=self.config.strategy.max_collateral_ratio,
                    fixed_count=resolve_count(spot, self.config.strategy.count_by_price),
                    margin_buffer=self.config.strategy.margin_buffer,
                    max_contracts=self.config.strategy.max_contracts,
                )
                if new_contract is not None:
                    direction = (
                        "Roll Up and Out"
                        if new_contract.exercise_price > pos.contract.exercise_price
                        else "Roll Down and Out"
                        if new_contract.exercise_price < pos.contract.exercise_price
                        else "Roll Out"
                    )
                    roll_note = f"Net Credit Roll ({direction})"
                    break
        target_frame = frame[frame["maturity_date"].eq(candidates[0])].copy()

        # 若净贷记不可达，退化为严格平值（仍受担保约束）
        if new_contract is None:
            new_contract = select_atm(
                target_frame,
                spot,
                prefer_standard=self.config.strategy.prefer_standard_contract,
                tie_break=self.config.strategy.tie_break,
                margin_buffer=self.config.strategy.margin_buffer,
            )
            if new_contract is not None:
                new_count = self._contract_count(spot, new_contract.collateral_per_contract)
                direction = (
                    "Roll Up and Out"
                    if new_contract.exercise_price > pos.contract.exercise_price
                    else "Roll Down and Out"
                    if new_contract.exercise_price < pos.contract.exercise_price
                    else "Roll Out"
                )
                roll_note = f"ATM {direction}, net debit accepted"

        if new_contract is None or new_count < 1:
            self._finalize_no_roll(pos, trade_date, close_cost, close_tx_cost)
            return

        new_premium = new_contract.premium_per_contract * new_count
        open_tx_cost = calculate_cost(new_premium, new_count, self.config.costs)
        new_collateral = new_contract.collateral_per_contract * new_count
        # 开新仓：冻结新担保，收新权利金
        self.cash += new_premium - open_tx_cost.total - new_collateral

        net_flow = new_premium - close_cost
        realized = pos.entry_premium - close_cost
        self.trades.append(
            TradeRecord(
                entry_date=pos.entry_date.strftime("%Y-%m-%d"),
                exit_date=trade_date.strftime("%Y-%m-%d"),
                entry_strike=pos.contract.exercise_price,
                exit_strike=new_contract.exercise_price,
                contracts_count=new_count,
                entry_premium=pos.entry_premium,
                close_cost=close_cost,
                new_premium=new_premium,
                net_roll_cash_flow=net_flow,
                fee=close_tx_cost.total + open_tx_cost.total,
                slippage=close_tx_cost.slippage + open_tx_cost.slippage,
                # 当期损益 = 开仓价 − 平仓价 − 该头寸开仓费 − 该头寸平仓费
                # 开新仓手续费属于下一批头寸的成本，不计入本期损益
                pnl=realized - pos.entry_cost - close_tx_cost.total,
                entry_fee=pos.entry_cost,
                roll_target=roll_note,
                spot_at_entry=pos.spot_at_entry,
                spot_at_roll=spot,
                closed_ts_code=pos.contract.ts_code,
                opened_ts_code=new_contract.ts_code,
                closed_name=pos.contract.name,
                opened_name=new_contract.name,
                closed_maturity=pos.contract.maturity_date.strftime("%Y-%m-%d"),
                opened_maturity=new_contract.maturity_date.strftime("%Y-%m-%d"),
            )
        )
        self._roll_log.append(
            {
                "date": trade_date.strftime("%Y-%m-%d"),
                "action": "ROLL",
                "strike": new_contract.exercise_price,
                "maturity": new_contract.maturity_date.strftime("%Y-%m-%d"),
                "count": new_count,
                "premium": new_premium,
                "net_cash_flow": net_flow,
                "note": roll_note,
            }
        )
        self.position = Position(
            contract=new_contract,
            contracts_count=new_count,
            entry_date=trade_date,
            entry_premium=new_premium,
            # 新仓的开仓费要传递下去，供本批头寸平仓时计入其当期损益
            entry_cost=open_tx_cost.total,
            collateral=new_contract.collateral_per_contract * new_count,
            spot_at_entry=spot,
            roll_count=pos.roll_count + 1,
        )

    def _finalize_no_roll(
        self,
        pos: Position,
        trade_date: pd.Timestamp,
        close_cost: float,
        tx: TradeCost,
    ) -> None:
        """无可用合约时平旧仓离场。"""
        realized = pos.entry_premium - close_cost - tx.total - pos.entry_cost
        self.trades.append(
            TradeRecord(
                entry_date=pos.entry_date.strftime("%Y-%m-%d"),
                exit_date=trade_date.strftime("%Y-%m-%d"),
                entry_strike=pos.contract.exercise_price,
                exit_strike=pos.contract.exercise_price,
                contracts_count=pos.contracts_count,
                entry_premium=pos.entry_premium,
                close_cost=close_cost,
                new_premium=0.0,
                net_roll_cash_flow=-close_cost,
                fee=tx.fee,
                slippage=tx.slippage,
                pnl=realized,
                entry_fee=pos.entry_cost,
                roll_target="NO ROLL - position closed",
                spot_at_entry=pos.spot_at_entry,
                closed_ts_code=pos.contract.ts_code,
                closed_name=pos.contract.name,
                closed_maturity=pos.contract.maturity_date.strftime("%Y-%m-%d"),
            )
        )
        # 本方法不释放担保——由调用方负责（roll_position 已在平仓时释放；
        # engine 到期强平路径须在调用前补释放）。
        self.position = None

    def close_final_position(self, trade_date: pd.Timestamp) -> None:
        """回测结束时按最后可得结算价平仓。"""
        if self.position is None:
            return
        pos = self.position
        frame = self._available(trade_date)
        row = frame[frame["ts_code"].eq(pos.contract.ts_code)]
        if not row.empty:
            settle = float(row["settle"].iloc[0])
        else:
            fallback = self._settle_fallback(pos.contract.ts_code, trade_date)
            if fallback is None:
                return  # 无价格可用，保留持仓待下次处理
            settle = fallback
        close_cost = settle * pos.contract.multiplier * pos.contracts_count
        tx = calculate_cost(close_cost, pos.contracts_count, self.config.costs)
        self.cash += pos.collateral - close_cost - tx.total
        realized = pos.entry_premium - close_cost - tx.total - pos.entry_cost
        self.trades.append(
            TradeRecord(
                entry_date=pos.entry_date.strftime("%Y-%m-%d"),
                exit_date=trade_date.strftime("%Y-%m-%d"),
                entry_strike=pos.contract.exercise_price,
                exit_strike=pos.contract.exercise_price,
                contracts_count=pos.contracts_count,
                entry_premium=pos.entry_premium,
                close_cost=close_cost,
                new_premium=0.0,
                net_roll_cash_flow=-close_cost,
                fee=tx.total,
                slippage=tx.slippage,
                pnl=realized,
                entry_fee=pos.entry_cost,
                roll_target="FINAL CLOSE",
                spot_at_entry=pos.spot_at_entry,
                closed_ts_code=pos.contract.ts_code,
                closed_name=pos.contract.name,
                closed_maturity=pos.contract.maturity_date.strftime("%Y-%m-%d"),
            )
        )
        self.position = None

    def trades_frame(self) -> pd.DataFrame:
        """逐笔记录转 DataFrame。"""
        if not self.trades:
            return pd.DataFrame()
        return pd.DataFrame([t.__dict__ for t in self.trades])

    def roll_log_frame(self) -> pd.DataFrame:
        """移仓日志转 DataFrame。"""
        if not self._roll_log:
            return pd.DataFrame()
        return pd.DataFrame(self._roll_log)
