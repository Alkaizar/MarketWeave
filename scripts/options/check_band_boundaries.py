"""检查主方案档位是否落在扫描边界（扫描边界陷阱）。

对每档单独向外扩展扫描（固定其他档），判断当前最优是真实最优点，
还是网格截断导致的假边界。用坐标下降，点数 = Σ每档候选数，约百点。

用法：python scripts/options/check_band_boundaries.py [--symbols 510300 510500]
输出：outputs/backtest/boundary_check.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

import yaml
from build_report_data import apply_params

from optionlab.backtest import prepare_data, run_backtest
from optionlab.backtest.config import BandParams

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
BT = PROJECT_ROOT / "outputs" / "backtest"
REGISTRY = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"
OUTPUT = BT / "boundary_check.json"


def score(perf) -> float:
    g = max(0.0, perf.annualized_return) / (max(0.0, perf.annualized_return) + 0.05)
    f = max(0.0, perf.calmar_ratio) / (max(0.0, perf.calmar_ratio) + 1.0)
    return math.sqrt(g * f) if g > 0 and f > 0 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["510300", "510500"],
                    help="离散档位方案标的（函数化标的无 bands，跳过）")
    args = ap.parse_args()

    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    symbols = args.symbols
    out = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "method": "坐标下降：固定其他档，逐档向外扩展整数百分比扫描",
            "purpose": "检验主方案最优点是否落在旧扫描网格边界（假终点）",
        },
        "symbols": {},
    }

    for sym in symbols:
        reg = registry["symbols"][sym]
        pk = reg["primary"]
        first_variant = reg["families"][0]["variants"][0]
        if "strategy.dynamic_floor.bands" not in first_variant.get("params", {}):
            print(f"[{sym}] 无离散 bands（已函数化），跳过")
            continue
        proto = next(
            v for f in reg["families"] for v in f["variants"] if v["key"] == pk
        )
        base_bands = proto["params"]["strategy.dynamic_floor.bands"]
        base_pcts = [round(b["ratio"] * 100) for b in base_bands[:-1]]
        n = len(base_pcts)

        cfg = apply_params(proto)
        cfg.backtest.symbol = sym
        pre = prepare_data(cfg)

        sym_out = {"primary": pk, "base_pcts": base_pcts, "bands": {}}
        for i in range(n):
            # 每档从 1% 扫到 60%（步长 1），同时保证非递减约束
            lo, hi = 1, 60
            cands = []
            for v in range(lo, hi + 1):
                test = base_pcts.copy()
                test[i] = v
                if any(test[j] < test[j + 1] for j in range(n - 1)):
                    continue  # 非递减无意义
                cands.append(v)
            scores = []
            for v in cands:
                test = base_pcts.copy()
                test[i] = v
                bands = [p / 100 for p in test] + [0.0]
                c = apply_params(proto)
                c.backtest.symbol = sym
                c.strategy.dynamic_floor.bands = [
                    BandParams(upper=b["upper"], ratio=val)
                    for b, val in zip(base_bands, bands, strict=True)
                ]
                r = run_backtest(c, preloaded=pre)
                scores.append((v, round(score(r.performance), 6)))

            best_v, best_s = max(scores, key=lambda x: x[1])
            base_s = next(s for v, s in scores if v == base_pcts[i])
            sym_out["bands"][f"band{i + 1}"] = {
                "current": base_pcts[i],
                "current_score": base_s,
                "best_in_1to60": best_v,
                "best_score": best_s,
                "scan_min": min(cands),
                "scan_max": max(cands),
                "at_edge": best_v in (min(cands), max(cands)),
                "top5": sorted(scores, key=lambda x: x[1], reverse=True)[:5],
            }
            print(
                f"{sym} 档{i + 1}: 当前{base_pcts[i]}% 分{base_s:.4f} → "
                f"全域最优{best_v}% 分{best_s:.4f} "
                f"{'⚠仍边界' if best_v in (min(cands), max(cands)) else '✓内部最优'}"
            )
        out["symbols"][sym] = sym_out

    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n边界检查写入: {OUTPUT}")


if __name__ == "__main__":
    main()
