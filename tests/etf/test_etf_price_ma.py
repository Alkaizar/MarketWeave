"""价格-均线引擎单元测试：全部合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from optionlab.etf.price_ma import (  # noqa: E402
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
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {"date": dates, "open": open_, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )


def test_cross_generates_buy_then_sell():
    res = run_backtest(make_df(), SignalParams(period=20), make_setup())
    assert res["trades"]
    sides = [t["side"] for t in res["trades"]]
    assert sides[0] == "buy"
    pos = 0
    for side in sides:
        if side == "buy":
            assert pos == 0
            pos = 1
        else:
            assert pos == 1
            pos = 0


def test_no_future_function_fill_at_next_open():
    """信号在 T 日收盘确认，成交必须是 T+1 日开盘价。"""
    df = make_df()
    res = run_backtest(df, SignalParams(period=20), make_setup())
    first = res["trades"][0]
    buy_idx = res["dates"].index(first["date"])
    assert buy_idx > 20
    assert first["price"] == pytest.approx(df["open"].iloc[buy_idx])


def test_position_cross_confirmed_at_close():
    """买入日的前一日收盘价须在 MA 之上、当日收盘价在 MA 之上（上穿）。"""
    df = make_df()
    res = run_backtest(df, SignalParams(period=20), make_setup())
    buy_idx = res["dates"].index(res["trades"][0]["date"])
    signal_day = buy_idx - 1
    ma = df["close"].rolling(20, min_periods=20).mean()
    assert df["close"].iloc[signal_day - 1] <= ma.iloc[signal_day - 1]
    assert df["close"].iloc[signal_day] > ma.iloc[signal_day]


def test_binary_position_and_no_negative_cash():
    res = run_backtest(make_df(), SignalParams(period=20), make_setup())
    assert res["final_cash"] >= -1e-6
    assert res["final_shares"] >= 0


def test_period_too_long_raises():
    with pytest.raises(ValueError):
        run_backtest(make_df(n=30), SignalParams(period=60), make_setup())


@pytest.mark.parametrize("kind", ["wave", "up", "down"])
def test_various_markets(kind):
    res = run_backtest(make_df(kind=kind), SignalParams(period=20), make_setup())
    m = metrics(res["equity"])
    assert np.isfinite(m["calmar"])
    assert len(res["equity"]) == 400


def test_commission_reduces_equity():
    df = make_df()
    p = SignalParams(period=20)
    base = run_backtest(df, p, make_setup())
    costly = Setup(**{**make_setup().__dict__, "commission": 0.01, "min_commission": 5})
    charged = run_backtest(df, p, costly)
    assert charged["equity"][-1] < base["equity"][-1]


def test_load_daily_utf8_bom(tmp_path):
    df = make_df(n=100)
    path = tmp_path / "etf_daily.csv"
    df.to_csv(path, index=False, encoding="utf-8-sig")
    loaded = load_daily(path, "2020-01-01", "2020-12-31")
    assert len(loaded) > 0
