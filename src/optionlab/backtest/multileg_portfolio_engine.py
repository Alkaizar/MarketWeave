"""卖宽跨共享资金池组合引擎：N 标的共享现金池的双重保证金约束。

与单标的 run_multileg_backtest 的区别：
- 所有标的共用同一个 cash
- 每个标的开仓时受双重约束：单标的担保 ≤ 组合权益 × 30%，总担保 ≤ 组合权益 × 80%
- 逐日按结算价更新多腿市值（空腿为可买回义务，从权益扣除）

复用多腿引擎的选腿、保证金、成本、绩效函数，避免口径漂移。
"""

from __future__ import annotations

import pandas as pd

from optionlab.backtest.config import BacktestConfig
from optionlab.backtest.contracts import available_contracts
from optionlab.backtest.costs import calculate_cost
from optionlab.backtest.engine import _roll_dates
from optionlab.backtest.metrics import compute_performance
from optionlab.backtest.multileg_engine import (
    MultiLegConfig,
    PositionLeg,
    _collateral_per_contract,
    _pick_contract,
)
from optionlab.config import load_config
from optionlab.io.loaders import (
    load_option_contracts,
    load_option_daily,
    load_underlying,
)

SINGLE_SYMBOL_CAP = 0.30
TOTAL_CAP = 0.80


class _Book:
    """单标的在共享池中的持仓与数据。"""

    def __init__(self, cfg: BacktestConfig, strategy: MultiLegConfig,
                 etf: pd.DataFrame, daily: pd.DataFrame, contracts: pd.DataFrame,
                 settle_lookup: dict, roll_dates: set) -> None:
        self.cfg = cfg
        self.strategy = strategy
        self.symbol = cfg.backtest.symbol
        self.etf = etf
        self.daily = daily
        self.contracts = contracts
        self.settle_lookup = settle_lookup
        self.roll_dates = roll_dates
        self.positions: list[PositionLeg] = []
        self.trades: list[dict] = []


def run_multileg_portfolio(
    books: list[tuple[BacktestConfig, MultiLegConfig]],
    start: str | None = None,
) -> dict:
    """跑多标的卖宽跨共享池回测。

    Args:
        books: [(每标的配置, 该标的的卖宽跨腿定义), ...]
        start: 统一起始日 YYYYMMDD

    Returns:
        dict: equity（数值列表）、dates、trades、performance、cash、meta
    """
    if not books:
        raise ValueError("组合回测至少需要 1 个标的")
    capitals = {cfg.backtest.capital for cfg, _ in books}
    if len(capitals) != 1:
        raise ValueError(f"组合内初始资金必须一致: {capitals}")
    capital = capitals.pop()
    project_config = load_config()

    all_books: list[_Book] = []
    all_dates: set = set()
    for cfg, strategy in books:
        symbol = cfg.backtest.symbol
        etf = load_underlying(project_config, symbol)
        if start:
            etf = etf[etf["date"].ge(pd.to_datetime(start, format="%Y%m%d"))].copy()
        etf = etf.reset_index(drop=True)
        if etf.empty:
            raise ValueError(f"{symbol} 区间无 ETF 行情")
        contracts = load_option_contracts(project_config, symbol)
        daily = load_option_daily(project_config, symbol)
        daily = daily.loc[
            daily["trade_date"].ge(etf["date"].min())
            & daily["trade_date"].le(etf["date"].max())
        ].copy()
        settle_lookup: dict[tuple[str, pd.Timestamp], float] = {
            (row.ts_code, pd.Timestamp(row.trade_date)): float(row.settle)
            for row in daily.itertuples(index=False)
            if pd.notna(row.settle)
        }
        rolls = _roll_dates(etf, contracts, cfg.strategy.roll_days_before_expiry)
        book = _Book(cfg, strategy, etf, daily, contracts, settle_lookup, rolls)
        all_books.append(book)
        all_dates |= set(etf["date"].dropna().unique())

    dates = sorted(all_dates)
    cash = capital
    equity_rows: list[dict] = []
    trade_rows: list[dict] = []

    def portfolio_equity() -> float:
        """共享池权益 = cash + 各标的担保 + 多腿市值 − 空腿市值。"""
        total = cash
        for book in all_books:
            for leg in book.positions:
                total += leg.collateral * leg.count
                if leg.direction == "long":
                    total += leg.current_settle * leg.contract.multiplier * leg.count
                else:
                    total -= leg.current_settle * leg.contract.multiplier * leg.count
        return total

    def close_book(book: _Book, date: pd.Timestamp, reason: str) -> None:
        nonlocal cash
        for leg in book.positions:
            settle = book.settle_lookup.get((leg.contract.ts_code, date), leg.current_settle)
            premium = settle * leg.contract.multiplier * leg.count
            cost = calculate_cost(premium, leg.count, book.cfg.costs)
            if leg.direction == "short":
                cash += leg.collateral * leg.count - premium - cost.total
                pnl = leg.entry_premium * leg.count - premium - cost.total - leg.entry_cost
            else:
                cash += premium - cost.total
                pnl = premium - leg.entry_premium * leg.count - cost.total - leg.entry_cost
            trade_rows.append({
                "date": date.strftime("%Y-%m-%d"), "reason": reason,
                "strategy": book.symbol,
                "leg": f"{leg.contract.call_put}@{leg.contract.exercise_price:g}",
                "direction": leg.direction, "count": leg.count,
                "pnl": pnl, "fee": cost.fee,
            })
        book.positions = []

    for current in dates:
        ts = pd.Timestamp(current)
        # 先更新逐日市值
        for book in all_books:
            for leg in book.positions:
                val = book.settle_lookup.get((leg.contract.ts_code, ts))
                if val is not None:
                    leg.current_settle = val

        # 到期/移仓日：先平仓
        for book in all_books:
            if ts in book.roll_dates:
                close_book(book, ts, "ROLL")

        # 计算组合约束
        pe = portfolio_equity()
        total_coll = sum(
            leg.collateral * leg.count for b in all_books for leg in b.positions
        )
        total_budget = max(0.0, pe * TOTAL_CAP - total_coll)

        # 逐标的开仓（先到先得）
        for book in all_books:
            etf_row = book.etf.loc[book.etf["date"].eq(ts)]
            if etf_row.empty:
                continue
            spot = float(etf_row["close"].iloc[0])
            pre = float(etf_row["pre_close"].iloc[0]) or spot
            if ts not in book.roll_dates and book.positions:
                continue

            col_for_date = available_contracts(
                book.daily, book.contracts, ts, "P",
                book.cfg.filters.min_settle, book.cfg.filters.min_volume,
                book.cfg.filters.min_open_interest,
            )
            if col_for_date.empty:
                continue
            con_for_date = available_contracts(
                book.daily, book.contracts, ts, "C",
                book.cfg.filters.min_settle, book.cfg.filters.min_volume,
                book.cfg.filters.min_open_interest,
            )
            if con_for_date.empty:
                continue

            selected: list[PositionLeg] = []
            total_short_coll = 0.0
            total_long_premium = 0.0
            for spec in book.strategy.legs:
                frame = col_for_date if spec.call_put == "P" else con_for_date
                weight = spec.weight
                if spec.weight_schedule:
                    for upper, w in spec.weight_schedule:
                        if spot <= upper:
                            weight = w
                            break
                contract = _pick_contract(frame, spot, spec.call_put, spec.moneyness)
                if contract is None:
                    continue
                settle = float(
                    frame.loc[frame["ts_code"].eq(contract.ts_code), "settle"].iloc[0]
                )
                premium = settle * contract.multiplier
                coll = (
                    _collateral_per_contract(contract, pre, book.cfg.strategy.margin_buffer)
                    if spec.direction == "short" else 0.0
                )
                if spec.direction == "long":
                    total_long_premium += premium * weight
                total_short_coll += coll * weight
                selected.append(
                    PositionLeg(contract, spec.direction, weight, premium, coll, settle, settle)
                )
            if not selected:
                continue

            # 双重约束：单标的 30% + 组合总担保 80%
            current_book_coll = sum(leg.collateral * leg.count for leg in book.positions)
            symbol_budget = max(0.0, pe * SINGLE_SYMBOL_CAP - current_book_coll)
            budget = min(total_budget, symbol_budget)
            if total_short_coll > 0:
                count = int(budget // total_short_coll)
            elif total_long_premium > 0:
                count = int(budget // total_long_premium)
            else:
                count = 0
            if count < 1:
                continue
            for leg in selected:
                leg.count *= count

            for leg in selected:
                premium_total = leg.entry_premium * leg.count
                cost = calculate_cost(premium_total, leg.count, book.cfg.costs)
                leg.entry_cost = cost.total
                if leg.direction == "short":
                    cash += premium_total - leg.collateral * leg.count - cost.total
                else:
                    cash -= premium_total + cost.total
            book.positions = selected
            total_budget -= sum(leg.collateral * leg.count for leg in selected)

        equity_rows.append({
            "date": ts, "equity": portfolio_equity(), "cash": cash,
        })

    if not equity_rows:
        raise ValueError("组合回测无有效交易日")
    # 期末平仓：把未实现盈亏实现，保证 Σpnl = 期末权益 − 初始资金
    last_ts = pd.Timestamp(dates[-1])
    for book in all_books:
        if book.positions:
            close_book(book, last_ts, "FINAL")
    equity_rows[-1]["equity"] = cash
    equity_rows[-1]["cash"] = cash
    equity_df = pd.DataFrame(equity_rows)
    trades_df = pd.DataFrame(trade_rows)
    perf = compute_performance(equity_df, trades_df, capital)
    return {
        "equity": [float(v) for v in equity_df["equity"].tolist()],
        "cash": [float(v) for v in equity_df["cash"].tolist()],
        "dates": [d.strftime("%Y-%m-%d") for d in equity_df["date"]],
        "trades": trade_rows,
        "performance": perf,
        "meta": {
            "method": "多腿共享现金池；总担保≤组合权益80%，单标的≤30%；先到先得",
            "symbols": [b.symbol for b in all_books],
            "start": start,
        },
    }
