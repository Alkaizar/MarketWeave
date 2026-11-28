"""通用组合回测引擎：N 标的共享现金池，双重保证金约束。

- 总担保 ≤ 组合权益 × 80%（config.strategy.max_collateral_ratio）
- 单标的担保 ≤ 组合权益 × 30%（SINGLE_SYMBOL_CAP）
- 标的数不硬编码：从 configs 列表推断
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from optionlab.backtest.config import BacktestConfig
from optionlab.backtest.contracts import available_contracts
from optionlab.backtest.costs import calculate_cost
from optionlab.backtest.engine import _roll_dates, _spot_on
from optionlab.backtest.metrics import Performance, compute_performance
from optionlab.backtest.strategies.short_put import CashPool, ShortPutStrategy
from optionlab.config import load_config
from optionlab.io.loaders import (
    load_option_contracts,
    load_option_daily,
    load_underlying,
)

SINGLE_SYMBOL_CAP = 0.30  # 单标的担保上限（占组合权益）
TOTAL_CAP = 0.80  # 总担保上限（占组合权益）


@dataclass
class PortfolioResult:
    """组合回测结果。"""

    strategies: dict[str, ShortPutStrategy]
    equity_curve: pd.DataFrame
    performance: Performance
    cash_pool: CashPool


def run_portfolio_backtest(
    configs: list[BacktestConfig],
    start: str | None = None,
    end: str | None = None,
    net_credit_enabled: bool | None = None,
) -> PortfolioResult:
    """多标的共享资金池回测。

    Args:
        configs: 每个标的一份配置（各自的档位参数）
        start: 统一回测起始日 YYYYMMDD（可选）
        end: 统一回测结束日 YYYYMMDD（可选）
    """
    if not configs:
        raise ValueError("组合回测至少需要 1 个标的")
    project_config = load_config()
    pool = CashPool(cash=configs[0].backtest.capital)
    strategies: dict[str, ShortPutStrategy] = {}
    contexts: dict[str, dict] = {}

    for cfg in configs:
        c = cfg.model_copy(deep=True)
        if net_credit_enabled is not None:
            c.strategy.net_credit_roll.enabled = net_credit_enabled
        symbol = c.backtest.symbol
        if symbol in strategies:
            raise ValueError(f"组合中标的重复: {symbol}")
        if start:
            c.backtest.start = start
        if end:
            c.backtest.end = end

        etf = load_underlying(project_config, symbol)
        contracts = load_option_contracts(project_config, symbol)
        daily = load_option_daily(project_config, symbol)
        if c.backtest.start:
            s = pd.to_datetime(c.backtest.start, format="%Y%m%d")
            etf = etf[etf["date"].ge(s)].copy()
        if c.backtest.end:
            e = pd.to_datetime(c.backtest.end, format="%Y%m%d")
            etf = etf[etf["date"].le(e)].copy()
        etf = etf.reset_index(drop=True)
        if etf.empty:
            raise ValueError(f"{symbol} 回测区间无 ETF 行情")
        daily = daily.loc[
            daily["trade_date"].ge(etf["date"].min())
            & daily["trade_date"].le(etf["date"].max())
        ].copy()

        strategy = ShortPutStrategy(c)
        strategy.set_data(daily, contracts, etf)
        strategy._cash_pool = pool
        strategy.roll_dates = _roll_dates(etf, contracts, c.strategy.roll_days_before_expiry)
        strategies[symbol] = strategy
        contexts[symbol] = {
            "cfg": c,
            "etf": etf,
            "daily": daily,
            "contracts": contracts,
            "roll_map": strategy.roll_dates,
            "dates": sorted(etf["date"].dropna().unique()),
        }

    # 共同交易日：所有标的都有 ETF 行情的日期（并集内交集，缺行情的当天跳过）
    all_dates = sorted(set().union(*(set(c["dates"]) for c in contexts.values())))
    equity_rows: list[dict] = []

    def total_collateral() -> float:
        return sum(
            s.position.collateral if s.position is not None else 0.0
            for s in strategies.values()
        )

    def portfolio_equity() -> float:
        return pool.cash + total_collateral()

    for date in all_dates:
        current = pd.Timestamp(date)
        # 该日有行情的标的
        active = [sym for sym in strategies if current in set(contexts[sym]["dates"])]
        if not active:
            continue

        # 先处理已有持仓（到期强平 / 移仓），再考虑开仓
        for sym in active:
            st = strategies[sym]
            ctx = contexts[sym]
            cfg = ctx["cfg"]
            etf, daily, contracts = ctx["etf"], ctx["daily"], ctx["contracts"]
            roll_map = ctx["roll_map"]
            spot = _spot_on(etf, current)
            if spot is None:
                continue

            # 到期强平
            if st.position is not None and current >= st.position.contract.maturity_date:
                frame_exp = available_contracts(
                    daily, contracts, current, "P",
                    cfg.filters.min_settle, cfg.filters.min_volume,
                    cfg.filters.min_open_interest, etf=etf,
                )
                row = frame_exp[frame_exp["ts_code"].eq(st.position.contract.ts_code)]
                pos = st.position
                if not row.empty:
                    settle = float(row["settle"].iloc[0])
                else:
                    settle = st._settle_fallback(pos.contract.ts_code, current)
                if settle is not None:
                    close_cost = settle * pos.contract.multiplier * pos.contracts_count
                    tx = calculate_cost(close_cost, pos.contracts_count, cfg.costs)
                    st.cash += pos.collateral - close_cost - tx.total
                    st._finalize_no_roll(pos, current, close_cost, tx)

            # 移仓
            should_roll = (
                st.position is not None
                and current in roll_map
                and roll_map[current] == st.position.contract.maturity_date
            )
            if should_roll:
                # 移仓时旧仓已释放担保，单标的上限 = 组合权益 × 30%
                st.external_budget = portfolio_equity() * SINGLE_SYMBOL_CAP
                st.roll_position(current, spot)

        # 开仓：按标的顺序，先到先得（资金竞争）
        for sym in active:
            st = strategies[sym]
            ctx = contexts[sym]
            if st.position is not None:
                continue
            spot = _spot_on(ctx["etf"], current)
            if spot is None:
                continue
            frame = available_contracts(
                ctx["daily"], ctx["contracts"], current, "P",
                ctx["cfg"].filters.min_settle, ctx["cfg"].filters.min_volume,
                ctx["cfg"].filters.min_open_interest, etf=ctx["etf"],
            )
            if frame.empty:
                continue
            pe = portfolio_equity()
            tc = total_collateral()
            remaining_total = max(0.0, pe * TOTAL_CAP - tc)
            # 单标的上限取：组合权益×30% 与 剩余总预算 的较小者
            st.external_budget = min(pe * SINGLE_SYMBOL_CAP, remaining_total)
            if st.external_budget > 0:
                st.open_position(current, spot)

        equity_rows.append(
            {
                "date": current,
                "equity": portfolio_equity(),
                "cash": pool.cash,
                "collateral": total_collateral(),
            }
        )

    # 期末平仓所有标的
    if all_dates:
        last = pd.Timestamp(all_dates[-1])
        for st in strategies.values():
            if st.position is not None:
                st.close_final_position(last)
        if equity_rows:
            equity_rows[-1]["equity"] = portfolio_equity()
            equity_rows[-1]["cash"] = pool.cash
            equity_rows[-1]["collateral"] = total_collateral()

    equity_curve = pd.DataFrame(equity_rows)
    trades = pd.concat(
        [st.trades_frame() for st in strategies.values()], ignore_index=True
    )
    performance = compute_performance(equity_curve, trades, configs[0].backtest.capital)
    return PortfolioResult(
        strategies=strategies,
        equity_curve=equity_curve,
        performance=performance,
        cash_pool=pool,
    )
