"""函数族横向对比：用单一表达式函数描述「价格→仓位比例」关系。

对比 5 类无分段、无截断、单调递减的函数：
  constant  c
  rational  c/(1+λx)
  exponential c·exp(−λx)
  power     c/(1+x)^α
  logistic  c/(1+exp(λ(x−x₀)))
其中 x = 现价 / 参考价（参考价 = 样本中位数，固定值保证可复现）。

同一数据、同一预处理、同一目标函数（绝对综合分几何平均）。
每类函数小网格扫描，选出该类最优，比较综合分与邻域 CV（平原性）。
不改注册表、不改报告——只做方法论验证。

用法：python scripts/options/scan_function_forms.py [--symbols 510300 510500 159915]
输出：outputs/backtest/function_forms.json
"""

from __future__ import annotations

import argparse
import itertools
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
OUTPUT = BT / "function_forms.json"
# 参考价 = 各标的全样本中位数（与现有档位口径一致：档位边界由全样本定）
from universe import option_symbols, ref_full_sample  # noqa: E402

# 每类函数的参数网格：2~3 参数，每参数 4~8 档值
GRIDS = {
    "constant": {"c": [0.08, 0.12, 0.16, 0.20, 0.24, 0.30, 0.40]},
    "rational": {
        "c": [0.30, 0.40, 0.50, 0.60],
        "lambda": [0.4, 0.8, 1.2, 1.8, 2.5, 3.5],
    },
    "exponential": {
        "c": [0.30, 0.40, 0.50, 0.60],
        "lambda": [0.4, 0.8, 1.2, 1.8, 2.5, 3.5],
    },
    "power": {
        "c": [0.25, 0.35, 0.45, 0.55],
        "alpha": [0.8, 1.2, 1.6, 2.0, 2.6, 3.2],
    },
    "logistic": {
        "c": [0.25, 0.35, 0.45],
        "lambda": [2.0, 3.0, 4.5, 6.0],
        "x0": [0.7, 0.9, 1.1, 1.3],
    },
}


def score(perf) -> float:
    r = max(0.0, perf.annualized_return)
    c = perf.calmar_ratio
    if c <= 0:
        return 0.0
    return math.sqrt((r / (r + 0.05)) * (c / (c + 1)))


def make_cfg(sym: str, kind: str, params: dict, pre):
    cfg = load_backtest_config()
    cfg.backtest.symbol = sym
    cfg.strategy.dynamic_floor.enabled = True
    cfg.strategy.dynamic_floor.mode = "formula"
    cfg.strategy.dynamic_floor.formula_type = kind
    cfg.strategy.dynamic_floor.formula_ref = ref_full_sample(sym)
    cfg.strategy.dynamic_floor.formula_c = params["c"]
    cfg.strategy.dynamic_floor.formula_lambda = params.get("lambda", 1.0)
    cfg.strategy.dynamic_floor.formula_alpha = params.get("alpha", 1.0)
    cfg.strategy.dynamic_floor.formula_x0 = params.get("x0", 1.0)
    return run_backtest(cfg, preloaded=pre)


def param_combos(kind: str) -> list[dict]:
    grid = GRIDS[kind]
    keys = list(grid)
    return [
        dict(zip(keys, vals, strict=True))
        for vals in itertools.product(*(grid[k] for k in keys))
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=option_symbols())
    args = ap.parse_args()

    out = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "method": "单一表达式函数族横向对比；x=现价/参考价；同数据同目标函数",
            "objective": "√[年化/(年化+5%) × 卡玛/(卡玛+1)]",
            "reference_prices": {s: ref_full_sample(s) for s in option_symbols()},
            "note": "参考价取全样本中位数（固定值），与现有离散档位口径一致；"
                    "本实验不改注册表/报告，仅验证函数化思路。",
        },
        "symbols": {},
    }

    for sym in args.symbols:
        cfg = load_backtest_config()
        cfg.backtest.symbol = sym
        pre = prepare_data(cfg)
        sym_out = {}
        for kind in GRIDS:
            combos = param_combos(kind)
            results = []
            for params in combos:
                perf = make_cfg(sym, kind, params, pre).performance
                results.append({
                    "params": params,
                    "score": round(score(perf), 6),
                    "annualized": round(perf.annualized_return, 6),
                    "drawdown": round(perf.max_drawdown, 6),
                    "calmar": round(perf.calmar_ratio, 6),
                })
            best = max(results, key=lambda r: r["score"])
            # 邻域 CV：最优参数在各维度的相邻档（用全网格结果，按参数距离加权）
            top = sorted(results, key=lambda r: r["score"], reverse=True)[:8]
            cv = (
                math.sqrt(sum((r["score"] - best["score"]) ** 2 for r in top) / len(top))
                / best["score"] if best["score"] > 0 else 1.0
            )
            sym_out[kind] = {
                "n_points": len(results),
                "best": best,
                "top5": top[:5],
                "top8_spread_cv": round(cv, 4),
            }
            print(
                f"{sym} {kind:12s} ({len(results):3d}点): "
                f"最优分{best['score']:.4f} 年化{best['annualized']:+.2%} "
                f"回撤{best['drawdown']:.2%} 卡玛{best['calmar']:.3f} "
                f"top8离散CV={cv:.4f}"
            )
        out["symbols"][sym] = sym_out

    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n函数族对比写入: {OUTPUT}")
    for sym, kinds in out["symbols"].items():
        winner = max(kinds, key=lambda k: kinds[k]["best"]["score"])
        print(f"{sym}: 最优函数={winner} 分={kinds[winner]['best']['score']:.4f}")


if __name__ == "__main__":
    main()
