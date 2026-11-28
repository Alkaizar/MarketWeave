"""组合回测引擎单测：共享现金池与双重保证金约束。"""

from __future__ import annotations

import pytest

from optionlab.backtest.config import BacktestConfig
from optionlab.backtest.portfolio_engine import (
    SINGLE_SYMBOL_CAP,
    TOTAL_CAP,
)
from optionlab.backtest.strategies.short_put import CashPool, ShortPutStrategy


def _config(symbol: str) -> BacktestConfig:
    return BacktestConfig.model_validate(
        {
            "backtest": {
                "capital": 1000000.0,
                "symbol": symbol,
                "start": None,
                "end": None,
            },
            "strategy": {
                "collateral_ratio": 0.3,
                "max_collateral_ratio": 0.8,
                "entry_moneyness": "atm",
                "tie_break": "otm",
                "roll_days_before_expiry": 5,
                "target_month": "next",
                "allow_quarterly_fallback": True,
                "prefer_standard_contract": True,
                "hold_through_dividend": True,
                "net_credit_roll": {"enabled": True, "buffer": 0.0, "max_strike_steps": 12},
            },
            "costs": {"fee_per_contract": 2.0, "slippage_pct": 0.0},
            "filters": {
                "min_settle": 0.0001,
                "min_volume": 1.0,
                "min_open_interest": 1.0,
            },
            "output": {
                "trades": "outputs/backtest/trades.csv",
                "equity": "outputs/backtest/equity_curve.csv",
                "rolls": "outputs/backtest/roll_details.csv",
                "report": "outputs/backtest/report.md",
                "figure": "outputs/backtest/equity_curve.pdf",
            },
        }
    )


def test_cash_pool_shares_cash_between_strategies() -> None:
    """组合模式下两个策略共享同一现金池。"""
    pool = CashPool(cash=1000000.0)
    a = ShortPutStrategy(_config("159915"))
    b = ShortPutStrategy(_config("510300"))
    a._cash_pool = pool
    b._cash_pool = pool

    a.cash -= 100000.0
    assert pool.cash == 900000.0
    assert b.cash == 900000.0  # 另一标的同步看到扣减

    b.cash += 50000.0
    assert a.cash == 950000.0


def test_single_mode_cash_is_independent() -> None:
    """单标的模式现金独立，不受共享池影响。"""
    a = ShortPutStrategy(_config("159915"))
    b = ShortPutStrategy(_config("510300"))
    a.cash -= 100000.0
    assert b.cash == 1000000.0


def test_external_budget_caps_contract_count() -> None:
    """组合单标的上限压低可开张数。"""
    from optionlab.backtest.config import BandParams

    cfg = _config("159915")
    cfg.strategy.dynamic_floor.enabled = True
    cfg.strategy.dynamic_floor.mode = "band"
    cfg.strategy.dynamic_floor.bands = [
        BandParams(upper=999.0, ratio=0.2)
    ]
    st = ShortPutStrategy(cfg)
    st.cash = 1000000.0
    # 担保/张 = 20000，20% 权益 = 200000 → 10 张；外部预算限 50000 → 2 张
    n_unbounded = st._contract_count(spot=1.5, collateral_per_contract=20000.0)
    st.external_budget = 50000.0
    n_bounded = st._contract_count(spot=1.5, collateral_per_contract=20000.0)
    assert n_unbounded == 10
    assert n_bounded == 2


def test_cap_constants() -> None:
    """约束常量：总 80%、单标的 30%。"""
    assert pytest.approx(0.80) == TOTAL_CAP
    assert pytest.approx(0.30) == SINGLE_SYMBOL_CAP
