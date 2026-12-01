"""固定起点边界网格测试：合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from optionlab.etf.grid_extreme import (  # noqa: E402
    Params,
    Setup,
    fixed_start_boundaries,
    run_backtest,
)


def make_full(n: int = 400) -> pd.DataFrame:
    dates = pd.bdate_range("2020-01-01", periods=n)
    x = np.linspace(0, 14 * np.pi, n)
    close = 4.0 + 0.5 * np.sin(x) + 0.01 * x
    return pd.DataFrame(
        {"date": dates, "open": close, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )


def make_params(sizing: str = "equal_amount") -> Params:
    return Params(
        lookback=100, grids=10, sizing=sizing, init_position=0.5,
        share_per_grid=1000, amount_per_grid=20000,
        pyramid_base=10000, pyramid_factor=1.2,
        boundary_mode="fixed_start", start="2021-06-01",
    )


def make_setup() -> Setup:
    return Setup("TEST", 1_000_000, 0.0001, 0, 0, 0, 0.02)


def test_fixed_boundary_uses_only_pre_start_data():
    full = make_full()
    start = "2021-06-01"
    idx = full.index[full["date"] >= pd.Timestamp(start)][0]
    upper, lower = fixed_start_boundaries(full, 100, start)
    expected_u = full["high"].iloc[idx - 100:idx].max()
    expected_l = full["low"].iloc[idx - 100:idx].min()
    assert upper[0] == pytest.approx(expected_u)
    assert lower[0] == pytest.approx(expected_l)
    assert np.all(upper == upper[0])  # 全区间固定
    assert np.all(lower == lower[0])


def test_no_leakage_from_interval():
    """改动区间内价格不应影响边界。"""
    full = make_full()
    start = "2021-06-01"
    u1, l1 = fixed_start_boundaries(full, 100, start)
    idx = full.index[full["date"] >= pd.Timestamp(start)][0]
    tampered = full.copy()
    tampered.loc[idx:, "high"] *= 2
    tampered.loc[idx:, "low"] *= 0.5
    u2, l2 = fixed_start_boundaries(tampered, 100, start)
    assert u1[0] == pytest.approx(u2[0])
    assert l1[0] == pytest.approx(l2[0])


def test_insufficient_preheat_raises():
    full = make_full(n=80)
    with pytest.raises(ValueError):
        fixed_start_boundaries(full, 100, "2021-06-01")


def test_run_backtest_fixed_mode_requires_full():
    full = make_full()
    idx = full.index[full["date"] >= pd.Timestamp("2021-06-01")][0]
    df = full.iloc[idx:].reset_index(drop=True)
    with pytest.raises(ValueError):
        run_backtest(df, make_params(), make_setup())


@pytest.mark.parametrize("sizing", ["equal_amount", "equal_shares", "pyramid"])
def test_fixed_mode_runs(sizing):
    full = make_full()
    idx = full.index[full["date"] >= pd.Timestamp("2021-06-01")][0]
    df = full.iloc[idx:].reset_index(drop=True)
    p = Params(**{**make_params(sizing).__dict__, "lookback": 100, "start": "2021-06-01"})
    res = run_backtest(df, p, make_setup(), full_df=full)
    assert len(res["equity"]) == len(df)
    assert res["final_cash"] >= -1e-6
