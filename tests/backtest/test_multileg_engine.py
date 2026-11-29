"""多腿策略引擎单测：现金流、权益口径与 pnl 恒等式。"""

from __future__ import annotations

import pytest

from optionlab.backtest.config import load_backtest_config
from optionlab.backtest.multileg_engine import (
    LegSpec,
    MultiLegConfig,
    run_multileg_backtest,
)

pytestmark = pytest.mark.realdata
def _cfg(symbol: str = "510500"):
    cfg = load_backtest_config()
    cfg.backtest.symbol = symbol
    return cfg


@pytest.mark.parametrize(
    "name,legs,hold",
    [
        ("双卖", [LegSpec("P", "OTM1", "short"), LegSpec("C", "OTM1", "short")], False),
        ("铁鹰", [LegSpec("P", "OTM1", "short"), LegSpec("P", "OTM2", "long"),
                 LegSpec("C", "OTM1", "short"), LegSpec("C", "OTM2", "long")], False),
        ("买入跨式", [LegSpec("P", "ATM", "long"), LegSpec("C", "ATM", "long")], False),
        ("备兑", [LegSpec("C", "OTM1", "short")], True),
    ],
)
def test_pnl_identity(name, legs, hold) -> None:
    """逐笔 pnl 之和 = 期末权益 − 初始资金（所有策略族）。"""
    strat = MultiLegConfig(name=name, legs=legs, hold_underlying=hold, capital_ratio=0.4)
    result = run_multileg_backtest(_cfg(), strat, start="20220919")
    equity_change = result.equity_curve["equity"].iloc[-1] - 1_000_000.0
    assert equity_change == pytest.approx(result.trades["pnl"].sum(), abs=1.0)


def test_long_option_premium_not_lost_at_entry() -> None:
    """买入跨式：开仓支付的权利金以持仓市值计入权益，首日权益不塌陷。"""
    strat = MultiLegConfig(
        name="long_straddle",
        legs=[LegSpec("P", "ATM", "long"), LegSpec("C", "ATM", "long")],
        capital_ratio=0.4,
    )
    result = run_multileg_backtest(_cfg(), strat, start="20220919")
    first_equity = result.equity_curve["equity"].iloc[0]
    assert 900_000 < first_equity < 1_100_000  # 不应从 100 万掉到 20 万


def test_covered_call_underlying_financing() -> None:
    """备兑：首日现金不为负——张数按现货资金定，不按期权担保。"""
    strat = MultiLegConfig(
        name="covered_call",
        legs=[LegSpec("C", "OTM1", "short")],
        hold_underlying=True,
        capital_ratio=0.8,
    )
    result = run_multileg_backtest(_cfg(), strat, start="20220919")
    first_cash = result.equity_curve["cash"].iloc[0]
    assert first_cash > 0
    assert result.equity_curve["equity"].iloc[0] > 0


def test_new_moneyness_formats() -> None:
    """OTM:N 与 OTMPCT:X 两种档位格式都能工作。"""
    cfg = _cfg("510300")
    for mny in ("OTM1", "OTM2", "OTMPCT:5"):
        strat = MultiLegConfig(
            name=mny, legs=[LegSpec("P", mny, "short"), LegSpec("C", mny, "short")]
        )
        result = run_multileg_backtest(cfg, strat, start="20220919")
        assert len(result.trades) > 0
        assert result.equity_curve["equity"].iloc[0] > 0


def test_fractional_weight_and_price_adjust() -> None:
    """浮点腿权重与按价格动态调整档位都能工作。"""
    cfg = _cfg("510300")
    strat = MultiLegConfig(
        name="adaptive",
        legs=[
            LegSpec("P", "OTM1", "short", 2.0),
            LegSpec("C", "OTM1", "short", 1.0, (4.0, "OTMPCT:8")),
        ],
    )
    result = run_multileg_backtest(cfg, strat, start="20220919")
    assert len(result.trades) > 0
    delta = result.equity_curve["equity"].iloc[-1] - 1_000_000.0
    assert delta == pytest.approx(result.trades["pnl"].sum(), abs=1.0)


def test_weight_counts_toward_collateral_budget() -> None:
    """腿权重必须计入担保预算，避免多张腿变成意外杠杆。"""
    cfg = _cfg("510300")
    legs_1 = [LegSpec("P", "OTM1", "short", 1.0), LegSpec("C", "OTM1", "short", 1.0)]
    legs_2 = [LegSpec("P", "OTM1", "short", 2.0), LegSpec("C", "OTM1", "short", 1.0)]
    r1 = run_multileg_backtest(cfg, MultiLegConfig(name="r1", legs=legs_1), start="20220919")
    r2 = run_multileg_backtest(cfg, MultiLegConfig(name="r2", legs=legs_2), start="20220919")
    # 权重加倍后，P 腿张数应上升但不会收益翻倍（担保预算约束生效）
    assert abs(r2.performance.total_return) < abs(r1.performance.total_return) * 1.8


def test_weight_schedule_by_price() -> None:
    """按价格分档调权重可工作，且 pnl 恒等式仍成立。"""
    cfg = _cfg("510300")
    p_leg = LegSpec("P", "OTM1", "short", 1.0)
    p_leg.weight_schedule = [(3.5, 3.0), (4.5, 2.0), (999.0, 1.0)]
    strat = MultiLegConfig(
        name="dr", legs=[p_leg, LegSpec("C", "OTM1", "short", 1.0)]
    )
    result = run_multileg_backtest(cfg, strat, start="20220919")
    delta = result.equity_curve["equity"].iloc[-1] - 1_000_000.0
    assert delta == pytest.approx(result.trades["pnl"].sum(), abs=1.0)


@pytest.mark.parametrize(
    "legs,hold",
    [
        ([LegSpec("P", "OTM1", "short")], False),
        ([LegSpec("C", "OTM1", "short")], False),
        ([LegSpec("P", "OTM1", "short"), LegSpec("C", "OTM1", "short")], False),
        ([LegSpec("P", "OTM1", "short"), LegSpec("P", "OTM2", "long"),
          LegSpec("C", "OTM1", "short"), LegSpec("C", "OTM2", "long")], False),
        ([LegSpec("C", "OTM1", "short")], True),
    ],
)
def test_first_day_equity_not_inflated(legs, hold) -> None:
    """开仓首日权益不得凭空增加（空腿市值必须扣减）。手续费除外，误差 < 0.5%。"""
    cfg = _cfg("510300")
    strat = MultiLegConfig(name="eq", legs=legs, hold_underlying=hold, capital_ratio=0.4)
    result = run_multileg_backtest(cfg, strat, start="20220919")
    first = result.equity_curve["equity"].iloc[0]
    assert 990_000 < first <= 1_000_000  # 只允许手续费级别的扣减


def test_collateral_formula_put_vs_call() -> None:
    """认沽保证金有 Min(K) 上限、下限用 7%×K；认购无上限、下限用 7%×S。"""
    import pandas as pd

    from optionlab.backtest.contracts import Contract
    from optionlab.backtest.multileg_engine import _collateral_per_contract

    def make(cp: str) -> Contract:
        return Contract(
            ts_code="X", exercise_price=3.0, multiplier=10000.0,
            maturity_date=pd.Timestamp("2026-12-23"), settle=0.05,
            volume=100.0, open_interest=100.0, is_standard=True, call_put=cp,
        )

    spot = 3.8
    call_margin = _collateral_per_contract(make("C"), spot, buffer=0.0)
    put_margin = _collateral_per_contract(make("P"), spot, buffer=0.0)
    # 认沽有 Min(K) 上限；认购无上限
    assert put_margin <= 3.0 * 10000
    assert call_margin > 0
    # 相同参数下两者不同（7%×K vs 7%×S）
    assert call_margin != put_margin


def test_multileg_portfolio_identity() -> None:
    """多腿共享池组合：首日权益不虚高、Σpnl = 权益变动。"""
    from optionlab.backtest.multileg_engine import LegSpec, MultiLegConfig
    from optionlab.backtest.multileg_portfolio_engine import run_multileg_portfolio

    books = []
    for sym in ("510300", "510500"):
        cfg = _cfg(sym)
        strat = MultiLegConfig(
            name=sym, legs=[LegSpec("P", "OTMPCT:3", "short"), LegSpec("C", "OTMPCT:8", "short")]
        )
        books.append((cfg, strat))
    result = run_multileg_portfolio(books, start="20220919")
    assert 990_000 < result["equity"][0] <= 1_000_000
    delta = result["equity"][-1] - 1_000_000
    pnl = sum(t["pnl"] for t in result["trades"])
    assert delta == pytest.approx(pnl, abs=1.0)
