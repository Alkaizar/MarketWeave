"""卖宽跨专项参数扫描：P/C 比例 × 跨度 × 按价格动态调整。

按正交设计分三组（避免全笛卡尔积爆炸）：
  A. 卖购跨度（P 腿固定 OTM1，C 腿扫 OTMPCT 3/5/8/12%）
  B. 卖沽跨度（C 腿固定 A 组最优，P 腿扫 OTMPCT 3/5/8/12%）
  C. P:C 比例（用 A+B 最优档位，扫权重比 1:2~3:1）
  D. 按价格动态调整（C 腿在标的高于中位价时切到更虚/更实档）

产出 outputs/backtest/strangle_scan.json，增量保存。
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

from optionlab.backtest.config import BacktestConfig  # noqa: E402
from optionlab.backtest.multileg_engine import (  # noqa: E402
    LegSpec,
    MultiLegConfig,
    run_multileg_backtest,
)

DATA = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "strangle_scan.json"

P_SPREADS = ["OTM1", "OTMPCT:3", "OTMPCT:5", "OTMPCT:8", "OTMPCT:12"]
C_SPREADS = ["OTM1", "OTMPCT:3", "OTMPCT:5", "OTMPCT:8", "OTMPCT:12"]
RATIOS = [(1.0, 2.0), (1.0, 1.0), (1.5, 1.0), (2.0, 1.0), (3.0, 1.0)]
PRICE_ADJUSTS = [
    None,
    ("wide", 0.25, "OTMPCT:12"),   # 高价时卖购更虚（留上涨空间）
    ("tight", 0.25, "OTMPCT:3"),   # 高价时卖购更实（多收权利金）
]


def _cfg(symbol: str) -> BacktestConfig:
    cfg = apply_params({})
    cfg.backtest.symbol = symbol
    return cfg


def _run(symbol: str, p_mny: str, c_mny: str, p_w: float, c_w: float,
         price_adjust: tuple | None, price_threshold: float) -> dict:
    """跑一组卖宽跨，返回结果摘要。"""
    c_leg = LegSpec("C", c_mny, "short", c_w)
    if price_adjust is not None:
        _, _ratio, high_mny = price_adjust
        c_leg.price_adjust = (price_threshold, high_mny)
    strat = MultiLegConfig(
        name=f"{p_mny}|{c_mny}|{p_w}:{c_w}",
        legs=[
            LegSpec("P", p_mny, "short", p_w),
            c_leg,
        ],
    )
    result = run_multileg_backtest(_cfg(symbol), strat, start="20220919")
    p = result.performance
    return {
        "p_mny": p_mny, "c_mny": c_mny, "p_weight": p_w, "c_weight": c_w,
        "price_adjust": price_adjust[0] if price_adjust else None,
        "threshold": round(price_threshold, 4),
        "ret": p.total_return, "dd": p.max_drawdown, "calmar": p.calmar_ratio,
        "n_trades": len(result.trades),
    }


def scan_symbol(symbol: str, median_price: float) -> dict:
    """对单标的做四组扫描。"""
    out: dict = {"A_卖购跨度": [], "B_卖沽跨度": [], "C_比例": [], "D_按价格调整": []}

    # A. 卖购跨度（P 固定 OTM1）
    for c_mny in C_SPREADS:
        out["A_卖购跨度"].append(_run(symbol, "OTM1", c_mny, 1.0, 1.0, None, 0))

    # B. 卖沽跨度（C 取 A 组卡玛最优）
    best_a = max(out["A_卖购跨度"], key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
    for p_mny in P_SPREADS:
        out["B_卖沽跨度"].append(_run(symbol, p_mny, best_a["c_mny"], 1.0, 1.0, None, 0))

    # C. P:C 比例（用 A+B 最优档位）
    best_b = max(out["B_卖沽跨度"], key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
    for p_w, c_w in RATIOS:
        out["C_比例"].append(_run(symbol, best_b["p_mny"], best_b["c_mny"], p_w, c_w, None, 0))

    # D. 按价格动态调整（用 C 组卡玛最优比例）
    best_c = max(out["C_比例"], key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
    for adj in PRICE_ADJUSTS:
        out["D_按价格调整"].append(
            _run(symbol, best_c["p_mny"], best_c["c_mny"],
                 best_c["p_weight"], best_c["c_weight"], adj, median_price)
        )
    return out


def main() -> int:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    symbols = list(data["symbols"])
    result: dict = {
        "meta": {"method": "卖宽跨专项：跨度×比例×按价格调整（正交四组）"},
        "symbols": {},
    }
    from optionlab.config import load_config
    from optionlab.io.loaders import load_underlying
    for sym in symbols:
        # 中位价作为"高价/低价"分界

        df = load_underlying(load_config(), sym)
        median_price = float(df["close"].median())
        print(f"\n=== {sym} 中位价 {median_price:.3f} ===", flush=True)
        result["symbols"][sym] = scan_symbol(sym, median_price)
        OUTPUT.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        for group, pts in result["symbols"][sym].items():
            best = max(pts, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
            print(
                f"  {group:14s} 最优 {best['ret']:+.1%}/{best['calmar']:.2f} "
                f"P={best['p_mny']} C={best['c_mny']} 权重{best['p_weight']}:{best['c_weight']}",
                flush=True,
            )
    print(f"\n扫描数据已写入 {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
