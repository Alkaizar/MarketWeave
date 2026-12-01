"""股债平衡稳健性验证：3 比例 × 2 标的 × 3 区间，季度再平衡。

对每个组合算再平衡贡献（策略收益 − 同比例买入持有）与回撤优势（相对满仓股票），
汇总看 50/50 的 +5.1% 是否为假阳性。
用法：python scripts/etf/etf_balanced_robustness.py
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

from optionlab.etf.balanced import (  # noqa: E402
    Setup,
    buy_hold_balanced,
    load_daily,
    metrics,
    run_backtest,
)

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "balanced_robustness.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "balanced_robustness.json"


def cell(df: pd.DataFrame, ratio: float, su: dict, fixed: dict) -> dict:
    """跑一个 (比例, 标的, 区间) 组合。"""
    setup = Setup(
        capital=su["capital"], commission=su["commission"],
        min_commission=su["min_commission"], cash_interest=su["cash_interest"],
        stock_ratio=ratio, rebalance=fixed["rebalance"],
    )
    res = run_backtest(df, setup)
    m = metrics(res["equity"])
    close = df["close"].to_numpy()
    stock = metrics(close / close[0] * su["capital"])
    hold = metrics(buy_hold_balanced(df, setup))
    return {
        "ratio": ratio,
        "return": m["total_return"],
        "max_drawdown": m["max_drawdown"],
        "sharpe": m["sharpe"],
        "calmar": m["calmar"],
        "n_rebalances": len(res["rebalances"]),
        "contribution": m["total_return"] - hold["total_return"],
        "dd_advantage": m["max_drawdown"] - stock["max_drawdown"],
        "benchmark_return": stock["total_return"],
        "benchmark_max_drawdown": stock["max_drawdown"],
        "hold_return": hold["total_return"],
    }


def main() -> None:
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    su, fx = cfg["setup"], cfg["fixed"]
    intervals = cfg["intervals"]
    ratios = fx["stock_ratios"]

    matrix: dict[str, dict] = {}
    for symbol in su["symbols"]:
        matrix[symbol] = {}
        for iv in intervals:
            df = load_daily(
                PROJECT_ROOT / "data" / symbol / "etf_daily.csv",
                iv["start"], iv["end"],
            )
            matrix[symbol][iv["key"]] = {
                "period": [iv["start"], iv["end"]],
                "rows": len(df),
                "cells": [cell(df, r, su, fx) for r in ratios],
            }
            contribs = [
                round(c["contribution"], 4)
                for c in matrix[symbol][iv["key"]]["cells"]
            ]
            print(
                f"{symbol} {iv['key']} rows={len(df)} contrib={contribs}",
                flush=True,
            )

    # 稳定性汇总：按比例聚合（跨标的×区间），看贡献符号一致性与均值
    summary: dict[str, dict] = {}
    for ratio in ratios:
        tag = f"{int(ratio * 100)}"
        all_cells = [
            c
            for symbol in su["symbols"]
            for iv in intervals
            for c in matrix[symbol][iv["key"]]["cells"]
            if c["ratio"] == ratio
        ]
        contribs = [c["contribution"] for c in all_cells]
        summary[tag] = {
            "n": len(all_cells),
            "positive_count": sum(1 for x in contribs if x > 0),
            "mean_contribution": float(np.mean(contribs)),
            "min_contribution": float(np.min(contribs)),
            "max_contribution": float(np.max(contribs)),
            "mean_dd_advantage": float(np.mean([c["dd_advantage"] for c in all_cells])),
            "dd_advantage_pass_count": sum(
                1 for c in all_cells
                if c["dd_advantage"] >= cfg["criteria"]["min_drawdown_advantage"]
            ),
        }

    verdict = {}
    for tag, s in summary.items():
        verdict[tag] = {
            "positive_rate": s["positive_count"] / s["n"],
            "contribution_stable": (
                s["positive_count"] / s["n"]
                >= cfg["criteria"]["min_contribution_positive_rate"]
            ),
            "dd_stable": (
                s["dd_advantage_pass_count"] / s["n"]
                >= cfg["criteria"]["min_contribution_positive_rate"]
            ),
        }
        verdict[tag]["pass"] = (
            verdict[tag]["contribution_stable"] and verdict[tag]["dd_stable"]
        )

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_balanced_robustness.py",
            "family": cfg["family"],
            "specification": cfg["specification"],
            "symbols": su["symbols"],
            "intervals": intervals,
            "ratios": ratios,
            "setup": su,
            "criteria": cfg["criteria"],
            "note": (
                "稳健性验证：3 比例 × 2 标的 × 3 区间，季度再平衡。"
                "再平衡贡献 = 策略收益 − 同比例买入持有；回撤优势 = 策略回撤 − 满仓股票回撤。"
                "两段区间各约 4.8 年、有重叠；单标的单比例结论不可外推，"
                "仅当某比例在多数组合中贡献为正且回撤优势达标时才视为稳健。"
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
                    "mean_contrib": round(s["mean_contribution"], 4),
                    "min_contrib": round(s["min_contribution"], 4),
                    "dd_pass": f"{s['dd_advantage_pass_count']}/{s['n']}",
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
