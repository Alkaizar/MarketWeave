"""固定起点极值网格稳健性验证：3 格数 × 2 标的 × 3 区间。

grid_alpha = 策略收益 − 半仓持有+2%计息收益，排除计息贡献后看网格真实增量。
用法：python scripts/etf/etf_grid_robustness.py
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
    load_daily,
    metrics,
    run_backtest,
)

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "grid_robustness.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "grid_robustness.json"


def cell(
    full: pd.DataFrame, df: pd.DataFrame, grids: int,
    setup: Setup, fixed: dict, start: str,
) -> dict:
    """跑一个 (格数, 标的, 区间) 组合。"""
    params = Params(
        lookback=fixed["lookback"], grids=grids,
        sizing=fixed["sizing"], init_position=fixed["init_position"],
        share_per_grid=1000, amount_per_grid=20000,
        pyramid_base=10000, pyramid_factor=1.2,
        boundary_mode="fixed_start", start=start,
    )
    res = run_backtest(df, params, setup, full_df=full)
    m = metrics(np.asarray(res["equity"]))
    close = df["close"].to_numpy()
    bh = metrics(close / close[0] * setup.capital)

    # 半仓持有 + 同样计息的对照组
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
        "grids": grids,
        "return": m["total_return"],
        "benchmark_return": bh["total_return"],
        "excess": m["total_return"] - bh["total_return"],
        "hold_half_return": hold["total_return"],
        "grid_alpha": m["total_return"] - hold["total_return"],
        "max_drawdown": m["max_drawdown"],
        "benchmark_max_drawdown": bh["max_drawdown"],
        "dd_improvement": m["max_drawdown"] - bh["max_drawdown"],
        "trades": len(res["trades"]),
    }


def main() -> None:
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    su, fx = cfg["setup"], cfg["fixed"]
    intervals = cfg["intervals"]
    grids_list = fx["grids"]

    setup = Setup(
        symbol="", capital=su["capital"], commission=su["commission"],
        min_commission=su["min_commission"], slippage=su["slippage"],
        stamp_tax=su["stamp_tax"], cash_interest=su["cash_interest"],
    )

    matrix: dict[str, dict] = {}
    for symbol in su["symbols"]:
        full = pd.read_csv(
            PROJECT_ROOT / "data" / symbol / "etf_daily.csv",
            encoding="utf-8-sig", parse_dates=["date"],
        ).sort_values("date").reset_index(drop=True)
        matrix[symbol] = {}
        for iv in intervals:
            df = load_daily(
                PROJECT_ROOT / "data" / symbol / "etf_daily.csv",
                iv["start"], iv["end"],
            )
            matrix[symbol][iv["key"]] = {
                "period": [iv["start"], iv["end"]],
                "rows": len(df),
                "cells": [
                    cell(full, df, g, setup, fx, iv["start"])
                    for g in grids_list
                ],
            }
            alphas = [
                round(c["grid_alpha"], 4)
                for c in matrix[symbol][iv["key"]]["cells"]
            ]
            print(
                f"{symbol} {iv['key']} rows={len(df)} alpha={alphas}",
                flush=True,
            )

    # 按格数汇总（跨标的 × 区间）
    summary: dict[str, dict] = {}
    for g in grids_list:
        tag = str(g)
        all_cells = [
            c
            for symbol in su["symbols"]
            for iv in intervals
            for c in matrix[symbol][iv["key"]]["cells"]
            if c["grids"] == g
        ]
        alphas = [c["grid_alpha"] for c in all_cells]
        summary[tag] = {
            "n": len(all_cells),
            "positive_count": sum(1 for x in alphas if x > 0),
            "mean_alpha": float(np.mean(alphas)),
            "min_alpha": float(np.min(alphas)),
            "max_alpha": float(np.max(alphas)),
            "mean_dd_improvement": float(np.mean([c["dd_improvement"] for c in all_cells])),
            "min_trades": min(c["trades"] for c in all_cells),
        }

    verdict = {}
    for tag, s in summary.items():
        rate = s["positive_count"] / s["n"]
        verdict[tag] = {
            "positive_rate": rate,
            "pass": (
                rate >= cfg["criteria"]["min_positive_rate"]
                and s["mean_alpha"] > cfg["criteria"]["min_mean_alpha"]
            ),
        }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_grid_robustness.py",
            "family": cfg["family"],
            "specification": cfg["specification"],
            "symbols": su["symbols"],
            "intervals": intervals,
            "grids": grids_list,
            "setup": su,
            "criteria": cfg["criteria"],
            "note": (
                "固定起点极值网格稳健性：3 格数 × 2 标的 × 3 区间。"
                "grid_alpha = 策略收益 − 半仓持有+2%计息，排除计息贡献。"
                "两段区间各约 4.8 年、有重叠；只报描述统计，不做显著性推断。"
            ),
        },
        "matrix": matrix,
        "summary": summary,
        "verdict": verdict,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                tag: {
                    "positive": f"{s['positive_count']}/{s['n']}",
                    "mean_alpha": round(s["mean_alpha"], 4),
                    "min_alpha": round(s["min_alpha"], 4),
                    "min_trades": s["min_trades"],
                    "verdict": verdict[tag]["pass"],
                }
                for tag, s in summary.items()
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
