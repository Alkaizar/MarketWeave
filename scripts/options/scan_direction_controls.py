"""方向性对照实验：检验「价高仓低」是否只是未经检验的先验假设。

现有三族（动态比例/按价格定张数/固定比例）都隐含价格越高仓位越低。
本实验保持价格分档边界与主方案一致，只改变 ratio 随价格变化的方向：

  pyramid  : 价高→仓低（现主方案方向，基准）
  procycle : 价高→仓高（反向假设）
  constant : 全价位同一比例（价格信息无价值）
  u_shape  : 两端高、中间低（非线性结构）

口径与主回测完全一致：同一份数据、同一目标函数（绝对综合分几何平均）、
同一 preloaded 预处理。结果写入 outputs/backtest/direction_controls.json，
不改注册表（是否采纳由 select_primary.py 与用户决定）。

用法：python scripts/options/scan_direction_controls.py
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import yaml

from optionlab.backtest import load_backtest_config, run_backtest
from optionlab.backtest.config import BacktestConfig, BandParams
from optionlab.backtest.engine import prepare_data
from optionlab.backtest.strategies.short_put import ShortPutStrategy  # noqa: F401 - 注册策略

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
REGISTRY = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "direction_controls.json"
SYMBOLS = ("510300", "510500", "159915")


def absolute_score(perf: dict) -> float:
    """与 select_primary.py 同一公式（复制而非 import，避免循环依赖）。"""
    r = max(0.0, perf.get("annualized_return") or 0.0)
    c = perf.get("calmar_ratio") or 0.0
    if c <= 0:
        return 0.0
    return ((r / (r + 0.05)) * (c / (c + 1))) ** 0.5


def build_shapes(bands: list[dict]) -> dict[str, list[dict]]:
    """按主方案的价格边界构造四种方向形态。"""
    uppers = [b["upper"] for b in bands]
    ratios = [b["ratio"] for b in bands[:-1]]  # 末档恒为 0
    n = len(ratios)
    max_r = max(ratios) if ratios else 0.1

    shapes: dict[str, list[dict]] = {
        "pyramid": bands,  # 原样
        # 反向：从低档的 1/n 递增到高档的 max_r
        "procycle": [
            {"upper": u, "ratio": round(max_r * (i + 1) / n, 4)}
            for i, u in enumerate(uppers[:-1])
        ] + [{"upper": uppers[-1], "ratio": 0.0}],
        # 常数：各低档统一取主方案的均值
        "constant": [
            {"upper": u, "ratio": round(sum(ratios) / n, 4)}
            for u in uppers[:-1]
        ] + [{"upper": uppers[-1], "ratio": 0.0}],
    }
    # U 型：首尾高、中间低
    u_ratios = []
    for i in range(n):
        dist = min(i, n - 1 - i) / max(n - 1, 1)
        u_ratios.append(round(max_r * (1 - dist), 4))
    shapes["u_shape"] = [
        {"upper": u, "ratio": r} for u, r in zip(uppers[:-1], u_ratios, strict=True)
    ] + [{"upper": uppers[-1], "ratio": 0.0}]
    return shapes


def main() -> None:
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}
    out: dict = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "method": "保持主方案价格分档边界，仅改变仓位比例随价格的方向；"
                      "同一数据/目标函数/预处理，口径与主回测一致",
            "objective": "√[年化/(年化+5%) × 卡玛/(卡玛+1)]（与 select_primary.py 同公式）",
            "shapes": {
                "pyramid": "价高仓低（现主方案方向，基准）",
                "procycle": "价高仓高（反向假设）",
                "constant": "全价位同一比例（价格信息无价值）",
                "u_shape": "两端高、中间低（非线性结构）",
            },
            "caveat": "本实验不改变注册表与主方案；仅作方向性假设检验。",
        },
        "symbols": {},
    }

    for sym in SYMBOLS:
        reg = registry["symbols"][sym]
        primary_key = reg["primary"]
        primary_variant = next(
            v for f in reg["families"] for v in f["variants"] if v["key"] == primary_key
        )
        bands = primary_variant["params"]["strategy.dynamic_floor.bands"]
        shapes = build_shapes(bands)

        pre_cfg = load_backtest_config()
        pre_cfg.backtest.symbol = sym
        preloaded = prepare_data(pre_cfg)

        sym_out = {"primary": primary_key, "results": {}}
        for name, shape_bands in shapes.items():
            cfg: BacktestConfig = load_backtest_config()
            cfg.backtest.symbol = sym
            cfg.strategy.dynamic_floor.enabled = True
            cfg.strategy.dynamic_floor.mode = "band"
            cfg.strategy.dynamic_floor.bands = [
                BandParams(upper=b["upper"], ratio=b["ratio"]) for b in shape_bands
            ]
            result = run_backtest(cfg, preloaded=preloaded)
            perf = result.performance
            sym_out["results"][name] = {
                "bands": shape_bands,
                "perf": {
                    "annualized_return": round(perf.annualized_return, 6),
                    "total_return": round(perf.total_return, 6),
                    "max_drawdown": round(perf.max_drawdown, 6),
                    "calmar_ratio": round(perf.calmar_ratio, 6),
                    "total_trades": perf.total_trades,
                },
                "score": round(absolute_score(perf.__dict__), 6),
            }
            print(
                f"{sym} {name:9s}: 年化{perf.annualized_return:+7.2%} "
                f"回撤{perf.max_drawdown:7.2%} 卡玛{perf.calmar_ratio:.3f} "
                f"综合分{absolute_score(perf.__dict__):.4f}"
            )

        best = max(sym_out["results"], key=lambda k: sym_out["results"][k]["score"])
        sym_out["best_shape"] = best
        sym_out["pyramid_is_best"] = best == "pyramid"
        out["symbols"][sym] = sym_out

    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n方向性对照证据写入: {OUTPUT}")
    print("方向胜出情况:", {s: v["best_shape"] for s, v in out["symbols"].items()})


if __name__ == "__main__":
    main()
