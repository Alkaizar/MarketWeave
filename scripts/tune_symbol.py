"""单标的精细调参：加密局部扰动 + 综合分 + 平原法判定。

已有 scan_local_perturbation.py 的 5×5 网格太粗，本脚本在其基础上加密：
- 以注册表 primary 为原型（不是固定 20_04）
- scale / offset 网格可配置（默认更密）
- 用与 select_primary.py 完全相同的综合分公式做目标
- 平原法：算每点十字邻域综合分 CV，过滤孤峰（CV 过大或邻域有崩点）
- 输出推荐点与当前中心点对比，不自动写注册表

用法：
    python scripts/tune_symbol.py --symbol 159915
    python scripts/tune_symbol.py --symbol 159915 --scales 0.85 0.9 ... --offsets -0.05 ...
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import yaml  # noqa: E402

from build_report_data import apply_params  # noqa: E402
from optionlab.backtest import prepare_data, run_backtest  # noqa: E402
from optionlab.backtest.config import load_backtest_config  # noqa: E402
from scan_local_perturbation import perturb  # noqa: E402

REGISTRY_PATH = PROJECT_ROOT / "config" / "strategy_registry.yaml"
OUTPUT_DIR = PROJECT_ROOT / "outputs" / "backtest"
OUTPUT = OUTPUT_DIR / "tuning.json"  # 兼容：最近一次扫描


def output_for(symbol: str) -> Path:
    """按标的存调参证据，避免多次扫描互相覆盖。"""
    return OUTPUT_DIR / f"tuning_{symbol}.json"

RET_REFERENCE = 0.05  # 与 select_primary.py 一致


def score(annualized: float, calmar: float) -> float:
    """与 select_primary.py 相同的绝对综合分：几何平均 √[g(r)×f(c)]。

    短板自动获更高权重——卡玛低时偏向卡玛，卡玛>1 后偏向收益。
    """
    g = max(0.0, annualized) / (max(0.0, annualized) + RET_REFERENCE)
    f = max(0.0, calmar) / (max(0.0, calmar) + 1.0)
    return math.sqrt(g * f) if g > 0 and f > 0 else 0.0


def tune(
    symbol: str, scales: list[float], offsets: list[float], family: str = "dynamic_floor",
    prototype: str | None = None,
) -> dict:
    registry = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8"))
    sym_cfg = registry["symbols"][symbol]
    fam = next(f for f in sym_cfg["families"] if f["key"] == family)
    if prototype is not None:
        if not any(v["key"] == prototype for v in fam["variants"]):
            raise ValueError(f"{prototype} 不在 {symbol} 的 {family} 族中")
        proto_key = prototype
    else:
        primary = sym_cfg["primary"]
        proto_key = (
            primary if any(v["key"] == primary for v in fam["variants"])
            else fam["variants"][0]["key"]
        )
    proto = next(v for v in fam["variants"] if v["key"] == proto_key)

    params = proto.get("params", {})
    if family == "dynamic_floor":
        bands_key, value_key = "strategy.dynamic_floor.bands", "ratio"
    else:
        bands_key, value_key = "strategy.count_by_price.bands", "count"
    bands = params.get(bands_key)
    if not bands:
        raise ValueError(f"{proto_key} 无 {bands_key} 参数")

    base_cfg = load_backtest_config()
    base_cfg.backtest.symbol = symbol
    preloaded = prepare_data(base_cfg)

    points = []
    for scale in scales:
        for offset in offsets:
            new_bands = perturb(bands, value_key, scale, offset)
            cfg = apply_params({"params": {**params, bands_key: new_bands}})
            cfg.backtest.symbol = symbol
            p = run_backtest(cfg, preloaded=preloaded).performance
            ann = p.annualized_return
            calmar = p.calmar_ratio if p.calmar_ratio is not None else -99.0
            points.append({
                "scale": round(scale, 4), "offset": round(offset, 4),
                "annualized": round(ann, 6), "drawdown": round(p.max_drawdown, 6),
                "calmar": round(calmar, 6), "score": round(score(ann, calmar), 6),
            })

    # 平原法：十字邻域(上下左右)综合分 CV，崩点(score=0)视为极不稳
    grid = {(p["scale"], p["offset"]): p for p in points}
    si = {s: i for i, s in enumerate(scales)}
    oi = {o: i for i, o in enumerate(offsets)}
    for p in points:
        i, j = si[p["scale"]], oi[p["offset"]]
        neighbors = [
            grid[(scales[a], offsets[b])]
            for a, b in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1))
            if 0 <= a < len(scales) and 0 <= b < len(offsets)
        ]
        vals = [n["score"] for n in neighbors]
        mean = statistics.mean(vals) if vals else 0.0
        p["neighbor_cv"] = round(
            statistics.pstdev(vals) / abs(mean) if mean > 0 else 9.0, 4
        )
        p["neighbor_min"] = round(min(vals) if vals else 0.0, 6)

    center = next((p for p in points if p["scale"] == 1.0 and p["offset"] == 0.0), None)
    # 推荐：邻域稳定(CV<0.15 且无崩点)中分数最高
    stable = [
        p for p in points
        if p["neighbor_cv"] < 0.15 and p["neighbor_min"] > 0 and p["score"] > 0
    ]
    best = max(stable, key=lambda p: p["score"]) if stable else None
    raw_best = max(points, key=lambda p: p["score"])

    return {
        "meta": {
            "symbol": symbol, "family": family, "prototype": proto_key,
            "scales": scales, "offsets": offsets,
            "objective": "√[年化/(年化+5%) × 卡玛/(卡玛+1)]（几何平均）",
            "stable_rule": "十字邻域CV<0.15 且邻域无崩点",
        },
        "points": points,
        "center": center,
        "raw_best": raw_best,
        "recommended": best,
        "recommended_bands": (
            perturb(bands, value_key, best["scale"], best["offset"]) if best else None
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="单标的精细调参")
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--family", default="dynamic_floor")
    parser.add_argument("--prototype", default=None, help="原型方案key；默认用当前primary")
    parser.add_argument("--scales", nargs="+", type=float,
                        default=[0.80, 0.85, 0.90, 0.95, 1.00, 1.05, 1.10])
    parser.add_argument("--offsets", nargs="+", type=float,
                        default=[-0.05, -0.025, 0.0, 0.025, 0.05])
    args = parser.parse_args()

    result = tune(args.symbol, args.scales, args.offsets, args.family, args.prototype)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    output_for(args.symbol).write_text(payload, encoding="utf-8")
    OUTPUT.write_text(payload, encoding="utf-8")

    c, b, r = result["center"], result["raw_best"], result["recommended"]
    print(f"\n=== {args.symbol} 精细调参 ({result['meta']['prototype']} 原型) ===")
    if c:
        print(f"  中心点:    分{c['score']:.4f} 年化{c['annualized']:+.2%} "
              f"回撤{c['drawdown']:+.2%} 卡玛{c['calmar']:.3f}")
    else:
        print("  无中心点")
    print(f"  原始最优:  分{r['score']:.4f} scale={r['scale']} "
          f"offset={r['offset']} CV={r['neighbor_cv']}")
    if b:
        print(f"  平原推荐:  分{b['score']:.4f} scale={b['scale']} "
              f"offset={b['offset']} CV={b['neighbor_cv']} "
              f"邻域最低{b['neighbor_min']:.3f}")
        print(f"            年化{b['annualized']:+.2%} 回撤{b['drawdown']:+.2%} "
              f"卡玛{b['calmar']:.3f}")
    print(f"\n结果写入 {OUTPUT}")
    print("注：本脚本不写注册表；确认后用 select_primary.py --apply 或手工更新")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
