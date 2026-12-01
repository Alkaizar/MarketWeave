"""价格穿越均线：510300 / 510050 多区间对比入口。

不做 IS/OOS 划分，三段对齐区间并排比较；显式计算超额 = 策略收益 - 基准收益。
用法：python scripts/etf/etf_price_ma_intervals.py
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from optionlab.etf.price_ma import (  # noqa: E402
    Setup,
    SignalParams,
    load_daily,
    metrics,
    run_backtest,
)

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "price_ma_intervals.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "price_ma_intervals.json"


def cell(df, period: int, setup: Setup) -> dict:
    """跑一个 (区间, 标的, 规格) 格子，返回对比指标。"""
    res = run_backtest(df, SignalParams(period=period), setup)
    eq = np.asarray(res["equity"])
    m = metrics(eq)
    close = df["close"].to_numpy()
    bh_eq = close / close[0] * setup.capital
    bh = metrics(bh_eq)
    return {
        "period": period,
        "strategy_return": m["total_return"],
        "benchmark_return": bh["total_return"],
        "excess": m["total_return"] - bh["total_return"],
        "strategy_max_drawdown": m["max_drawdown"],
        "benchmark_max_drawdown": bh["max_drawdown"],
        "drawdown_improvement": m["max_drawdown"] - bh["max_drawdown"],
        "trades": len(res["trades"]),
        "strategy_calmar": m["calmar"],
        "benchmark_calmar": bh["calmar"],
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
    )
    intervals = cfg["intervals"]
    if args.limit:
        intervals = intervals[: args.limit]
    periods = cfg["search"]["periods"]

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
                "cells": [cell(df, p, setup) for p in periods],
            }
            print(
                f"{symbol} seg{k + 1} {iv['start']}~{iv['end']} rows={len(df)}",
                flush=True,
            )

    summary: dict[str, dict] = {}
    for symbol in su["symbols"]:
        for p in periods:
            cells = [
                matrix[symbol][f"interval_{k + 1}"]["cells"][i]
                for k in range(len(intervals))
                for i, pp in enumerate(periods)
                if pp == p
            ]
            summary[f"{symbol}_MA{p}"] = {
                "excess_positive_count": sum(1 for c in cells if c["excess"] > 0),
                "n_intervals": len(cells),
                "mean_excess": float(np.mean([c["excess"] for c in cells])),
                "mean_drawdown_improvement": float(
                    np.mean([c["drawdown_improvement"] for c in cells])
                ),
            }

    crit = cfg["criteria"]
    conclusion = {}
    for symbol in su["symbols"]:
        for p in periods:
            cells = [
                matrix[symbol][f"interval_{k + 1}"]["cells"][i]
                for k in range(len(intervals))
                for i, pp in enumerate(periods)
                if pp == p
            ]
            acceptable = sum(
                1 for c in cells
                if c["strategy_max_drawdown"] >= crit["acceptable_max_drawdown"]
                and c["strategy_return"] >= 0
            )
            conclusion[f"{symbol}_MA{p}"] = {
                "acceptable_intervals": acceptable,
                "n_intervals": len(cells),
                "pass": acceptable >= 2,
            }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_price_ma_intervals.py",
            "family": cfg["family"],
            "specification": cfg["specification"],
            "symbols": su["symbols"],
            "intervals": intervals,
            "setup": su,
            "fixed": cfg["fixed"],
            "criteria": crit,
            "limit_mode": bool(args.limit),
            "note": (
                "三段对齐区间覆盖共同日历 2830/2867 行（98.7%），段间重叠 ≤30%，"
                "非独立样本；仅报描述统计，不做显著性推断。"
                "基准净收益非精确为零，超额均显式计算为策略收益减基准收益。"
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
                    "mean_dd_improve": round(v["mean_drawdown_improvement"], 4),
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
