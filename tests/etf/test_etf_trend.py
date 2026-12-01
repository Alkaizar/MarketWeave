"""趋势引擎单元测试：全部合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from optionlab.etf.trend import (  # noqa: E402
    Setup,
    SignalParams,
    load_daily,
    metrics,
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


def make_df(n: int = 400, kind: str = "wave") -> pd.DataFrame:
    dates = pd.bdate_range("2020-01-01", periods=n)
    x = np.linspace(0, 12 * np.pi, n)
    if kind == "wave":
        close = 3.0 + 0.4 * x + np.sin(x)
    elif kind == "up":
        close = np.linspace(2.0, 5.0, n)
    else:
        close = np.linspace(5.0, 2.0, n)
    open_ = np.concatenate([[close[0]], close[:-1]])  # 当日开盘 = 前日收盘
    return pd.DataFrame(
        {"date": dates, "open": open_, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )


def test_metrics_basic():
    eq = np.array([100.0, 110.0, 99.0, 120.0])
    m = metrics(eq)
    assert m["total_return"] == pytest.approx(0.2)
    assert m["max_drawdown"] < 0
    assert np.isfinite(m["sharpe"])


def test_no_future_function_fill_at_next_open():
    """信号在 T 日收盘确认，成交必须是 T+1 日开盘价。"""
    df = make_df(kind="wave")  # 单调上涨无金叉，用波形确保有交叉
    res = run_backtest(df, SignalParams(fast=5, slow=20), make_setup())
    assert res["trades"]
    first = res["trades"][0]
    # 买入日 index 必须晚于首次金叉确认日；成交价等于当日开盘
    buy_idx = res["dates"].index(first["date"])
    assert buy_idx > 20
    assert first["price"] == pytest.approx(df["open"].iloc[buy_idx])


def test_binary_position_and_no_negative_cash():
    res = run_backtest(make_df(), SignalParams(fast=5, slow=20), make_setup())
    assert res["final_cash"] >= -1e-6
    assert res["final_shares"] >= 0
    sides = [t["side"] for t in res["trades"]]
    # 两态：买入后必须卖出才能再买
    pos = 0
    for side in sides:
        if side == "buy":
            assert pos == 0
            pos = 1
        else:
            assert pos == 1
            pos = 0


def test_slow_too_long_raises():
    with pytest.raises(ValueError):
        run_backtest(make_df(n=30), SignalParams(fast=5, slow=60), make_setup())


@pytest.mark.parametrize("kind", ["wave", "up", "down"])
def test_various_markets(kind):
    res = run_backtest(make_df(kind=kind), SignalParams(fast=10, slow=60), make_setup())
    m = metrics(res["equity"])
    assert np.isfinite(m["calmar"])
    assert len(res["equity"]) == 400


def test_commission_reduces_equity():
    df = make_df()
    p = SignalParams(fast=5, slow=20)
    base = run_backtest(df, p, make_setup())
    costly = Setup(**{**make_setup().__dict__, "commission": 0.01, "min_commission": 5})
    charged = run_backtest(df, p, costly)
    assert charged["equity"][-1] < base["equity"][-1]


def test_load_daily_utf8_bom(tmp_path):
    """合成一份带 BOM 的日线，验证读取兼容。"""
    df = make_df(n=100)
    path = tmp_path / "etf_daily.csv"
    df.to_csv(path, index=False, encoding="utf-8-sig")
    loaded = load_daily(path, "2020-01-01", "2020-12-31")
    assert len(loaded) > 0
    assert "date" in loaded.columns
