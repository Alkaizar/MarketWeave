"""网格引擎单元测试：全部合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from optionlab.etf.grid import (  # noqa: E402
    Setup,
    SignalParams,
    _center_series,
    _grid_lines,
    metrics,
    run_backtest,
)


def make_df(n: int = 300, start: str = "2020-01-01", kind: str = "wave") -> pd.DataFrame:
    dates = pd.bdate_range(start, periods=n)
    if kind == "wave":
        close = 4.0 + 0.3 * np.sin(np.linspace(0, 20 * np.pi, n))
    elif kind == "up":
        close = np.linspace(3.0, 5.0, n)
    else:  # down
        close = np.linspace(5.0, 3.0, n)
    return pd.DataFrame({
        "date": dates, "open": close, "high": close * 1.01,
        "low": close * 0.99, "close": close,
    })


def make_setup() -> Setup:
    return Setup(
        symbol="TEST", capital=1_000_000, commission=0.0001,
        min_commission=0, slippage=0, stamp_tax=0,
        is_start="2020-01-01", is_end="2021-02-01",
        oos_start="2021-02-02", oos_end="2021-06-01",
    )


def make_params(**override) -> SignalParams:
    base = dict(
        center="fixed", step_type="pct_1", bands="pct_15",
        sizing="equal_amount", init_position=0.5,
        sigma_window=60, grid_count=15, share_per_grid=1000,
        amount_per_grid=20000, pyramid_base=10000, pyramid_factor=1.2,
    )
    base.update(override)
    return SignalParams(**base)


def test_center_series_fixed_and_ma():
    df = make_df()
    fixed = _center_series(df, "fixed")
    ma20 = _center_series(df, "ma20")
    boll = _center_series(df, "boll_mid")
    assert np.allclose(fixed, 4.0 + 0.3 * np.sin(0))
    assert ma20.iloc[:19].isna().all()
    assert pd.Series.equals(ma20, boll)  # 布林中轨 = MA20（差异靠 bands 体现）


def test_grid_lines_bounded():
    hi, lo = _grid_lines(center=4.0, step=0.04, upper=4.6, lower=3.4, n=15)
    assert lo >= 3.4 and hi <= 4.6
    assert lo < 4.0 < hi


def test_grid_generates_trades_and_no_negative_cash():
    res = run_backtest(make_df(), make_params(), make_setup())
    assert len(res["trades"]) > 0
    assert res["final_cash"] >= -1e-6
    assert res["final_shares"] >= 0
    assert len(res["equity"]) == 300


def test_sizing_variants_produce_different_trades():
    res = {}
    for sizing in ("equal_shares", "equal_amount", "pyramid"):
        res[sizing] = run_backtest(make_df(), make_params(sizing=sizing), make_setup())
    buys = {k: [t["qty"] for t in v["trades"] if t["side"] == "buy"]
            for k, v in res.items()}
    assert buys["equal_shares"] and all(q == 1000 for q in buys["equal_shares"])
    assert buys["pyramid"] and max(buys["pyramid"]) > min(buys["pyramid"])


def test_commission_charged_with_min_floor():
    setup = make_setup()
    p = make_params()
    res0 = run_backtest(make_df(), p, setup)
    costly = Setup(**{**setup.__dict__, "commission": 0.01, "min_commission": 5})
    res1 = run_backtest(make_df(), p, costly)
    assert res1["commission_total"] > res0["commission_total"] > 0


def test_boll_mid_uses_sigma2_bands():
    """boll_mid 中心线同 ma20，但带强制 ±2σ——该差异由 study 层去重与引擎 bands 覆盖实现。"""
    df = make_df()
    p_boll = make_params(center="boll_mid", bands="pct_15")
    r_boll = run_backtest(df, p_boll, make_setup())
    p_ma = make_params(center="ma20", bands="pct_15")
    r_ma = run_backtest(df, p_ma, make_setup())
    assert len(r_boll["trades"]) != len(r_ma["trades"])


@pytest.mark.parametrize("kind", ["wave", "up", "down"])
def test_metrics_shape(kind):
    eq = make_df(kind=kind)["close"].to_numpy() / 4.0 * 1_000_000
    m = metrics(eq)
    for key in ("total_return", "ann_return", "max_drawdown", "sharpe", "calmar"):
        assert np.isfinite(m[key])
    assert m["max_drawdown"] <= 0
