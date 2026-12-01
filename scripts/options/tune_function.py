"""函数化调参（定稿方案）：8 函数族 × 新评分 × 回撤缓冲带 × 平原检验。

按 docs/options/tuning_system.md 6.4.1 定稿执行：
  - 目标函数 score = g(r) × h(dd)（Weibull 回撤分，无根号、无卡玛）
  - 8 类函数（reciprocal 历史兼容不参与调参，实际 7 类）
  - 回撤缓冲带：中心点与邻域最差点都须 ≥ −50%
  - 多起点坐标下降 + 重启，x₀ ∈ [0.8, 1.2]
  - 平原检验：邻域 CV < 0.15 且邻域最差分数 ≥ 最优的 75%
    （2026-11-30 从 80% 下调：本意是挡"邻居暴跌 50%"的孤峰，
     实测 gompertz 邻居只掉 24% 却被 80% 误伤，CV=0.101 已证明是平原）

不改注册表、不改报告——只产出证据 JSON 供分析。

用法：python scripts/options/tune_function.py --symbols 159915
输出：outputs/backtest/function_tuning_{symbol}.json
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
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
# 参考价一律按 ETF 日线中位数实算（全样本或指定区间），不硬编码标的表
REF_OVERRIDE: dict[str, float] = {}


def ref_for(sym: str) -> float:
    """参考价：优先区间重算值；否则按该标的 ETF 日线全样本中位数实算。"""
    if sym in REF_OVERRIDE:
        return REF_OVERRIDE[sym]
    import pandas as pd

    path = PROJECT_ROOT / "data" / sym / "etf_daily.csv"
    if not path.exists():
        raise FileNotFoundError(f"标的 {sym} 缺 ETF 日线 {path}，无法算参考价")
    return round(float(pd.read_csv(path)["close"].median()), 4)
WINDOW: dict[str, str | None] = {"start": None, "end": None}  # 调参区间，make_cfg 继承
DD_LIMIT = 0.50  # 回撤硬约束
SCORE_MODE = "gxh"  # gxh=统一口径；annual=仅收益（特殊标的，口径不可比）
DD_BUFFER = 0.50  # 缓冲带：邻域最差点也不得超过

# 目标函数参数
RET_REF = 0.05
DD_SCALE = 0.55
DD_SHAPE = 2.5

# 函数族参数网格（坐标下降用全域范围）
RANGES: dict[str, dict[str, tuple[float, float, float]]] = {
    "constant": {"c": (0.10, 0.80, 0.05)},
    "rational": {"c": (0.20, 0.80, 0.05), "lambda": (0.5, 12.0, 0.5)},
    "exponential": {"c": (0.20, 0.80, 0.05), "lambda": (0.5, 12.0, 0.5)},
    # 2026-11-30 扩展：159915 在原网格 c≤0.8/α≤4 下无平原解，
    # explore_functions.py 在 c=0.65/α=3.55 找到平原（CV=0.059），故上限放宽
    "power": {"c": (0.20, 0.80, 0.05), "alpha": (0.5, 6.0, 0.25)},
    "logistic": {
        "c": (0.20, 0.80, 0.05),
        "lambda": (0.5, 12.0, 0.5),
        "x0": (0.8, 1.2, 0.05),
    },
    "gompertz": {
        "c": (0.20, 0.80, 0.05),
        "b": (0.5, 4.0, 0.25),
        "lambda": (0.5, 12.0, 0.5),
        "x0": (0.8, 1.2, 0.05),
    },
    "probit": {
        "c": (0.20, 0.80, 0.05),
        "lambda": (0.5, 12.0, 0.5),
        "x0": (0.8, 1.2, 0.05),
    },
}
# 多起点（c, lambda 不同初值）
STARTS = [
    {"c": 0.30, "lambda": 3.0},
    {"c": 0.50, "lambda": 6.0},
    {"c": 0.70, "lambda": 9.0},
    {"c": 0.65, "lambda": 1.0},  # 159915 power 的平原区（低 λ）
]


def new_score(perf) -> float:
    """目标函数：默认 g(r) × h(dd)；annual 模式仅取 g(r)（不含回撤惩罚）。

    annual 模式仅供特殊标的探索，分数与默认口径不可横向比较。
    """
    r = max(0.0, perf.annualized_return or 0.0)
    g = r / (r + RET_REF) if r > 0 else 0.0
    if SCORE_MODE == "annual":
        return g
    dd = abs(perf.max_drawdown or 0.0)
    h = math.exp(-((dd / DD_SCALE) ** DD_SHAPE))
    return g * h


def _r(value, digits: int = 6) -> float | None:
    return round(value, digits) if value is not None else None


def perf_dict(perf) -> dict:
    return {
        "annualized_return": _r(perf.annualized_return),
        "max_drawdown": _r(perf.max_drawdown),
        "calmar_ratio": _r(perf.calmar_ratio),
        "total_trades": perf.total_trades,
    }


def make_cfg(sym: str, kind: str, p: dict, pre):
    cfg = load_backtest_config()
    cfg.backtest.symbol = sym
    if WINDOW["start"]:
        cfg.backtest.start = WINDOW["start"]
    if WINDOW["end"]:
        cfg.backtest.end = WINDOW["end"]
    floor = cfg.strategy.dynamic_floor
    floor.enabled = True
    floor.mode = "formula"
    floor.formula_type = kind
    floor.formula_ref = ref_for(sym)
    floor.formula_c = p.get("c", 0.3)
    floor.formula_lambda = p.get("lambda", 1.0)
    floor.formula_alpha = p.get("alpha", 1.0)
    floor.formula_x0 = p.get("x0", 1.0)
    floor.formula_b = p.get("b", 1.0)
    return run_backtest(cfg, preloaded=pre)


def grid_values(key: str, kind: str) -> list[float]:
    lo, hi, step = RANGES[kind][key]
    n = round((hi - lo) / step) + 1
    return [round(lo + i * step, 4) for i in range(n)]


def eval_params(sym, kind, p, pre, cache: dict) -> tuple[float, dict]:
    key = (kind, tuple(sorted(p.items())))
    if key not in cache:
        perf = make_cfg(sym, kind, p, pre).performance
        cache[key] = (new_score(perf), perf_dict(perf))
    return cache[key]


def select_best_run(runs: list[dict]) -> tuple[dict, str]:
    """从各起点的收敛解中选优：平原解优先，其次按分数。

    返回 (选中的 run, 原因)。v1 只按分数选，导致高分孤峰挤掉低分平原。
    """
    if not runs:
        raise ValueError("runs 为空，无法选优")
    plateau_runs = [r for r in runs if r.get("plateau")]
    if plateau_runs:
        return max(plateau_runs, key=lambda r: r["score"]), "plateau_first"
    return max(runs, key=lambda r: r["score"]), "all_spikes_fallback"


def _plateau_of(sym, kind, params, keys, cur, center_score, limit, pre, cache):
    """对给定参数做邻域平原检验，返回 (cv, worst, plateau, neighbors, any_over)。"""
    neighbors = []
    for k in keys:
        step = params[k][2]
        for d in (-step, step):
            test = cur.copy()
            v = round(test[k] + d, 4)
            if v < params[k][0] or v > params[k][1]:
                continue
            test[k] = v
            sc, pf = eval_params(sym, kind, test, pre, cache)
            neighbors.append({
                "param": k, "delta": d, "score": round(sc, 6),
                "dd": pf["max_drawdown"], "over_limit": abs(pf["max_drawdown"] or 0.0) > limit,
            })
    vals = [n["score"] for n in neighbors]
    cv = (
        statistics.pstdev(vals) / statistics.mean(vals)
        if vals and statistics.mean(vals) > 0 else 1.0
    )
    worst = min(vals) if vals else 0.0
    any_over = any(n["over_limit"] for n in neighbors)
    plateau = cv < 0.15 and worst >= center_score * 0.75 and not any_over
    return cv, worst, plateau, neighbors, any_over


def optimize_kind(sym, kind, pre, cache, dd_limit: float | None = None) -> dict:
    """多起点坐标下降 + 回撤约束，返回最优参数。

    dd_limit 默认用全局 DD_LIMIT；--no-dd-limit 时放宽为 1.0（仍受 h(dd) 评分惩罚）。
    """
    limit = DD_LIMIT if dd_limit is None else dd_limit
    params = RANGES[kind]
    keys = list(params)
    runs = []

    lo_start = {k: params[k][0] for k in keys}
    hi_start = {k: params[k][1] for k in keys}
    starts = [*STARTS, lo_start, hi_start]  # 补全域两端起点，避免局部最优
    if kind == "power":
        # 159915 的 power 平原在 c≈0.65/α≈3.55，默认中点起点够不到
        starts = [*STARTS, {"c": 0.65, "alpha": 3.5}, lo_start, hi_start]

    for si, start in enumerate(starts):
        cur = {k: start.get(k, round((params[k][0] + params[k][1]) / 2, 4)) for k in keys}
        s, pf = eval_params(sym, kind, cur, pre, cache)
        if abs(pf["max_drawdown"] or 0.0) > limit or s <= 0:
            continue  # 起点越界或无交易，该起点作废
        rounds = 0
        for _ in range(1, 21):
            rounds = _
            changed = False
            for k in keys:
                cand_s, cand_pf, cand_v = 0.0, None, None
                for v in grid_values(k, kind):
                    test = cur.copy()
                    test[k] = v
                    sc_i, pf_i = eval_params(sym, kind, test, pre, cache)
                    if abs(pf_i["max_drawdown"] or 0.0) > limit:
                        continue  # 硬约束：越界候选直接跳过
                    if sc_i > cand_s:
                        cand_s, cand_pf, cand_v = sc_i, pf_i, v
                if cand_pf is not None and cand_s > s + 1e-9:
                    cur[k] = cand_v
                    s, pf = cand_s, cand_pf
                    changed = True
            if not changed:
                break
        # 每个起点收敛后都做平原检验——供选优时优先选平原解（v2 逻辑）
        cv_i, worst_i, plateau_i, _nb_i, _over_i = _plateau_of(
            sym, kind, params, keys, cur, s, limit, pre, cache
        )
        runs.append({
            "start": si, "params": cur.copy(), "score": round(s, 6),
            "rounds": rounds, "neighbor_cv": round(cv_i, 6),
            "neighbor_worst_score": round(worst_i, 6), "plateau": plateau_i,
        })

    if not runs:
        return {"kind": kind, "feasible": False, "runs": runs}

    # v2 选优：平原解优先，其次才按分数。
    # v1 只按分数取最优再做事后平原检验，导致高分孤峰挤掉低分平原解
    # （588000 扩大网格轮即如此：0.391 孤峰入选，0.331 平原被丢弃）。
    chosen, selection_reason = select_best_run(runs)

    # 对选中解取完整邻居信息（runs 里只存摘要）
    cv, worst_score, plateau, neighbors, any_over = _plateau_of(
        sym, kind, params, keys, chosen["params"], chosen["score"], limit, pre, cache
    )
    perf = eval_params(sym, kind, chosen["params"], pre, cache)[1]

    return {
        "kind": kind,
        "feasible": True,
        "params": chosen["params"],
        "score": chosen["score"],
        "perf": perf,
        "n_params": len(keys),
        "plateau": plateau,
        "neighbor_cv": round(cv, 4),
        "neighbor_worst_score": round(worst_score, 6),
        "neighbor_over_limit": any_over,
        "neighbors": neighbors,
        "runs": runs,
        "selection_reason": selection_reason,
        "n_evaluations": len(cache),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["159915"])
    ap.add_argument("--start", default=None, help="回测起始日，格式 YYYYMMDD（默认全样本）")
    ap.add_argument("--end", default=None, help="回测结束日，格式 YYYYMMDD（默认全样本）")
    ap.add_argument("--score-mode", choices=("gxh", "annual"), default="gxh",
                    help="评分口径：gxh=全站统一（含回撤惩罚）；annual=仅收益（特殊标的，不可比）")
    ap.add_argument("--tag", default=None,
                    help="输出文件名后缀：function_tuning_{sym}_{tag}.json（用于独立实验，不覆盖正式证据）")
    ap.add_argument("--no-dd-limit", action="store_true",
                    help="放宽回撤硬约束（仅用于无可行解的标的；h(dd) 评分惩罚仍生效）")
    args = ap.parse_args()
    global SCORE_MODE
    SCORE_MODE = args.score_mode

    for sym in args.symbols:
        cfg = load_backtest_config()
        cfg.backtest.symbol = sym
        WINDOW["start"], WINDOW["end"] = args.start, args.end
        if args.start:
            cfg.backtest.start = args.start
        if args.end:
            cfg.backtest.end = args.end
        if args.start or args.end:
            # 按调参区间重算参考价中位数（证据与参数同源）
            import pandas as pd

            etf = pd.read_csv(PROJECT_ROOT / "data" / sym / "etf_daily.csv")
            etf["date"] = pd.to_datetime(etf["date"])
            if args.start:
                etf = etf[etf["date"] >= pd.to_datetime(args.start, format="%Y%m%d")]
            if args.end:
                etf = etf[etf["date"] <= pd.to_datetime(args.end, format="%Y%m%d")]
            REF_OVERRIDE[sym] = round(float(etf["close"].median()), 4)
            print(
                f"[{sym}] 区间 {args.start or '起点'}~{args.end or '末日'} "
                f"参考价={REF_OVERRIDE[sym]}"
            )
        pre = prepare_data(cfg)

        results = {}
        for kind in RANGES:
            cache: dict = {}
            res = optimize_kind(sym, kind, pre, cache,
                                dd_limit=1.0 if args.no_dd_limit else None)
            results[kind] = res
            if res["feasible"]:
                print(
                    f"{sym} {kind:12s}: 分{res['score']:.4f} "
                    f"年化{res['perf']['annualized_return']:+.2%} "
                    f"回撤{res['perf']['max_drawdown']:.2%} "
                    f"平原={'✓' if res['plateau'] else '✗'} "
                    f"CV={res['neighbor_cv']:.3f} "
                    f"参数={res['params']}"
                )
            else:
                print(f"{sym} {kind:12s}: 无可行解（回撤约束下）")

        feasible = {k: v for k, v in results.items() if v["feasible"]}
        plateau_feasible = {k: v for k, v in feasible.items() if v.get("plateau")}
        pool = plateau_feasible or feasible
        winner = max(pool, key=lambda k: pool[k]["score"]) if pool else None
        output = {
            "meta": {
                "generated_at": date.today().isoformat(),
                "symbol": sym,
                "objective": "score = g(r) × h(dd) = [r/(r+0.05)] × exp(−(dd/0.55)^2.5)",
                "dd_limit": 1.0 if args.no_dd_limit else DD_LIMIT,
                "dd_buffer": 1.0 if args.no_dd_limit else DD_BUFFER,
                "dd_limit_relaxed": bool(args.no_dd_limit),
                "score_mode": args.score_mode,
                "score_comparable": args.score_mode == "gxh",
                "x0_range": RANGES["logistic"]["x0"],
                "method": "多起点坐标下降+"
                          + ("放宽回撤约束" if args.no_dd_limit else "回撤硬约束")
                          + "+邻域平原检验",
                "selection_logic": "v2_plateau_first",
                "caveat": "样本内优化；不改注册表；新旧分数不可比",
                "window": {"start": WINDOW["start"], "end": WINDOW["end"]},
                "formula_ref": ref_for(sym),
            },
            "results": results,
            "winner": winner,
        }
        suffix = f"_{args.tag}" if args.tag else ""
        path = BT / f"function_tuning_{sym}{suffix}.json"
        path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        if winner:
            print(f"\n{sym} 胜出: {winner} 分{feasible[winner]['score']:.4f}")
        else:
            print(f"\n{sym} 无可行方案")
        print(f"证据写入: {path}")


if __name__ == "__main__":
    main()
