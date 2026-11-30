"""Logistic 函数精调：三参数坐标下降，确认函数化方案的真实潜力。

横向对比（scan_function_forms.py）中 logistic 三标的全胜且平原性最好，
但最优 c/λ 顶到粗网格边界。本脚本扩大范围做多轮坐标下降，收敛后
与当前离散档位方案公平对比。

用法：python scripts/options/optimize_logistic.py [--symbols 510300 510500 159915]
输出：outputs/backtest/logistic_optimized.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

from optionlab.backtest import load_backtest_config, prepare_data, run_backtest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
BT = PROJECT_ROOT / "outputs" / "backtest"
OUTPUT = BT / "logistic_optimized.json"
from universe import option_symbols, ref_full_sample  # noqa: E402

# 坐标下降的扫描范围与步长
RANGES = {
    "c": (0.20, 0.80, 0.02),
    "lambda": (1.0, 14.0, 0.25),
    "x0": (0.50, 1.50, 0.05),
}


def score(perf) -> float:
    r = max(0.0, perf.annualized_return)
    c = perf.calmar_ratio
    if c <= 0:
        return 0.0
    return math.sqrt((r / (r + 0.05)) * (c / (c + 1)))


def make_cfg(sym: str, p: dict, pre):
    cfg = load_backtest_config()
    cfg.backtest.symbol = sym
    cfg.strategy.dynamic_floor.enabled = True
    cfg.strategy.dynamic_floor.mode = "formula"
    cfg.strategy.dynamic_floor.formula_type = "logistic"
    cfg.strategy.dynamic_floor.formula_ref = ref_full_sample(sym)
    cfg.strategy.dynamic_floor.formula_c = p["c"]
    cfg.strategy.dynamic_floor.formula_lambda = p["lambda"]
    cfg.strategy.dynamic_floor.formula_x0 = p["x0"]
    return run_backtest(cfg, preloaded=pre)


def grid_values(key: str) -> list[float]:
    lo, hi, step = RANGES[key]
    n = round((hi - lo) / step) + 1
    return [round(lo + i * step, 4) for i in range(n)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=option_symbols())
    args = ap.parse_args()

    out = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "method": "logistic 三参数多轮坐标下降，每轮全域扫描至收敛",
            "objective": "√[年化/(年化+5%) × 卡玛/(卡玛+1)]",
            "ranges": RANGES,
            "reference_prices": {s: ref_full_sample(s) for s in option_symbols()},
        },
        "symbols": {},
    }
    for sym in args.symbols:
        cfg = load_backtest_config()
        cfg.backtest.symbol = sym
        pre = prepare_data(cfg)

        cur = {"c": 0.45, "lambda": 6.0, "x0": 0.9}
        cur_perf = make_cfg(sym, cur, pre).performance
        cur_score = score(cur_perf)
        trace = [{"round": 0, "params": cur.copy(), "score": round(cur_score, 6)}]
        print(f"\n{sym} 起点 {cur} 分{cur_score:.4f}")

        for rd in range(1, 16):
            changed = False
            for key in ("c", "lambda", "x0"):
                best_v, best_s = cur[key], cur_score
                for v in grid_values(key):
                    test = cur.copy()
                    test[key] = v
                    s = score(make_cfg(sym, test, pre).performance)
                    if s > best_s + 1e-9:
                        best_v, best_s = v, s
                if best_v != cur[key]:
                    cur[key] = best_v
                    cur_score = best_s
                    changed = True
                    print(f"  轮{rd} {key}→{best_v} 分{best_s:.4f}")
            trace.append({"round": rd, "params": cur.copy(), "score": round(cur_score, 6)})
            if not changed:
                print(f"  收敛于轮{rd}: {cur} 分{cur_score:.4f}")
                break

        perf = make_cfg(sym, cur, pre).performance
        out["symbols"][sym] = {
            "optimal_params": cur,
            "optimal_score": round(cur_score, 6),
            "optimal_perf": {
                "annualized_return": round(perf.annualized_return, 6),
                "max_drawdown": round(perf.max_drawdown, 6),
                "calmar_ratio": round(perf.calmar_ratio, 6),
            },
            "at_boundary": any(
                cur[k] in (RANGES[k][0], RANGES[k][1]) for k in cur
            ),
            "converged": len(trace) > 1 and trace[-1]["params"] == trace[-2]["params"],
            "rounds": len(trace) - 1,
            "trace": trace,
        }

    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写入: {OUTPUT}")
    for sym, r in out["symbols"].items():
        print(
            f"{sym}: {r['optimal_params']} 分{r['optimal_score']:.4f} "
            f"边界={r['at_boundary']} 收敛={r['converged']}"
        )


if __name__ == "__main__":
    main()
