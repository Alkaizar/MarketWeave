"""扩大参数范围探索：为函数库补充候选，避免"离散方案删了却没函数可用"。

用途：某标的在默认网格下合格函数太少时（如 159915 只有 1 个），
用更宽的 c/λ/x₀ 范围重搜，看是否存在此前漏掉的可行解。

不改 tune_function.py 的默认网格——探索结果若好，再决定是否纳入正式网格。

用法：python scripts/options/explore_functions.py --symbol 159915 \
      --kinds logistic,probit,rational,exponential,power
输出：outputs/backtest/function_exploration_{symbol}.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import tune_function as tf

from optionlab.backtest import load_backtest_config, prepare_data

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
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

# 陡峭 S 型：λ 8~30、x₀ 锁在中位数附近，让"高位仓位极低、低位才加仓"
STEEP_RANGES = {
    "logistic": {
        "c": (0.10, 1.00, 0.05), "lambda": (8.0, 30.0, 2.0), "x0": (0.90, 1.10, 0.025),
    },
    "gompertz": {
        "c": (0.10, 1.00, 0.05), "b": (0.25, 4.0, 0.25),
        "lambda": (8.0, 30.0, 2.0), "x0": (0.90, 1.10, 0.025),
    },
    "probit": {
        "c": (0.10, 1.00, 0.05), "lambda": (8.0, 30.0, 2.0), "x0": (0.90, 1.10, 0.025),
    },
    "exponential": {"c": (0.10, 1.00, 0.05), "lambda": (6.0, 30.0, 1.0)},
}
# 下界验证：只放宽 c 下界 0.2→0.1、b 下界 0.5→0.1，其余参数保持标准网格。
# 用于检验贴边最优（如 510050 gompertz λ=0.5/b=0.5）是否为边界截断的假最优。
LOWER_RANGES = {
    "constant": {"c": (0.10, 0.80, 0.05)},
    "rational": {"c": (0.10, 0.80, 0.05), "lambda": (0.5, 12.0, 0.5)},
    "exponential": {"c": (0.10, 0.80, 0.05), "lambda": (0.5, 12.0, 0.5)},
    "power": {"c": (0.10, 0.80, 0.05), "alpha": (0.5, 6.0, 0.25)},
    "logistic": {"c": (0.10, 0.80, 0.05), "lambda": (0.5, 12.0, 0.5), "x0": (0.8, 1.2, 0.05)},
    "gompertz": {"c": (0.10, 0.80, 0.05), "b": (0.10, 4.0, 0.25),
                 "lambda": (0.5, 12.0, 0.5), "x0": (0.8, 1.2, 0.05)},
    "probit": {"c": (0.10, 0.80, 0.05), "lambda": (0.5, 12.0, 0.5), "x0": (0.8, 1.2, 0.05)},
}
# 起点与标准网格完全一致，确保对比只反映"边界放宽"这一个变量
LOWER_STARTS = [
    {"c": 0.30, "lambda": 3.0},
    {"c": 0.50, "lambda": 6.0},
    {"c": 0.70, "lambda": 9.0},
    {"c": 0.65, "lambda": 1.0},
]

STEEP_STARTS = [
    {"c": 0.30, "lambda": 12.0, "x0": 1.0},
    {"c": 0.50, "lambda": 18.0, "x0": 1.0},
    {"c": 0.70, "lambda": 24.0, "x0": 0.95},
    {"c": 0.90, "lambda": 30.0, "x0": 1.05},
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="159915")
    ap.add_argument("--kinds", default="logistic,probit,rational,exponential,power")
    ap.add_argument("--start", default=None, help="起始日 YYYYMMDD（默认全样本）")
    ap.add_argument("--end", default=None, help="结束日 YYYYMMDD（默认全样本）")
    ap.add_argument("--lower", action="store_true",
                    help="下界验证网格：c 0.1起、b 0.1起，其余保持标准范围")
    ap.add_argument("--steep", action="store_true",
                    help="陡峭S型网格：λ 8~30、x₀ 锁中位数附近（高位仓位极低）")
    args = ap.parse_args()

    tf.RANGES = STEEP_RANGES if args.steep else (LOWER_RANGES if args.lower else WIDE_RANGES)
    tf.STARTS = STEEP_STARTS if args.steep else (LOWER_STARTS if args.lower else WIDE_STARTS)

    tf.WINDOW["start"], tf.WINDOW["end"] = args.start, args.end
    cfg = load_backtest_config()
    cfg.backtest.symbol = args.symbol
    if args.start:
        cfg.backtest.start = args.start
    if args.end:
        cfg.backtest.end = args.end
    if args.start or args.end:
        import pandas as pd

        etf = pd.read_csv(PROJECT_ROOT / "data" / args.symbol / "etf_daily.csv")
        etf["date"] = pd.to_datetime(etf["date"])
        if args.start:
            etf = etf[etf["date"] >= pd.to_datetime(args.start, format="%Y%m%d")]
        if args.end:
            etf = etf[etf["date"] <= pd.to_datetime(args.end, format="%Y%m%d")]
        tf.REF_OVERRIDE[args.symbol] = round(float(etf["close"].median()), 4)
        print(f"区间 {args.start}~{args.end} 参考价={tf.REF_OVERRIDE[args.symbol]}")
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
            "wide_ranges": tf.RANGES,
            "grid": "steep" if args.steep else ("lower" if args.lower else "wide"),
            "note": "扩展网格探索；与正式 function_tuning_{symbol}.json 分开存放",
            "window": {"start": args.start, "end": args.end},
            "formula_ref": tf.ref_for(args.symbol),
        },
        "results": results,
    }
    grid_suffix = "_steep" if args.steep else ("_lower" if args.lower else "")
    suffix = grid_suffix + (f"_{args.start}" if args.start else "")
    path = BT / f"function_exploration_{args.symbol}{suffix}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n证据写入: {path}")


if __name__ == "__main__":
    main()
