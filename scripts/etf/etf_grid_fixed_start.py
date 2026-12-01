"""固定起点边界网格：用区间前 1000 日极值锁定边界，测区间3。

边界只用起点之前的数据，全区间不更新、不含未来函数。
显式算 grid_alpha = 策略收益 - 半仓持有+计息收益，排除计息贡献。
用法：python scripts/etf/etf_grid_fixed_start.py
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from optionlab.etf.grid_extreme import (  # noqa: E402
    Params,
    Setup,
    fixed_start_boundaries,
    load_daily,
    metrics,
    run_backtest,
)

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "grid_fixed_start.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "grid_fixed_start.json"


def make_params(sizing: str, fixed: dict, sp: dict, start: str) -> Params:
    return Params(
        lookback=fixed["lookback"],
        grids=fixed["grids"],
        sizing=sizing,
        init_position=fixed["init_position"],
        share_per_grid=sp["share_per_grid"],
        amount_per_grid=sp["amount_per_grid"],
        pyramid_base=sp["pyramid_base"],
        pyramid_factor=sp["pyramid_factor"],
        boundary_mode="fixed_start",
        start=start,
    )


def cell(full: pd.DataFrame, df: pd.DataFrame, sizing: str, setup: Setup,
         fixed: dict, sp: dict, start: str) -> dict:
    """跑一个格子，返回策略/基准/半仓对照指标。"""
    params = make_params(sizing, fixed, sp, start)
    res = run_backtest(df, params, setup, full_df=full)
    m = metrics(np.asarray(res["equity"]))
    close = df["close"].to_numpy()
    bh = metrics(close / close[0] * setup.capital)

    upper, lower = fixed_start_boundaries(
        full, fixed["lookback"], start, str(df["date"].iloc[-1].date())
    )
    h_cash = setup.capital * 0.5
    h_shares = int(setup.capital * 0.5 / close[0])
    daily = (1 + setup.cash_interest) ** (1 / 252) - 1
    hold_eq = np.zeros(len(df))
    for i in range(len(df)):
        if i > 0:
            h_cash *= 1 + daily
        hold_eq[i] = h_cash + h_shares * close[i]
    hold = metrics(hold_eq)

    return {
        "sizing": sizing,
        "boundary_upper": float(upper[0]),
        "boundary_lower": float(lower[0]),
        "boundary_width_pct": float((upper[0] - lower[0]) / ((upper[0] + lower[0]) / 2) * 100),
        "strategy_return": m["total_return"],
        "benchmark_return": bh["total_return"],
        "excess": m["total_return"] - bh["total_return"],
        "hold_half_return": hold["total_return"],
        "grid_alpha": m["total_return"] - hold["total_return"],
        "strategy_max_drawdown": m["max_drawdown"],
        "benchmark_max_drawdown": bh["max_drawdown"],
        "drawdown_improvement": m["max_drawdown"] - bh["max_drawdown"],
        "trades": len(res["trades"]),
    }


def main() -> None:
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    su = cfg["setup"]
    start = cfg["intervals"][0]["start"]
    end = cfg["intervals"][0]["end"]
    setup = Setup(
        symbol="", capital=su["capital"], commission=su["commission"],
        min_commission=su["min_commission"], slippage=su["slippage"],
        stamp_tax=su["stamp_tax"], cash_interest=su.get("cash_interest", 0.0),
    )
    sizings = cfg["search"]["sizing"]

    matrix: dict[str, dict] = {}
    for symbol in su["symbols"]:
        path = PROJECT_ROOT / "data" / symbol / "etf_daily.csv"
        full = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
        full = full.sort_values("date").reset_index(drop=True)
        df = load_daily(path, start, end)
        matrix[symbol] = {
            "interval": [start, end],
            "rows": len(df),
            "cells": [
                cell(full, df, s, setup, cfg["fixed"], cfg["sizing_params"], start)
                for s in sizings
            ],
        }
        print(f"{symbol} {start}~{end} rows={len(df)}", flush=True)

    summary = {}
    for symbol in su["symbols"]:
        cells = matrix[symbol]["cells"]
        summary[symbol] = {
            "excess_positive_count": sum(1 for c in cells if c["excess"] > 0),
            "grid_alpha_positive_count": sum(1 for c in cells if c["grid_alpha"] > 0),
            "mean_excess": float(np.mean([c["excess"] for c in cells])),
            "mean_grid_alpha": float(np.mean([c["grid_alpha"] for c in cells])),
            "mean_drawdown_improvement": float(
                np.mean([c["drawdown_improvement"] for c in cells])
            ),
            "min_trades": min(c["trades"] for c in cells),
        }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_grid_fixed_start.py",
            "family": cfg["family"],
            "specification": cfg["specification"],
            "symbols": su["symbols"],
            "interval": [start, end],
            "setup": su,
            "fixed": cfg["fixed"],
            "note": (
                "边界用区间起点前 1000 个交易日的 high/low 极值锁定，全区间不更新，"
                "不含区间内数据、无未来函数。grid_alpha 为扣除 2% 计息后的网格真实增量。"
                "单区间结果，仅作描述性对照，不做稳健性推断。"
            ),
        },
        "matrix": matrix,
        "summary": summary,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                k: {
                    "excess_pos": f"{v['excess_positive_count']}/3",
                    "grid_alpha_pos": f"{v['grid_alpha_positive_count']}/3",
                    "mean_excess": round(v["mean_excess"], 4),
                    "mean_grid_alpha": round(v["mean_grid_alpha"], 4),
                    "mean_dd_improve": round(v["mean_drawdown_improvement"], 4),
                    "min_trades": v["min_trades"],
                }
                for k, v in summary.items()
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
