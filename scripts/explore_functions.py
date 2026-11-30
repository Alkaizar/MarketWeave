"""扩大参数范围探索：为函数库补充候选，避免"离散方案删了却没函数可用"。

用途：某标的在默认网格下合格函数太少时（如 159915 只有 1 个），
用更宽的 c/λ/x₀ 范围重搜，看是否存在此前漏掉的可行解。

不改 tune_function.py 的默认网格——探索结果若好，再决定是否纳入正式网格。

用法：python scripts/explore_functions.py --symbol 159915 \
      --kinds logistic,probit,rational,exponential,power
输出：outputs/backtest/function_exploration_{symbol}.json
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import tune_function as tf
from optionlab.backtest import load_backtest_config, prepare_data

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BT = PROJECT_ROOT / "outputs" / "backtest"

# 扩展网格：c 上限 0.8→1.0，λ 0.5~12→0.1~20，x0 0.8~1.2→0.6~1.5
WIDE_RANGES = {
    "constant": {"c": (0.05, 1.00, 0.05)},
    "rational": {"c": (0.10, 1.00, 0.05), "lambda": (0.1, 20.0, 0.5)},
    "exponential": {"c": (0.10, 1.00, 0.05), "lambda": (0.1, 20.0, 0.5)},
    "power": {"c": (0.10, 1.00, 0.05), "alpha": (0.3, 6.0, 0.25)},
    "logistic": {
        "c": (0.10, 1.00, 0.05),
        "lambda": (0.1, 20.0, 0.5),
        "x0": (0.6, 1.5, 0.05),
    },
    "gompertz": {
        "c": (0.10, 1.00, 0.05),
        "b": (0.25, 6.0, 0.25),
        "lambda": (0.1, 20.0, 0.5),
        "x0": (0.6, 1.5, 0.05),
    },
    "probit": {
        "c": (0.10, 1.00, 0.05),
        "lambda": (0.1, 20.0, 0.5),
        "x0": (0.6, 1.5, 0.05),
    },
}
WIDE_STARTS = [
    {"c": 0.20, "lambda": 1.0},
    {"c": 0.40, "lambda": 4.0},
    {"c": 0.60, "lambda": 8.0},
    {"c": 0.85, "lambda": 14.0},
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="159915")
    ap.add_argument("--kinds", default="logistic,probit,rational,exponential,power")
    args = ap.parse_args()

    tf.RANGES = WIDE_RANGES       # 覆盖网格
    tf.STARTS = WIDE_STARTS       # 覆盖起点

    cfg = load_backtest_config()
    cfg.backtest.symbol = args.symbol
    pre = prepare_data(cfg)

    results = {}
    for kind in args.kinds.split(","):
        kind = kind.strip()
        if kind not in WIDE_RANGES:
            continue
        cache: dict = {}
        res = tf.optimize_kind(args.symbol, kind, pre, cache)
        results[kind] = res
        if res["feasible"]:
            print(
                f"{kind:12s} 分{res['score']:.4f} "
                f"年化{res['perf']['annualized_return']:+.2%} "
                f"回撤{res['perf']['max_drawdown']:.2%} "
                f"CV={res['neighbor_cv']:.3f} 平原={'✓' if res['plateau'] else '✗'} "
                f"参数={res['params']}"
            )
        else:
            print(f"{kind:12s} 无可行解")

    out = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "symbol": args.symbol,
            "objective": tf.new_score.__doc__,
            "wide_ranges": WIDE_RANGES,
            "note": "扩展网格探索；与正式 function_tuning_{symbol}.json 分开存放",
        },
        "results": results,
    }
    path = BT / f"function_exploration_{args.symbol}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n证据写入: {path}")


if __name__ == "__main__":
    main()
