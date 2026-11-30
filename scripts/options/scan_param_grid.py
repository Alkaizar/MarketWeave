"""各族连续参数空间的密集网格扫描——判断参数平原 vs 孤峰。

对三个策略族的连续参数做网格化扫描（而非稀疏预设点）：
- dynamic_floor：底档比例 × 衰减率
- count_by_price：底档张数 × 衰减率
- fixed_ratio：固定比例

产出 outputs/backtest/param_grid.json，供 select_primary.py 计算平原宽度与过拟合判据。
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


def _calmar(p) -> float:
    """卡玛为 None（零回撤/异常）时用 -99 标记，便于网格排序。"""
    return p.calmar_ratio if p.calmar_ratio is not None else -99.0
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "param_grid.json"

# 各族参数网格（连续空间的均匀采样）
DYNAMIC_BASES = [0.08, 0.12, 0.16, 0.20, 0.24, 0.28]  # 底档担保比例
COUNT_TOPS = [10, 18, 26, 34, 42, 50, 58]  # 底档张数
DECAYS = [0.30, 0.40, 0.50, 0.60, 0.70]  # 衰减率
FIXED_RATIOS = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50]


def _bounds_for(symbol: str) -> list[float]:
    """按标的价格带生成档位上界（参考价 0.7~1.6 倍五档，参数化不硬编码）。"""
    from universe import ref_full_sample

    ref = ref_full_sample(symbol)
    return [round(ref * m, 2) for m in (0.7, 0.9, 1.1, 1.3, 1.6)]


def scan_symbol(symbol: str, preloaded=None) -> dict:
    """对单标的扫三族参数网格。"""
    bounds = _bounds_for(symbol)
    result: dict = {"dynamic_floor": [], "count_by_price": [], "fixed_ratio": []}

    # 动态保证金率：底档比例 × 衰减率，等比衰减
    for base in DYNAMIC_BASES:
        for decay in DECAYS:
            bands = [
                {"upper": b, "ratio": round(base * (1 - decay) ** i, 5)}
                for i, b in enumerate(bounds)
            ]
            bands.append({"upper": 999.0, "ratio": 0.0})
            cfg = apply_params({
                "params": {
                    "strategy.dynamic_floor.enabled": True,
                    "strategy.dynamic_floor.mode": "band",
                    "strategy.dynamic_floor.bands": bands,
                }
            })
            cfg.backtest.symbol = symbol
            p = run_backtest(cfg, preloaded=preloaded).performance
            result["dynamic_floor"].append({
                "base": base, "decay": decay,
                "ret": p.total_return, "dd": p.max_drawdown, "calmar": _calmar(p),
            })

    # 张数分档：底档张数 × 衰减率
    for top in COUNT_TOPS:
        for decay in DECAYS:
            bands = [
                {"upper": b, "count": max(1, round(top * (1 - decay) ** i))}
                for i, b in enumerate(bounds)
            ]
            bands.append({"upper": 999.0, "count": 0})
            cfg = apply_params({
                "params": {
                    "strategy.count_by_price.enabled": True,
                    "strategy.count_by_price.bands": bands,
                }
            })
            cfg.backtest.symbol = symbol
            p = run_backtest(cfg, preloaded=preloaded).performance
            result["count_by_price"].append({
                "top": top, "decay": decay,
                "ret": p.total_return, "dd": p.max_drawdown, "calmar": _calmar(p),
            })

    # 固定比例
    for ratio in FIXED_RATIOS:
        cfg = apply_params({"params": {"strategy.collateral_ratio": ratio}})
        cfg.backtest.symbol = symbol
        p = run_backtest(cfg, preloaded=preloaded).performance
        result["fixed_ratio"].append({
            "ratio": ratio,
            "ret": p.total_return, "dd": p.max_drawdown, "calmar": _calmar(p),
        })

    return result


def main() -> int:
    import argparse

    from optionlab.backtest.config import load_backtest_config

    parser = argparse.ArgumentParser(description="参数网格扫描")
    parser.add_argument("--symbols", nargs="+", default=None, help="只扫指定标的")
    args = parser.parse_args()

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    symbols = args.symbols or list(data["symbols"])
    # 已有结果先载入，按标的增量更新
    existing = {}
    if OUTPUT.exists():
        existing = json.loads(OUTPUT.read_text(encoding="utf-8"))
    grid: dict[str, dict] = {
        "meta": existing.get("meta", {"generated_by": "scripts/options/scan_param_grid.py"}),
        "symbols": dict(existing.get("symbols", {})),
    }
    for sym in symbols:
        print(f"\n=== 扫描 {sym} 参数网格 ===", flush=True)
        base_cfg = load_backtest_config()
        base_cfg.backtest.symbol = sym
        preloaded = prepare_data(base_cfg)
        grid["symbols"][sym] = scan_symbol(sym, preloaded=preloaded)
        # 每个标的完成后立即保存，避免中途失败丢失全部结果
        OUTPUT.write_text(json.dumps(grid, ensure_ascii=False), encoding="utf-8")
        for fam, pts in grid["symbols"][sym].items():
            best = max(pts, key=lambda p: p["calmar"])
            print(
                f"  {fam:16s} {len(pts):3d}点 最优卡玛{best['calmar']:.2f} "
                f"(收益{best['ret']:+.1%}, 回撤{best['dd']:.1%})",
                flush=True,
            )
    print(f"\n参数网格已写入 {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
