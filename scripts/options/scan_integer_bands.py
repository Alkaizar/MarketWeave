"""整数百分比保证金档位扫描（可读性与稳健性兼顾）。

背景：scale/offset 连续扰动会产生 15.456% 这类三位小数比例——难以人工核对，
且对张数取整边界敏感。本脚本在**整数百分比**网格上扫描，输出可复现的调参证据，
结构兼容 tuning_{symbol}.json（供 select_primary.py 读取局部 CV）。

用法（--levels 每组对应一个非零档的候选整数百分比，逗号分隔）：
    python scripts/options/scan_integer_bands.py --symbol 510300 --prototype dyn_300_boost \
        --levels 36,37,38,39,40 36,37,38,39 26,27,28,29 14,15,16,17 8,9,10
    python scripts/options/scan_integer_bands.py --symbol 510500 --prototype dyn_500_tuned \
        --levels 16,17,18,19,20 13,14,15,16 7,8,9 3,4

输出：outputs/backtest/tuning_{symbol}.json（覆盖旧的小数扫描证据）
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import statistics
import sys
from datetime import date
from pathlib import Path

import yaml
from build_report_data import apply_params

from optionlab.backtest import prepare_data, run_backtest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
BT = PROJECT_ROOT / "outputs" / "backtest"
REGISTRY = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"


def score(annualized: float, calmar: float) -> float:
    g = max(0.0, annualized) / (max(0.0, annualized) + 0.05)
    f = max(0.0, calmar) / (max(0.0, calmar) + 1.0)
    return math.sqrt(g * f) if g > 0 and f > 0 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--prototype", required=True)
    ap.add_argument("--levels", nargs="+", required=True,
                    help="每个非零档的候选整数百分比，空格分隔多组；组数须与原型非零档数一致")
    args = ap.parse_args()

    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    fam = next(
        f for f in registry["symbols"][args.symbol]["families"]
        if f["key"] == "dynamic_floor"
    )
    proto = next(v for v in fam["variants"] if v["key"] == args.prototype)
    n_bands = len(proto["params"]["strategy.dynamic_floor.bands"])
    if len(args.levels) != n_bands - 1:
        raise ValueError(
            f"候选档组数 {len(args.levels)} ≠ 原型非零档数 {n_bands - 1}"
        )
    grids = [[int(x) for x in group.split(",")] for group in args.levels]

    cfg = apply_params(proto)
    cfg.backtest.symbol = args.symbol
    pre = prepare_data(cfg)

    points: list[dict] = []
    for combo in itertools.product(*grids):
        pcts = list(combo)
        if any(pcts[i] < pcts[i + 1] for i in range(len(pcts) - 1)):
            continue  # 非递减档位无意义
        bands = [p / 100 for p in pcts] + [0.0]
        variant = {
            "params": {
                **proto["params"],
                "strategy.dynamic_floor.bands": [
                    {"upper": b["upper"], "ratio": val}
                    for b, val in zip(
                        proto["params"]["strategy.dynamic_floor.bands"], bands, strict=True
                    )
                ],
            }
        }
        c = apply_params(variant)
        c.backtest.symbol = args.symbol
        perf = run_backtest(c, preloaded=pre).performance
        points.append({
            "bands_pct": pcts,
            "annualized": round(perf.annualized_return, 6),
            "drawdown": round(perf.max_drawdown, 6),
            "calmar": round(perf.calmar_ratio or 0.0, 4),
            "score": round(score(perf.annualized_return, perf.calmar_ratio or 0.0), 6),
        })

    # 邻域稳健性：按各档 ±1% 的十字邻域（同 b1~b4，b0±1）算 CV
    for p in points:
        neighbors = [
            q["score"] for q in points
            if q["bands_pct"][1:] == p["bands_pct"][1:]
            and abs(q["bands_pct"][0] - p["bands_pct"][0]) == 1
        ]
        if len(neighbors) >= 2:
            mean = abs(statistics.mean(neighbors))
            p["neighbor_cv"] = round(statistics.pstdev(neighbors) / mean, 4) if mean else 0.0
            p["neighbor_min"] = round(min(neighbors), 6)
        else:
            p["neighbor_cv"] = 0.0
            p["neighbor_min"] = p["score"]

    stable = [
        p for p in points
        if p["neighbor_cv"] < 0.15 and p["neighbor_min"] > 0
    ]
    pool = stable or points
    best = max(pool, key=lambda p: p["score"])
    out = {
        "meta": {
            "symbol": args.symbol, "family": "dynamic_floor",
            "prototype": args.prototype,
            "method": "整数百分比档位扫描",
            "grid": [args.levels],
            "objective": "√[年化/(年化+5%) × 卡玛/(卡玛+1)]（几何平均）",
            "generated_at": date.today().isoformat(),
        },
        "points": points,
        "recommended": {
            "bands_pct": best["bands_pct"],
            "annualized": best["annualized"], "drawdown": best["drawdown"],
            "calmar": best["calmar"], "score": best["score"],
            "neighbor_cv": best["neighbor_cv"], "neighbor_min": best["neighbor_min"],
        },
    }
    path = BT / f"tuning_{args.symbol}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"扫描 {len(points)} 点，推荐 {best['bands_pct']}%：分 {best['score']:.4f} "
          f"年化 {best['annualized']:+.2%} 卡玛 {best['calmar']:.3f} → {path}")


if __name__ == "__main__":
    main()
