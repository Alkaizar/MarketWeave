"""卖宽跨动态比例专项：低位多卖沽、高位接近 1:1。

基于修正后的担保预算口径（腿权重计入担保），对比：
  - 静态比例 1:1 / 2:1 / 3:1
  - 动态比例（按标的价格分档，低位 P 腿权重高、高位接近 1:1）
  - 反向动态（高位 P 腿权重高，作为反证）

三标的、各用自身的卖宽跨最优档位（来自 strangle_scan.json）。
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

from optionlab.backtest.multileg_engine import (  # noqa: E402
    LegSpec,
    MultiLegConfig,
    run_multileg_backtest,
)
from optionlab.config import load_config  # noqa: E402
from optionlab.io.loaders import load_underlying  # noqa: E402

DATA = PROJECT_ROOT / "outputs" / "backtest" / "strangle_scan.json"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "dynamic_ratio.json"
MEDIAN_RATIOS = (0.85, 0.90, 0.95)  # 低价分界 = 中位价 × ratio


def _cfg(symbol: str):
    cfg = apply_params({})
    cfg.backtest.symbol = symbol
    return cfg


def _run(symbol: str, p_mny: str, c_mny: str, p_weight: float,
         c_weight: float, schedule: list | None) -> dict:
    p_leg = LegSpec("P", p_mny, "short", p_weight)
    if schedule:
        p_leg.weight_schedule = schedule
    strat = MultiLegConfig(
        name="dr",
        legs=[p_leg, LegSpec("C", c_mny, "short", c_weight)],
    )
    result = run_multileg_backtest(_cfg(symbol), strat, start="20220919")
    p = result.performance
    return {
        "p_weight": p_weight, "c_weight": c_weight,
        "schedule": schedule,
        "ret": p.total_return, "dd": p.max_drawdown, "calmar": p.calmar_ratio,
    }


def scan_symbol(symbol: str, p_mny: str, c_mny: str, median: float) -> list[dict]:
    out = []
    # 静态比例
    for pw in (1.0, 1.5, 2.0, 3.0):
        out.append({
            "group": "静态", "ratio": f"{pw:g}:1",
            **_run(symbol, p_mny, c_mny, pw, 1.0, None),
        })

    # 动态：低位多卖沽，高位接近 1:1；扫三个低价分界
    for low_ratio in MEDIAN_RATIOS:
        low = median * low_ratio
        high = median * 1.10
        sched = [(low, 3.0), (high, 1.5), (999.0, 1.0)]
        out.append({
            "group": "动态3→1", "ratio": f"low<{low_ratio:.2f}med",
            **_run(symbol, p_mny, c_mny, 1.0, 1.0, sched),
        })

    # 温和动态：低位 2、高位 1.2
    for low_ratio in MEDIAN_RATIOS:
        low = median * low_ratio
        high = median * 1.10
        sched = [(low, 2.0), (high, 1.2), (999.0, 1.0)]
        out.append({
            "group": "动态2→1", "ratio": f"low<{low_ratio:.2f}med",
            **_run(symbol, p_mny, c_mny, 1.0, 1.0, sched),
        })

    # 反证：高位多卖沽
    low = median * 0.90
    high = median * 1.10
    out.append({
        "group": "反向1→3", "ratio": "high>1.10med",
        **_run(symbol, p_mny, c_mny, 1.0, 1.0, [(low, 1.0), (high, 2.0), (999.0, 3.0)]),
    })
    return out


def main() -> int:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    result: dict = {
        "meta": {
            "method": "担保预算已按腿权重修正；动态比例=低位多卖沽/高位接近1:1",
            "note": "原 strangle_scan 的静态比例结果含担保未加权 bug，本文件为修正后结果",
        },
        "symbols": {},
    }
    config = load_config()
    for sym, fams in data["symbols"].items():
        # 取 D 组最优作为基准档位
        best_d = max(
            fams["D_按价格调整"],
            key=lambda r: r["calmar"] if r["calmar"] is not None else -9,
        )
        p_mny = best_d["p_mny"]
        c_mny = best_d["c_mny"]
        # D 组 tight 的 C 腿实际档位被 price_adjust 覆盖，这里用基础档位
        median = float(load_underlying(config, sym)["close"].median())
        print(f"\n=== {sym} 中位价 {median:.3f} 基准 {p_mny}/{c_mny} ===", flush=True)
        result["symbols"][sym] = scan_symbol(sym, p_mny, c_mny, median)
        OUTPUT.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        for row in result["symbols"][sym]:
            print(
                f"  {row['group']:10s} {row['ratio']:16s} "
                f"{row['ret']:+8.2%}/{row['calmar']:.2f}",
                flush=True,
            )
    print(f"\n数据已写入 {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
