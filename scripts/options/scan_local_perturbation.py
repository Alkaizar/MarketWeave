"""局部扰动网格：以每个预设方案为原型，扰动其自身参数。

与 scan_param_grid.py 的区别：后者另起参数化（等比衰减），与预设方案不同质，
结论无效。本脚本保持预设方案的档位结构不变，只扰动：
- 底档比例/张数的缩放乘数
- 后续档位的衰减率偏移

这才能回答"预设方案是否落在参数高原上"。

产出 outputs/backtest/local_perturbation.json，增量保存。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
from build_report_data import apply_params  # noqa: E402

from optionlab.backtest import prepare_data, run_backtest  # noqa: E402

DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "local_perturbation.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"

SCALES = [0.70, 0.85, 1.00, 1.15, 1.30]
DECAY_OFFSETS = [-0.10, -0.05, 0.00, 0.05, 0.10]


def _calmar(p) -> float:
    return p.calmar_ratio if p.calmar_ratio is not None else -99.0


def perturb(bands: list[dict], value_key: str, scale: float, decay_offset: float) -> list[dict]:
    """对档位做局部扰动，保持原方案形态。

    - scale：底档值整体缩放
    - decay_offset：对"非平顶段"的相邻比值做微调（而非重生成等比序列）

    这样扰动中心（scale=1, offset=0）能精确复现原方案——参数化同质的前提。
    """
    real = [b for b in bands if b.get("upper", 999) < 999]
    sentinel = [b for b in bands if b.get("upper", 999) >= 999]
    if not real:
        return bands
    base = real[0][value_key]
    new_real = []
    for i, b in enumerate(real):
        val = b[value_key] * scale
        if i > 0 and base > 0:
            # 原相邻比值（平顶段=1.0），按 offset 微调，保持形态
            ratio = b[value_key] / real[i - 1][value_key] if real[i - 1][value_key] > 0 else 1.0
            ratio = max(0.05, min(1.0, ratio + decay_offset))
            val = new_real[i - 1][value_key] * ratio
        val = max(1, round(val)) if value_key == "count" else round(val, 5)
        new_real.append({**b, value_key: val})
    return new_real + sentinel


def scan_variant(symbol: str, variant: dict, family: str, preloaded=None) -> list[dict]:
    """对单个预设方案做 5×5 局部扰动。"""
    params = variant.get("params", {})
    if family == "dynamic_floor":
        bands_key = "strategy.dynamic_floor.bands"
        value_key = "ratio"
    elif family == "count_by_price":
        bands_key = "strategy.count_by_price.bands"
        value_key = "count"
    else:
        return []
    bands = params.get(bands_key)
    if not bands:
        return []

    points = []
    for scale in SCALES:
        for offset in DECAY_OFFSETS:
            new_bands = perturb(bands, value_key, scale, offset)
            cfg = apply_params({
                "params": {
                    **params,
                    bands_key: new_bands,
                }
            })
            cfg.backtest.symbol = symbol
            p = run_backtest(cfg, preloaded=preloaded).performance
            points.append({
                "scale": scale,
                "decay_offset": offset,
                "ret": p.total_return,
                "dd": p.max_drawdown,
                "calmar": _calmar(p),
            })
    return points


def main() -> int:
    import argparse

    import yaml

    from optionlab.backtest.config import load_backtest_config

    parser = argparse.ArgumentParser(description="预设方案参数局部扰动扫描")
    parser.add_argument("--symbols", nargs="+", default=None, help="只扫指定标的")
    args = parser.parse_args()

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    registry = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8")) or {}
    # 已有结果先载入，支持按标的增量更新（只扫部分标的时不丢其他标的）
    existing = {}
    if OUTPUT.exists():
        existing = json.loads(OUTPUT.read_text(encoding="utf-8"))
    grid: dict = {
        "meta": existing.get("meta", {
            "method": "以预设方案原型做局部扰动（scale × decay_offset）",
            "scales": SCALES, "decay_offsets": DECAY_OFFSETS,
        }),
        "symbols": dict(existing.get("symbols", {})),
    }

    symbols = args.symbols or list(data["symbols"])
    for sym in symbols:
        print(f"\n=== {sym} 局部扰动 ===", flush=True)
        # 该标的数据只加载一次，所有参数点复用
        base_cfg = load_backtest_config()
        base_cfg.backtest.symbol = sym
        preloaded = prepare_data(base_cfg)
        grid["symbols"][sym] = {}
        for fam in registry["symbols"][sym]["families"]:
            fkey = fam["key"]
            if fkey not in ("dynamic_floor", "count_by_price"):
                continue  # fixed_ratio 单方案且已证劣，跳过
            # 取该族中报告的主方案作为原型
            primary_key = data["symbols"][sym]["primary"]
            proto = next(
                (v for v in fam["variants"] if v["key"] == primary_key),
                fam["variants"][0],
            )
            pts = scan_variant(sym, proto, fkey, preloaded=preloaded)
            grid["symbols"][sym][fkey] = {"prototype": proto["key"], "points": pts}
            # 每族完成立即保存
            OUTPUT.write_text(json.dumps(grid, ensure_ascii=False), encoding="utf-8")
            center = next((p for p in pts if p["scale"] == 1.0 and p["decay_offset"] == 0.0), None)
            best = max(pts, key=lambda p: p["calmar"])
            print(
                f"  {fkey:16s} 原型{proto['key']:20s} {len(pts)}点 "
                f"中心卡玛{center['calmar']:.3f} 最优卡玛{best['calmar']:.3f}",
                flush=True,
            )
    print(f"\n局部扰动数据已写入 {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
