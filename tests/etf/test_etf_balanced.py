"""股债平衡引擎测试：合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from optionlab.etf.balanced import (  # noqa: E402
    Setup,
    buy_hold_balanced,
    metrics,
    run_backtest,
)


def make_setup(ratio: float = 0.5, freq: str = "quarterly", rate: float = 0.0) -> Setup:
    return Setup(
        capital=1_000_000, commission=0.0001, min_commission=0,
        cash_interest=rate, stock_ratio=ratio, rebalance=freq,
    )


def make_df(n: int = 200) -> pd.DataFrame:
    dates = pd.bdate_range("2020-01-01", periods=n)
    x = np.linspace(0, 10 * np.pi, n)
    close = 4.0 + 0.5 * np.sin(x)
    return pd.DataFrame(
        {"date": dates, "open": close, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )


def test_rebalance_restores_target_weight():
    """每个再平衡日后股票权重应回到 50%。"""
    df = make_df()
    res = run_backtest(df, make_setup(freq="monthly"))
    assert res["rebalances"]
    for rb in res["rebalances"]:
        assert rb["weight_after"] == pytest.approx(0.5, abs=1e-5)


def test_rebalance_frequency_counts():
    df = make_df(n=500)
    q = run_backtest(df, make_setup(freq="quarterly"))
    m = run_backtest(df, make_setup(freq="monthly"))
    assert len(m["rebalances"]) > len(q["rebalances"])
    assert len(q["rebalances"]) >= 4  # 约 2 年，至少 4 个季度


def test_cash_interest_accrues():
    df = make_df(n=252)
    no_int = run_backtest(df, make_setup(rate=0.0))
    with_int = run_backtest(df, make_setup(rate=0.02))
    assert with_int["equity"][-1] > no_int["equity"][-1]
    assert with_int["final_cash"] > no_int["final_cash"]


def test_buy_hold_balanced_drifts():
    """再平衡日权重回到 50%，不再平衡组同期权重已漂移。"""
    df = make_df()
    res = run_backtest(df, make_setup(freq="monthly"))
    hold_eq = buy_hold_balanced(df, make_setup())
    close = df["close"].to_numpy()
    hold_shares = make_setup().capital * 0.5 / close[0]
    hold_weight = hold_shares * close / hold_eq
    assert len(hold_eq) == len(df)
    rb_dates = {r["date"] for r in res["rebalances"]}
    rb_indices = [
        i for i, d in enumerate(res["dates"]) if d in rb_dates
    ]
    # 再平衡日：策略权重≈0.5，对照组权重偏离
    for i in rb_indices[:3]:
        assert res["stock_weight"][i] == pytest.approx(0.5, abs=1e-5)
        assert abs(hold_weight[i] - 0.5) > 1e-3


def test_no_lookahead_in_rebalance():
    """再平衡只用当日收盘价，不含未来数据。"""
    df = make_df()
    base = run_backtest(df, make_setup(freq="monthly"))
    idx = df.index[
        df["date"] == pd.Timestamp(base["rebalances"][0]["date"])
    ][0]
    tampered = df.copy()
    tampered.loc[idx + 1:, "close"] *= 2
    changed = run_backtest(tampered, make_setup(freq="monthly"))
    assert base["rebalances"][0]["weight_after"] == pytest.approx(
        changed["rebalances"][0]["weight_after"], abs=1e-6
    )


def test_invalid_ratio_and_freq():
    df = make_df()
    with pytest.raises(ValueError):
        run_backtest(df, make_setup(ratio=1.0))
    with pytest.raises(ValueError):
        run_backtest(df, make_setup(freq="yearly"))


def test_metrics_finite():
    m = metrics(run_backtest(make_df(), make_setup())["equity"])
    for k in ("total_return", "ann_return", "max_drawdown", "sharpe", "calmar"):
        assert np.isfinite(m[k])


def test_zero_vol_sharpe_is_zero():
    """纯理财等零波动序列，夏普应为 0 而非除零的极大值。"""
    daily = (1 + 0.02) ** (1 / 252) - 1
    eq = 100 * (1 + daily) ** np.arange(252)  # 固定日收益率 → 零波动
    m = metrics(eq)
    assert m["sharpe"] == 0.0
    assert np.isfinite(m["sharpe"])
