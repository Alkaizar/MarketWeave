"""极值网格引擎单元测试：合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "etf"))

from etf_grid_extreme import cell  # noqa: E402

from optionlab.etf.grid_extreme import (  # noqa: E402
    Params,
    Setup,
    monthly_boundaries,
    run_backtest,
)


def make_setup() -> Setup:
    return Setup(
        symbol="TEST",
        capital=1_000_000,
        commission=0.0001,
        min_commission=0,
        slippage=0,
        stamp_tax=0,
    )


def make_params(sizing: str = "equal_amount", lookback: int = 20) -> Params:
    return Params(
        lookback=lookback,
        grids=10,
        sizing=sizing,
        init_position=0.5,
        share_per_grid=1000,
        amount_per_grid=20000,
        pyramid_base=10000,
        pyramid_factor=1.2,
    )


def make_df(n: int = 300) -> pd.DataFrame:
    dates = pd.bdate_range("2020-01-01", periods=n)
    x = np.linspace(0, 14 * np.pi, n)
    close = 4.0 + 0.5 * x + np.sin(x)
    return pd.DataFrame(
        {
            "date": dates,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
        }
    )


def test_monthly_boundaries_no_lookahead():
    """边界只用前 lookback 日，不含当日。"""
    df = make_df(n=100)
    upper, lower = monthly_boundaries(df, lookback=20)
    assert np.isnan(upper[:20]).all()
    i = 25
    assert upper[i] == pytest.approx(df["high"].iloc[i - 20:i].max())
    assert lower[i] == pytest.approx(df["low"].iloc[i - 20:i].min())


def test_monthly_boundaries_constant_within_month():
    df = make_df(n=300)
    upper, lower = monthly_boundaries(df, lookback=20)
    same_month = df["date"].dt.month == df["date"].iloc[45].month
    idx = df[same_month & (df.index >= 20)].index
    if len(idx) > 1:
        assert np.allclose(upper[idx], upper[idx[0]])
        assert np.allclose(lower[idx], lower[idx[0]])


def test_preheat_insufficient_raises():
    with pytest.raises(ValueError):
        run_backtest(make_df(n=30), make_params(lookback=60), make_setup())


@pytest.mark.parametrize("sizing", ["equal_amount", "equal_shares", "pyramid"])
def test_sizing_variants_generate_trades(sizing):
    res = run_backtest(make_df(), make_params(sizing=sizing), make_setup())
    assert res["trades"]
    assert res["final_cash"] >= -1e-6
    assert res["final_shares"] >= 0
    assert len(res["equity"]) == 300


def test_equal_shares_fixed_qty():
    res = run_backtest(make_df(), make_params(sizing="equal_shares"), make_setup())
    buys = [t["qty"] for t in res["trades"] if t["side"] == "buy"]
    assert buys and all(q == 1000 for q in buys)


def test_commission_reduces_equity():
    df = make_df()
    p = make_params()
    base = run_backtest(df, p, make_setup())
    costly = Setup(**{**make_setup().__dict__, "commission": 0.01, "min_commission": 5})
    charged = run_backtest(df, p, costly)
    assert charged["equity"][-1] < base["equity"][-1]


def test_cash_interest_raises_equity():
    """2% 年化闲置资金收益应提升期末净值（有现金持仓时）。"""
    df = make_df()
    p = make_params()
    base = run_backtest(df, p, make_setup())
    interest = Setup(**{**make_setup().__dict__, "cash_interest": 0.02})
    paid = run_backtest(df, p, interest)
    assert paid["equity"][-1] > base["equity"][-1]
    assert paid["final_cash"] > base["final_cash"]


def test_zero_interest_matches_default():
    df = make_df()
    p = make_params()
    a = run_backtest(df, p, make_setup())
    b = run_backtest(df, p, Setup(**{**make_setup().__dict__, "cash_interest": 0.0}))
    assert a["equity"][-1] == pytest.approx(b["equity"][-1])


def test_grid_alpha_decomposition():
    """grid_alpha 必须等于策略收益减半仓持有收益，排除计息贡献。"""
    fixed = {"lookback": 20, "grids": 10, "init_position": 0.5}
    sp = {
        "share_per_grid": 1000, "amount_per_grid": 20000,
        "pyramid_base": 10000, "pyramid_factor": 1.2,
    }
    r = cell(make_df(), "equal_amount", make_setup(), fixed, sp)
    assert r["grid_alpha"] == pytest.approx(
        r["strategy_return"] - r["hold_half_return"]
    )
    assert r["excess"] == pytest.approx(
        r["strategy_return"] - r["benchmark_return"]
    )
