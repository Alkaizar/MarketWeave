"""生成基金侧页面用的权益曲线数据（月度采样）。

从现有引擎重跑四个主方案的净值，按月采样后写 outputs/etf/equity_curves.json，
供页面画 SVG。不动任何现有产物。
用法：python scripts/etf/etf_equity_curves.py
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from optionlab.etf.balanced import Setup as BalSetup  # noqa: E402
from optionlab.etf.balanced import load_daily as bal_load  # noqa: E402
from optionlab.etf.balanced import run_backtest as bal_run  # noqa: E402
from optionlab.etf.grid_extreme import Params  # noqa: E402
from optionlab.etf.grid_extreme import Setup as GridSetup  # noqa: E402
from optionlab.etf.grid_extreme import load_daily as grid_load  # noqa: E402
from optionlab.etf.grid_extreme import run_backtest as grid_run  # noqa: E402
from optionlab.etf.trend import Setup as TrendSetup  # noqa: E402
from optionlab.etf.trend import SignalParams  # noqa: E402
from optionlab.etf.trend import load_daily as trend_load  # noqa: E402
from optionlab.etf.trend import run_backtest as trend_run  # noqa: E402

OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "equity_curves.json"
CAPITAL = 1_000_000
START, END = "2016-12-01", "2026-11-27"


def sample(df: pd.DataFrame, equity: np.ndarray) -> dict:
    """按月最后一个交易日采样净值，起点必含。"""
    s = pd.Series(equity, index=pd.DatetimeIndex(df["date"]))
    monthly = s.resample("ME").last().dropna()
    points = [(str(s.index[0].date()), float(s.iloc[0]))]
    points += [(str(d.date()), float(v)) for d, v in monthly.items()]
    # 月末采样可能漏掉最后一天，补上
    last_date = str(s.index[-1].date())
    if points[-1][0] != last_date:
        points.append((last_date, float(s.iloc[-1])))
    return {"dates": [p[0] for p in points], "values": [p[1] for p in points]}


def main() -> None:
    curves: dict[str, dict] = {}

    # 1. Grid：固定起点 20 格等金额，510300
    sym = "510300"
    full = pd.read_csv(
        PROJECT_ROOT / "data" / sym / "etf_daily.csv",
        encoding="utf-8-sig", parse_dates=["date"],
    ).sort_values("date").reset_index(drop=True)
    gdf = grid_load(PROJECT_ROOT / "data" / sym / "etf_daily.csv", START, END)
    gsetup = GridSetup(
        symbol=sym, capital=CAPITAL, commission=0.0001,
        min_commission=0, slippage=0, stamp_tax=0, cash_interest=0.02,
    )
    gparams = Params(
        lookback=1000, grids=20, sizing="equal_amount", init_position=0.5,
        share_per_grid=1000, amount_per_grid=20000,
        pyramid_base=10000, pyramid_factor=1.2,
        boundary_mode="fixed_start", start=START,
    )
    gres = grid_run(gdf, gparams, gsetup, full_df=full)
    curves["grid"] = sample(gdf, np.asarray(gres["equity"]))

    # 2. Balance：50/50 季度，510300
    bdf = bal_load(PROJECT_ROOT / "data" / sym / "etf_daily.csv", START, END)
    bsetup = BalSetup(
        capital=CAPITAL, commission=0.0001, min_commission=0,
        cash_interest=0.02, stock_ratio=0.5, rebalance="quarterly",
    )
    bres = bal_run(bdf, bsetup)
    curves["balance"] = sample(bdf, np.asarray(bres["equity"]))

    # 3. Trend：双均线 MA10/60（510300 多段常见规格）
    tdf = trend_load(PROJECT_ROOT / "data" / sym / "etf_daily.csv", START, END)
    tsetup = TrendSetup(
        symbol=sym, capital=CAPITAL, commission=0.0001,
        min_commission=0, slippage=0, stamp_tax=0,
    )
    tres = trend_run(tdf, SignalParams(fast=10, slow=60), tsetup)
    curves["trend"] = sample(tdf, np.asarray(tres["equity"]))

    # 4. 基准：510300 买入持有
    close = bdf["close"].to_numpy()
    curves["benchmark"] = sample(bdf, close / close[0] * CAPITAL)

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_equity_curves.py",
            "period": [START, END],
            "symbol": sym,
            "capital": CAPITAL,
            "sampling": "month_end",
            "note": (
                "四方案均为 510300 近十年：Grid=固定起点20格等金额、"
                "Balance=50/50季度、Trend=MA10/60 双均线、基准=买入持有。"
                "月末采样，仅供页面绘图，不替代完整回测指标。"
            ),
        },
        "curves": curves,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for key, c in curves.items():
        print(
            f"{key}: {len(c['dates'])} points, "
            f"{c['values'][0]:.0f} -> {c['values'][-1]:.0f}"
        )


if __name__ == "__main__":
    main()
