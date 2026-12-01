"""1000 日极值网格：510300 / 510050 后两段对齐区间对比入口。

显式计算超额 = 策略收益 - 基准收益，与 price_ma_intervals.py 口径一致。
用法：python scripts/etf/etf_grid_extreme.py
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import yaml

if TYPE_CHECKING:
    import pandas as pd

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

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "grid_extreme.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "grid_extreme.json"


def cell(df: pd.DataFrame, sizing: str, setup: Setup, fixed: dict, sp: dict) -> dict:
    """跑一个 (区间, 标的, 仓位方式) 格子。"""
    params = Params(
        lookback=fixed["lookback"],
        grids=fixed["grids"],
        sizing=sizing,
        init_position=fixed["init_position"],
        share_per_grid=sp["share_per_grid"],
        amount_per_grid=sp["amount_per_grid"],
        pyramid_base=sp["pyramid_base"],
        pyramid_factor=sp["pyramid_factor"],
    )
    res = run_backtest(df, params, setup)
    eq = np.asarray(res["equity"])
    m = metrics(eq)
    close = df["close"].to_numpy()
    bh = metrics(close / close[0] * setup.capital)
    # 对照：初始 50% 买入后不动、50% 现金吃利息，排除计息贡献看网格真实增量
    hold_eq = np.zeros(len(df))
    h_cash = setup.capital * 0.5
    h_shares = int(setup.capital * 0.5 / close[0])
    daily = (1 + setup.cash_interest) ** (1 / 252) - 1
    for i in range(len(df)):
        if i > 0:
            h_cash *= 1 + daily
        hold_eq[i] = h_cash + h_shares * close[i]
    hold = metrics(hold_eq)
    return {
        "sizing": sizing,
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="仅跑前 N 段（冒烟测试）")
    args = ap.parse_args()

    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    su = cfg["setup"]
    setup = Setup(
        symbol="",
        capital=su["capital"],
        commission=su["commission"],
        min_commission=su["min_commission"],
        slippage=su["slippage"],
        stamp_tax=su["stamp_tax"],
        cash_interest=su.get("cash_interest", 0.0),
    )
    intervals = cfg["intervals"]
    if args.limit:
        intervals = intervals[: args.limit]
    sizings = cfg["search"]["sizing"]

    matrix: dict[str, dict] = {}
    for symbol in su["symbols"]:
        path = PROJECT_ROOT / "data" / symbol / "etf_daily.csv"
        matrix[symbol] = {}
        for k, iv in enumerate(intervals):
            df = load_daily(path, iv["start"], iv["end"])
            matrix[symbol][f"interval_{k + 1}"] = {
                "start": iv["start"],
                "end": iv["end"],
                "rows": len(df),
                "cells": [
                    cell(df, s, setup, cfg["fixed"], cfg["sizing_params"])
                    for s in sizings
                ],
            }
            print(
                f"{symbol} seg{k + 1} {iv['start']}~{iv['end']} rows={len(df)}",
                flush=True,
            )

    summary: dict[str, dict] = {}
    for symbol in su["symbols"]:
        for sizing in sizings:
            cells = [
                matrix[symbol][f"interval_{k + 1}"]["cells"][i]
                for k in range(len(intervals))
                for i, ss in enumerate(sizings)
                if ss == sizing
            ]
            summary[f"{symbol}_{sizing}"] = {
                "excess_positive_count": sum(1 for c in cells if c["excess"] > 0),
                "n_intervals": len(cells),
                "mean_excess": float(np.mean([c["excess"] for c in cells])),
                "mean_drawdown_improvement": float(
                    np.mean([c["drawdown_improvement"] for c in cells])
                ),
                "mean_grid_alpha": float(np.mean([c["grid_alpha"] for c in cells])),
                "grid_alpha_positive_count": sum(1 for c in cells if c["grid_alpha"] > 0),
                "min_trades": min(c["trades"] for c in cells),
                "low_activity_warning": any(c["trades"] < 10 for c in cells),
            }

    crit = cfg["criteria"]
    conclusion = {}
    for key in summary:
        symbol = key.split("_")[0]
        sizing = "_".join(key.split("_")[1:])
        cells = [
            matrix[symbol][f"interval_{k + 1}"]["cells"][i]
            for k in range(len(intervals))
            for i, ss in enumerate(sizings)
            if ss == sizing
        ]
        acceptable = sum(
            1 for c in cells
            if c["strategy_max_drawdown"] >= crit["acceptable_max_drawdown"]
            and c["strategy_return"] >= 0
        )
        conclusion[key] = {
            "acceptable_intervals": acceptable,
            "n_intervals": len(cells),
            "pass": acceptable >= 2,
        }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_grid_extreme.py",
            "family": cfg["family"],
            "specification": cfg["specification"],
            "symbols": su["symbols"],
            "intervals": intervals,
            "setup": su,
            "fixed": cfg["fixed"],
            "criteria": crit,
            "limit_mode": bool(args.limit),
            "note": (
                "仅用后两段对齐区间：510300 与 510050 的 1000 日预热均可用。"
                "510050 日线已补数至 2005-02-23（16 天重叠校验通过）。"
                "段间非独立、样本数少（2 段），仅报描述统计，不做显著性推断。"
            ),
        },
        "matrix": matrix,
        "summary": summary,
        "conclusion": conclusion,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                key: {
                    "excess_pos": f"{v['excess_positive_count']}/{v['n_intervals']}",
                    "mean_excess": round(v["mean_excess"], 4),
                    "grid_alpha_pos": f"{v['grid_alpha_positive_count']}/{v['n_intervals']}",
                    "mean_grid_alpha": round(v["mean_grid_alpha"], 4),
                    "mean_dd_improve": round(v["mean_drawdown_improvement"], 4),
                    "min_trades": v["min_trades"],
                    "acceptable": f"{conclusion[key]['acceptable_intervals']}/{v['n_intervals']}",
                }
                for key, v in summary.items()
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
