"""股债平衡扩展验证：9 标的 × 3 比例 × 3 理财利率，季度再平衡。

检验正贡献是否跨标的成立、2% 假设松开后是否稳健。
各标的用近十年区间，数据不足则从其上市首日起（页面须标注）。
用法：python scripts/etf/etf_balanced_universe.py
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

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "balanced_universe.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "balanced_universe.json"
COMMON_START = "2016-12-01"
COMMON_END = "2026-11-27"


def cell(
    df: pd.DataFrame, ratio: float, rate: float, rebalance: str, su: dict
) -> dict:
    """跑一个 (标的, 比例, 利率, 频率) 组合。"""
    setup = Setup(
        capital=su["capital"], commission=su["commission"],
        min_commission=su["min_commission"], cash_interest=rate,
        stock_ratio=ratio, rebalance=rebalance,
    )
    res = run_backtest(df, setup)
    m = metrics(res["equity"])
    close = df["close"].to_numpy()
    stock = metrics(close / close[0] * su["capital"])
    hold = metrics(buy_hold_balanced(df, setup))
    return {
        "ratio": ratio,
        "rate": rate,
        "rebalance": rebalance,
        "return": m["total_return"],
        "max_drawdown": m["max_drawdown"],
        "sharpe": m["sharpe"],
        "n_rebalances": len(res["rebalances"]),
        "contribution": m["total_return"] - hold["total_return"],
        "dd_advantage": m["max_drawdown"] - stock["max_drawdown"],
        "benchmark_return": stock["total_return"],
        "hold_return": hold["total_return"],
    }


def main() -> None:
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    su = cfg["setup"]
    ratios = cfg["stock_ratios"]
    rates = cfg["cash_rates"]

    matrix: dict[str, dict] = {}
    for symbol in cfg["symbols"]:
        path = PROJECT_ROOT / "data" / symbol / "etf_daily.csv"
        raw = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
        start = max(COMMON_START, str(raw["date"].min().date()))
        df = load_daily(path, start, COMMON_END)
        matrix[symbol] = {
            "period": [str(df["date"].min().date()), str(df["date"].max().date())],
            "rows": len(df),
            "full_decade": start == COMMON_START,
            "cells": [
                cell(df, r, rate, freq, su)
                for r in ratios for rate in rates
                for freq in cfg["setup"]["rebalance_options"]
            ],
        }
        summary = []
        for freq in cfg["setup"]["rebalance_options"]:
            r50 = [
                c for c in matrix[symbol]["cells"]
                if c["ratio"] == 0.5 and c["rebalance"] == freq
            ]
            summary.append(
                f"{freq}:"
                f"{[round(c['contribution'], 3) for c in r50]}"
            )
        print(
            f"{symbol} rows={len(df)} ({matrix[symbol]['period'][0]}) "
            f"50/50 contrib@1,2,3% " + " ".join(summary),
            flush=True,
        )

    # 按频率 × 利率汇总（跨标的 × 比例）与按频率 × 标的汇总
    freqs = cfg["setup"]["rebalance_options"]
    by_rate: dict[str, dict] = {}
    by_symbol: dict[str, dict] = {}
    verdict: dict[str, dict] = {}
    for freq in freqs:
        by_rate[freq] = {}
        by_symbol[freq] = {}
        verdict[freq] = {}
        for rate in rates:
            tag = f"{int(rate * 100)}"
            cells = [
                c for sym in matrix for c in matrix[sym]["cells"]
                if c["rate"] == rate and c["rebalance"] == freq
            ]
            cs = [c["contribution"] for c in cells]
            by_rate[freq][tag] = {
                "n": len(cells),
                "positive_count": sum(1 for x in cs if x > 0),
                "mean_contribution": float(np.mean(cs)),
                "min_contribution": float(np.min(cs)),
            }
            verdict[freq][tag] = {
                "positive_rate": by_rate[freq][tag]["positive_count"] / len(cells),
                "pass": (
                    by_rate[freq][tag]["positive_count"] / len(cells)
                    >= cfg["criteria"]["min_positive_rate"]
                    and float(np.mean(cs)) > cfg["criteria"]["min_mean_contribution"]
                ),
            }
        for sym, payload in matrix.items():
            cells50 = [
                c for c in payload["cells"]
                if c["ratio"] == 0.5 and c["rebalance"] == freq
            ]
            cs = [c["contribution"] for c in cells50]
            by_symbol[freq][sym] = {
                "n": len(cells50),
                "positive_count": sum(1 for x in cs if x > 0),
                "mean_contribution": float(np.mean(cs)),
                "min_contribution": float(np.min(cs)),
            }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_balanced_universe.py",
            "family": cfg["family"],
            "specification": cfg["specification"],
            "symbols": cfg["symbols"],
            "ratios": ratios,
            "rates": rates,
            "rebalance_options": freqs,
            "common_period": [COMMON_START, COMMON_END],
            "setup": su,
            "criteria": cfg["criteria"],
            "note": (
                "9 标的 × 3 比例 × 3 理财利率 × 2 频率 = 162 组，"
                "季度为主、月度对照。各标的优先用近十年区间，数据不足则自上市首日起，"
                "短区间标的与长区间标的不直接比较。"
                "贡献 = 策略收益 − 同比例买入持有（同利率口径）；"
                "只报描述统计，不做显著性推断。"
            ),
        },
        "matrix": matrix,
        "by_rate": by_rate,
        "by_symbol": by_symbol,
        "verdict": verdict,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                freq: {
                    tag: {
                        "positive": f"{s['positive_count']}/{s['n']}",
                        "mean": round(s["mean_contribution"], 4),
                        "verdict": verdict[freq][tag]["pass"],
                    }
                    for tag, s in by_rate[freq].items()
                }
                for freq in freqs
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
