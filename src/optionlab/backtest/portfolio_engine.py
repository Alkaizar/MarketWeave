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
    capitals = {c.backtest.capital for c in configs}
    if len(capitals) != 1:
        raise ValueError(f"组合内各标的初始资金必须一致，实际: {capitals}")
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

        # 波动率开关（与单标的引擎口径一致）：RV 分位低于阈值时不开仓
        rv_percentile: dict[pd.Timestamp, float] = {}
        vol_filter = c.strategy.vol_filter
        if vol_filter.enabled:
            closes = etf.set_index("date")["close"].sort_index()
            ret = closes.pct_change()
            rv = ret.rolling(vol_filter.window).std() * (252 ** 0.5)
            for d, val in rv.items():
                hist = rv.loc[:d].dropna()
                if len(hist) >= 60 and pd.notna(val):
                    rv_percentile[pd.Timestamp(d)] = float((hist <= val).mean())

        contexts[symbol] = {
            "cfg": c,
            "etf": etf,
            "daily": daily,
            "contracts": contracts,
            "roll_map": strategy.roll_dates,
            "dates": sorted(etf["date"].dropna().unique()),
            "rv_percentile": rv_percentile,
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
        active = [sym for sym in strategies if current in set(contexts[sym]["dates"])]
        if not active:
            continue

        # 阶段一：到期强平（不需要当日 spot——有持仓的标的都必须处理，防止过期）
        held = [sym for sym in strategies if strategies[sym].position is not None]
        for sym in held:
            st = strategies[sym]
            ctx = contexts[sym]
            cfg, daily, contracts = ctx["cfg"], ctx["daily"], ctx["contracts"]
            if current < st.position.contract.maturity_date:
                continue
            frame_exp = available_contracts(
                daily, contracts, current, "P",
                cfg.filters.min_settle, cfg.filters.min_volume,
                cfg.filters.min_open_interest, etf=ctx["etf"],
            )
            pos = st.position
            row = frame_exp[frame_exp["ts_code"].eq(pos.contract.ts_code)]
            if not row.empty:
                settle = float(row["settle"].iloc[0])
            else:
                settle = st._settle_fallback(pos.contract.ts_code, current)
            if settle is not None:
                close_cost = settle * pos.contract.multiplier * pos.contracts_count
                tx = calculate_cost(close_cost, pos.contracts_count, cfg.costs)
                st.cash += pos.collateral - close_cost - tx.total
                st._finalize_no_roll(pos, current, close_cost, tx)

        # 阶段二：移仓（需要当日 spot）。记录因移仓离场的标的，防止同日反手开仓。
        exited_today: set[str] = set()
        for sym in active:
            st = strategies[sym]
            ctx = contexts[sym]
            spot = _spot_on(ctx["etf"], current)
            if spot is None or st.position is None:
                continue
            if current not in ctx["roll_map"]:
                continue
            if ctx["roll_map"][current] != st.position.contract.maturity_date:
                continue
            had_position = st.position is not None
            pe = portfolio_equity()
            others_tc = total_collateral() - (
                st.position.collateral if st.position is not None else 0.0
            )
            remaining_total = max(0.0, pe * TOTAL_CAP - others_tc)
            st.external_budget = min(pe * SINGLE_SYMBOL_CAP, remaining_total)
            st.roll_position(current, spot)
            if had_position and st.position is None:
                # 移仓失败/离场规则触发平仓：本日不再开新仓（与单标的 elif 一致）
                exited_today.add(sym)

        # 阶段三：开仓（先到先得，动态预算）
        for sym in active:
            st = strategies[sym]
            ctx = contexts[sym]
            if st.position is not None or sym in exited_today:
                continue
            vol_filter = ctx["cfg"].strategy.vol_filter
            if (
                vol_filter.enabled
                and current in ctx["rv_percentile"]
                and ctx["rv_percentile"][current] < vol_filter.min_percentile
            ):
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

    # 期末平仓：各标的用自己的最后交易日，避免 exit_date 与成交价日期不符
    if all_dates:
        for sym, st in strategies.items():
            if st.position is not None:
                own_dates = contexts[sym]["dates"]
                own_last = pd.Timestamp(own_dates[-1]) if own_dates else pd.Timestamp(all_dates[-1])
                st.close_final_position(own_last)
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
