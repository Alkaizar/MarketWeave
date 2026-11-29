"""多腿期权策略回测引擎（通用框架）。

与卖沽引擎同节奏：每月在移仓日平旧组合、开新组合，机械滚动。
支持任意腿组合（方向 × 档位 × long/short），覆盖备兑/双卖/铁鹰/价差/跨式等。

权益口径：cash + Σ空腿担保 − Σ多腿市值（多腿权利金开仓时已付，不重复计）。
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from optionlab.backtest.config import BacktestConfig
from optionlab.backtest.contracts import Contract, available_contracts, frame_to_contracts
from optionlab.backtest.costs import calculate_cost
from optionlab.backtest.engine import _roll_dates, _spot_on
from optionlab.backtest.metrics import Performance, compute_performance
from optionlab.config import load_config
from optionlab.io.loaders import (
    load_option_contracts,
    load_option_daily,
    load_underlying,
)


@dataclass
class LegSpec:
    """一条腿的定义。

    moneyness 支持：
      ATM / OTM1~OTM4 / ITM1 —— 按行权价距离排序的档位
      OTMPCT:5 —— 虚值 5%（按标的价格百分比，跨标的可比）
    price_adjust —— 按标的价格动态调整档位，格式 (阈值, 高价位moneyness)：
      例如 (3.5, "OTMPCT:10") 表示 spot > 3.5 时该腿改取虚值 10%
    """

    call_put: str  # "P" 或 "C"
    moneyness: str
    direction: str  # "short" 或 "long"
    weight: float = 1.0  # 该腿张数相对基准的倍数（支持浮点比例，如 1.5）
    price_adjust: tuple[float, str] | None = None  # (价格阈值, 高价时档位)
    weight_schedule: list[tuple[float, float]] | None = None
    # 按标的价格分档取权重：[(价格上界, 权重), ...]，按 spot 落在哪个区间取。
    # 例如 [(2.5, 3.0), (3.5, 2.0), (999, 1.0)] 表示低价卖沽 3 张、高价 1 张。


@dataclass
class MultiLegConfig:
    """多腿策略配置。"""

    name: str
    legs: list[LegSpec]
    capital_ratio: float = 0.8  # 空腿担保预算占权益上限
    hold_underlying: bool = False  # 是否持有 ETF 现货（备兑/保护性看跌）


@dataclass
class PositionLeg:
    """已开仓的一条腿。"""

    contract: Contract
    direction: str
    count: int
    entry_premium: float  # 每张权利金（元）
    collateral: float  # 每张担保（空腿；多腿为 0）
    settle: float = 0.0  # 开仓时结算价
    current_settle: float = 0.0  # 当日结算价（逐日更新，用于多腿市值）
    entry_cost: float = 0.0  # 开仓成本（计入已实现损益）


@dataclass
class MultiLegResult:
    """回测结果。"""

    config: MultiLegConfig
    equity_curve: pd.DataFrame
    trades: pd.DataFrame
    performance: Performance
    cash: float
    n_rolls: int = 0


def _pick_contract(
    frame: pd.DataFrame, spot: float, call_put: str, moneyness: str
) -> Contract | None:
    """按 call_put + 档位选合约。

    档位以"与标的价的距离"排序：认沽 OTM = 行权价 < spot 且最接近；
    认购 OTM = 行权价 > spot 且最接近。ATM = 最接近 spot。
    """
    sub = frame[frame["call_put"].eq(call_put)].copy()
    if sub.empty:
        return None
    sub["dist"] = (sub["exercise_price"] - spot).abs()

    # OTMPCT:X —— 取虚值程度最接近 X% 的合约（跨标的可比）
    if moneyness.startswith("OTMPCT:"):
        pct = float(moneyness.split(":", 1)[1]) / 100.0
        if call_put == "P":
            sub = sub[sub["exercise_price"] < spot].copy()
            sub["target_dist"] = (spot - sub["exercise_price"]) / spot
        else:
            sub = sub[sub["exercise_price"] > spot].copy()
            sub["target_dist"] = (sub["exercise_price"] - spot) / spot
        if sub.empty:
            return None
        chosen = (sub["target_dist"] - pct).abs().idxmin()
        contracts = frame_to_contracts(sub.loc[[chosen]])
        return contracts[0] if contracts else None

    # OTM:N —— 第 N 近的虚值档
    if moneyness.startswith("OTM") and moneyness[3:].isdigit():
        n = int(moneyness[3:])
        if call_put == "P":
            sub = sub[sub["exercise_price"] < spot].sort_values("dist")
        else:
            sub = sub[sub["exercise_price"] > spot].sort_values("dist")
        sub = sub.iloc[n - 1:]
    elif moneyness == "ATM":
        pass
    elif moneyness == "ITM1":
        if call_put == "P":
            sub = sub[sub["exercise_price"] > spot]
        else:
            sub = sub[sub["exercise_price"] < spot]
    if sub.empty:
        return None
    chosen = sub.sort_values("dist").iloc[0]
    contracts = frame_to_contracts(sub.loc[[chosen.name]])
    return contracts[0] if contracts else None


def _collateral_per_contract(
    contract: Contract, spot_pre_close: float, buffer: float = 0.2
) -> float:
    """上交所 ETF 期权义务仓开仓保证金 + 券商上浮。

    依据《股票期权试点风险控制管理办法》第十五条：
      认购 = [前结算价 + Max(12%×标的前收 − 认购虚值, 7%×标的前收)] × 合约单位
      认沽 = Min[前结算价 + Max(12%×标的前收 − 认沽虚值, 7%×行权价), 行权价] × 合约单位
    两者关键差异：认沽有 Min(行权价) 上限，认购没有；且下限项认沽用 7%×K、认购用 7%×S。
    本函数不设 Min 上限于认购——早期版本误加，已按官方公式修正。
    """
    k = contract.exercise_price
    if contract.call_put == "P":
        otm = max(spot_pre_close - k, 0.0)
        margin = min(
            contract.settle + max(0.12 * spot_pre_close - otm, 0.07 * k), k
        )
    else:
        otm = max(k - spot_pre_close, 0.0)
        margin = contract.settle + max(
            0.12 * spot_pre_close - otm, 0.07 * spot_pre_close
        )
    return margin * contract.multiplier * (1 + buffer)


def run_multileg_backtest(
    cfg: BacktestConfig,
    strategy: MultiLegConfig,
    start: str | None = None,
    end: str | None = None,
) -> MultiLegResult:
    """跑一条多腿策略。"""
    project_config = load_config()
    symbol = cfg.backtest.symbol
    etf = load_underlying(project_config, symbol)
    contracts = load_option_contracts(project_config, symbol)
    daily = load_option_daily(project_config, symbol)
    if start:
        etf = etf[etf["date"].ge(pd.to_datetime(start, format="%Y%m%d"))].copy()
    if end:
        etf = etf[etf["date"].le(pd.to_datetime(end, format="%Y%m%d"))].copy()
    etf = etf.reset_index(drop=True)
    if etf.empty:
        raise ValueError(f"{symbol} 回测区间无 ETF 行情")
    daily = daily.loc[
        daily["trade_date"].ge(etf["date"].min())
        & daily["trade_date"].le(etf["date"].max())
    ].copy()

    # 预构建 settle 查找表 (ts_code, trade_date) → settle，避免逐日重复过滤全量 DataFrame
    settle_lookup: dict[tuple[str, pd.Timestamp], float] = {
        (row.ts_code, pd.Timestamp(row.trade_date)): float(row.settle)
        for row in daily.itertuples(index=False)
        if pd.notna(row.settle)
    }

    roll_map = _roll_dates(etf, contracts, cfg.strategy.roll_days_before_expiry)
    dates = sorted(etf["date"].dropna().unique())
    first_option_date = next(
        (
            pd.Timestamp(d)
            for d in dates
            if not available_contracts(
                daily, contracts, pd.Timestamp(d), "P",
                cfg.filters.min_settle, cfg.filters.min_volume, cfg.filters.min_open_interest,
            ).empty
        ),
        None,
    )
    if first_option_date is None:
        raise ValueError(f"{symbol} 区间内无可用期权合约")

    capital = cfg.backtest.capital
    cash = capital
    positions: list[PositionLeg] = []
    underlying_shares = 0
    underlying_cost = 0.0
    equity_rows: list[dict] = []
    trade_rows: list[dict] = []
    n_rolls = 0

    def current_spot(date: pd.Timestamp) -> tuple[float | None, float]:
        sp = _spot_on(etf, date)
        pre = 0.0
        row = etf.loc[etf["date"].eq(date), "pre_close"]
        if not row.empty:
            pre = float(row.iloc[0]) or sp or 0.0
        return sp, pre

    def close_all(date: pd.Timestamp, reason: str) -> None:
        nonlocal cash, positions, underlying_shares, underlying_cost
        for leg in positions:
            settle = settle_lookup.get(
                (leg.contract.ts_code, date), leg.current_settle
            )
            premium = settle * leg.contract.multiplier * leg.count
            cost = calculate_cost(premium, leg.count, cfg.costs)
            if leg.direction == "short":
                cash += leg.collateral * leg.count - premium - cost.total
                pnl = leg.entry_premium * leg.count - premium - cost.total - leg.entry_cost
            else:
                cash += premium - cost.total
                pnl = premium - leg.entry_premium * leg.count - cost.total - leg.entry_cost
            trade_rows.append(
                {
                    "date": date.strftime("%Y-%m-%d"),
                    "reason": reason,
                    "strategy": strategy.name,
                    "leg": f"{leg.contract.call_put}@{leg.contract.exercise_price:g}",
                    "direction": leg.direction,
                    "count": leg.count,
                    "pnl": pnl,
                    "fee": cost.fee,
                }
            )
        positions = []
        if underlying_shares:
            sp, _ = current_spot(date)
            if sp is not None:
                proceeds = underlying_shares * sp
                cash += proceeds
                trade_rows.append(
                    {
                        "date": date.strftime("%Y-%m-%d"),
                        "reason": reason,
                        "strategy": strategy.name,
                        "leg": "UNDERLYING",
                        "direction": "long",
                        "count": underlying_shares,
                        "pnl": proceeds - underlying_cost,
                        "fee": 0.0,
                    }
                )
                underlying_shares = 0
                underlying_cost = 0.0

    def open_combo(date: pd.Timestamp, spot: float, pre_close: float) -> None:
        nonlocal cash, positions, underlying_shares, underlying_cost
        frame_p = available_contracts(
            daily, contracts, date, "P",
            cfg.filters.min_settle, cfg.filters.min_volume, cfg.filters.min_open_interest,
            etf=etf,
        )
        frame_c = available_contracts(
            daily, contracts, date, "C",
            cfg.filters.min_settle, cfg.filters.min_volume, cfg.filters.min_open_interest,
            etf=etf,
        )
        # 张数：用权益 × capital_ratio 作担保预算
        equity_now = cash + sum(leg.collateral * leg.count for leg in positions)
        selected: list[PositionLeg] = []
        total_short_collateral = 0.0
        total_long_premium = 0.0
        for spec in strategy.legs:
            # 按标的价格取动态权重：spot 落在哪个区间就用对应权重
            weight = spec.weight
            if spec.weight_schedule:
                for upper, w in spec.weight_schedule:
                    if spot <= upper:
                        weight = w
                        break
            frame = frame_p if spec.call_put == "P" else frame_c
            moneyness = spec.moneyness
            if spec.price_adjust is not None:
                threshold, high_moneyness = spec.price_adjust
                if spot > threshold:
                    moneyness = high_moneyness
            contract = _pick_contract(frame, spot, spec.call_put, moneyness)
            if contract is None:
                continue
            settle = float(
                frame.loc[frame["ts_code"].eq(contract.ts_code), "settle"].iloc[0]
            )
            premium = settle * contract.multiplier
            coll = (
                _collateral_per_contract(contract, pre_close, cfg.strategy.margin_buffer)
                if spec.direction == "short" else 0.0
            )
            if spec.direction == "long":
                total_long_premium += premium * weight
            # 担保预算必须按腿权重加权，否则多张腿会意外变成超预算杠杆
            total_short_collateral += coll * weight
            selected.append(
                PositionLeg(contract, spec.direction, weight, premium, coll, settle, settle)
            )
        if not selected:
            return
        if strategy.hold_underlying:
            # 备兑：张数由现货资金决定（1 张 Call 对应 multiplier 份 ETF），
            # 不能用期权担保定张数——虚值 Call 担保极便宜会开出远超资金的张数。
            per_set_spot = spot * max(
                (c.multiplier for c in [leg.contract for leg in selected]), default=10000.0
            )
            count = max(1, int(equity_now * strategy.capital_ratio // per_set_spot))
        elif total_short_collateral > 0:
            # 有空腿：按担保预算定张数
            count = max(1, int(equity_now * strategy.capital_ratio // total_short_collateral))
        else:
            # 纯多腿（如买入跨式）：按权利金支出预算定张数
            if total_long_premium <= 0:
                return
            count = max(1, int(equity_now * strategy.capital_ratio // total_long_premium))
        for leg in selected:
            leg.count *= count
        # 现货底仓（备兑/保护性看跌）：按空 Call 张数配 ETF
        if strategy.hold_underlying:
            call_count = sum(
                leg.count for leg in selected
                if leg.direction == "short" and leg.contract.call_put == "C"
            )
            if call_count and spot > 0:
                underlying_shares = int(call_count * contract.multiplier)
                underlying_cost = underlying_shares * spot
                cash -= underlying_cost
        # 现金流：空腿收权利金 - 担保；多腿付权利金
        for leg in selected:
            premium_total = leg.entry_premium * leg.count
            cost = calculate_cost(premium_total, leg.count, cfg.costs)
            leg.entry_cost = cost.total
            if leg.direction == "short":
                cash += premium_total - leg.collateral * leg.count - cost.total
            else:
                cash -= premium_total + cost.total
        positions = selected

    for date in dates:
        current = pd.Timestamp(date)
        if current < first_option_date:
            continue
        spot, pre_close = current_spot(current)
        if spot is None:
            continue
        # 到期或移仓日 → 平旧开新
        expired = positions and current >= min(leg.contract.maturity_date for leg in positions)
        roll_day = current in roll_map
        if expired or roll_day:
            if positions:
                close_all(current, "EXPIRY" if expired else "ROLL")
            open_combo(current, spot, pre_close)
            n_rolls += 1
        elif not positions:
            open_combo(current, spot, pre_close)
            n_rolls += 1

        # 逐日更新多腿市值（买方持仓是资产，必须计入权益，否则开仓当日权益虚假蒸发）
        if positions:
            for leg in positions:
                val = settle_lookup.get((leg.contract.ts_code, current))
                if val is not None:
                    leg.current_settle = val
        coll = sum(leg.collateral * leg.count for leg in positions)
        long_value = sum(
            leg.current_settle * leg.contract.multiplier * leg.count
            for leg in positions if leg.direction == "long"
        )
        # 空腿是按当前结算价可买回的义务，必须从权益扣除。
        # 开仓时权利金进了 cash，这里扣回对应市值，权益才不会凭空增加。
        short_value = sum(
            leg.current_settle * leg.contract.multiplier * leg.count
            for leg in positions if leg.direction == "short"
        )
        spot_value = underlying_shares * spot
        equity_rows.append(
            {
                "date": current,
                "equity": cash + coll + spot_value + long_value - short_value,
                "cash": cash,
                "collateral": coll,
                "spot": spot,
            }
        )

    # 期末平仓
    if dates:
        last = pd.Timestamp(dates[-1])
        if positions:
            close_all(last, "FINAL")
        if equity_rows:
            equity_rows[-1]["equity"] = cash
            equity_rows[-1]["cash"] = cash
            equity_rows[-1]["collateral"] = 0

    equity_curve = pd.DataFrame(equity_rows)
    trades = pd.DataFrame(trade_rows)
    performance = compute_performance(equity_curve, trades, capital)
    return MultiLegResult(
        config=strategy,
        equity_curve=equity_curve,
        trades=trades,
        performance=performance,
        cash=cash,
        n_rolls=n_rolls,
    )
