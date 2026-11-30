"""多轮坐标下降联合优化价格档位，找到真正的最优组合。

背景：单次笛卡尔积扫描（scan_integer_bands.py）的网格中心设在旧方案附近，
会漏掉网格外的最优点（实测 510300 档3 真最优 24% 不在旧网格 [26,27,28] 内）。
单轮坐标下降（check_band_boundaries.py）又可能因档间交互陷入局部最优。

本脚本做多轮坐标下降：每轮逐档在 1~60% 全域扫描（受非递减约束），
用上一轮更新后的值继续扫下一档，直到一轮内所有档都不变（收敛）。
这是联合搜索，能处理档间交互，且每档扫全域，不会漏边界外的最优点。

口径与主回测完全一致：同一数据、同一预处理、同一目标函数（绝对综合分几何平均）。

用法：python scripts/options/optimize_bands.py [--symbols 510300 510500 159915] [--max 60]
输出：outputs/backtest/band_optimization.json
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
OUTPUT = BT / "band_optimization.json"


def score(perf) -> float:
    """与 select_primary.py 同一目标函数。"""
    r = max(0.0, perf.annualized_return)
    c = perf.calmar_ratio
    if c <= 0:
        return 0.0
    return math.sqrt((r / (r + 0.05)) * (c / (c + 1)))


def make_cfg(proto: dict, symbol: str, pcts: list[int], bands: list[dict], pre):
    """用给定整数档位构造回测配置并复用 preloaded。"""
    cfg = apply_params(proto)
    cfg.backtest.symbol = symbol
    vals = [*pcts, 0]
    cfg.strategy.dynamic_floor.bands = [
        BandParams(upper=b["upper"], ratio=v / 100)
        for b, v in zip(bands, vals, strict=True)
    ]
    return run_backtest(cfg, preloaded=pre)


def optimize_symbol(sym: str, registry: dict, max_pct: int) -> dict:
    reg = registry["symbols"][sym]
    pk = reg["primary"]
    proto = next(
        v for f in reg["families"] for v in f["variants"] if v["key"] == pk
    )
    bands = proto["params"]["strategy.dynamic_floor.bands"]
    n = len(bands) - 1  # 末档恒 0
    cur = [round(b["ratio"] * 100) for b in bands[:-1]]

    cfg = apply_params(proto)
    cfg.backtest.symbol = sym
    pre = prepare_data(cfg)

    cur_perf = make_cfg(proto, sym, cur, bands, pre)
    cur_score = score(cur_perf.performance)
    trace = [{"round": 0, "pcts": cur.copy(), "score": round(cur_score, 6)}]
    print(f"\n{sym} 起点 {cur} 分{cur_score:.4f}")

    for rd in range(1, 21):  # 最多 20 轮，正常 2-3 轮收敛
        changed = False
        for i in range(n):
            # 价高仓低：比例随价格递增而递减，即 cur[i-1] >= v >= cur[i+1]
            cands = [
                v for v in range(1, max_pct + 1)
                if (i == 0 or v <= cur[i - 1])
                and (i == n - 1 or v >= cur[i + 1])
            ]
            best_v, best_s = cur[i], cur_score
            for v in cands:
                test = cur.copy()
                test[i] = v
                s = score(make_cfg(proto, sym, test, bands, pre).performance)
                if s > best_s + 1e-9:
                    best_v, best_s = v, s
            if best_v != cur[i]:
                cur[i] = best_v
                cur_score = best_s
                changed = True
                print(f"  轮{rd} 档{i + 1}→{best_v}% 分{best_s:.4f}")
        trace.append({"round": rd, "pcts": cur.copy(), "score": round(cur_score, 6)})
        if not changed:
            print(f"  收敛于轮{rd}: {cur} 分{cur_score:.4f}")
            break

    final_perf = make_cfg(proto, sym, cur, bands, pre).performance
    return {
        "primary": pk,
        "bands_upper": [b["upper"] for b in bands],
        "start_pcts": trace[0]["pcts"],
        "start_score": trace[0]["score"],
        "optimal_pcts": cur,
        "optimal_score": round(cur_score, 6),
        "optimal_perf": {
            "annualized_return": round(final_perf.annualized_return, 6),
            "max_drawdown": round(final_perf.max_drawdown, 6),
            "calmar_ratio": round(final_perf.calmar_ratio, 6),
        },
        "improved": cur_score > trace[0]["score"] + 1e-6,
        "converged": len(trace) > 1 and trace[-1]["pcts"] == trace[-2]["pcts"],
        "rounds": len(trace) - 1,
        "trace": trace,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["510300", "510500", "159915"])
    ap.add_argument("--max", type=int, default=60, help="每档扫描上限（整数百分比）")
    args = ap.parse_args()

    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    out = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "method": "多轮坐标下降：每轮逐档在1~max%全域扫描（非递减约束），迭代至收敛",
            "objective": "√[年化/(年化+5%) × 卡玛/(卡玛+1)]（与 select_primary.py 同公式）",
            "caveat": "样本内优化；坐标下降收敛于局部最优，非全局证明。"
                      "改 primary 需走 select_primary 流程。",
        },
        "symbols": {},
    }
    for sym in args.symbols:
        out["symbols"][sym] = optimize_symbol(sym, registry, args.max)

    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n优化结果写入: {OUTPUT}")
    for sym, r in out["symbols"].items():
        flag = "改进" if r["improved"] else "已最优"
        print(
            f"{sym}: {flag} {r['start_pcts']}({r['start_score']:.4f}) → "
            f"{r['optimal_pcts']}({r['optimal_score']:.4f}) "
            f"收敛={r['converged']} 轮数={r['rounds']}"
        )


if __name__ == "__main__":
    main()
