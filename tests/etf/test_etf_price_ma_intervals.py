"""多区间对比脚本单元测试：合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "etf"))

from etf_price_ma_intervals import cell  # noqa: E402

from optionlab.etf.price_ma import Setup  # noqa: E402


def make_setup() -> Setup:
    return Setup(
        symbol="TEST",
        capital=1_000_000,
        commission=0.0001,
        min_commission=0,
        slippage=0,
        stamp_tax=0,
    )


def make_df(n: int = 300, kind: str = "flat") -> pd.DataFrame:
    dates = pd.bdate_range("2020-01-01", periods=n)
    x = np.linspace(0, 12 * np.pi, n)
    if kind == "flat":
        close = 4.0 + 0.2 * np.sin(x)
    elif kind == "up":
        close = np.linspace(3.0, 5.0, n)
    else:
        close = np.linspace(5.0, 3.0, n)
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {"date": dates, "open": open_, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )


def test_excess_is_strategy_minus_benchmark():
    r = cell(make_df(), 20, make_setup())
    assert r["excess"] == pytest.approx(
        r["strategy_return"] - r["benchmark_return"]
    )


def test_benchmark_buy_hold_path():
    df = make_df(kind="up")
    r = cell(df, 20, make_setup())
    assert r["benchmark_return"] == pytest.approx(
        df["close"].iloc[-1] / df["close"].iloc[0] - 1
    )
    assert r["benchmark_max_drawdown"] <= 0


def test_drawdown_improvement_sign():
    r = cell(make_df(), 20, make_setup())
    assert r["drawdown_improvement"] == pytest.approx(
        r["strategy_max_drawdown"] - r["benchmark_max_drawdown"]
    )


@pytest.mark.parametrize("kind", ["flat", "up", "down"])
def test_cell_all_metrics_finite(kind):
    r = cell(make_df(kind=kind), 20, make_setup())
    for key in ("excess", "strategy_max_drawdown", "drawdown_improvement", "trades"):
        assert np.isfinite(r[key]) or isinstance(r[key], int)


def test_period_variants_produce_cells():
    df = make_df()
    rs = [cell(df, p, make_setup()) for p in (20, 60, 120)]
    assert [r["period"] for r in rs] == [20, 60, 120]
