"""跑卖宽跨共享资金池组合回测，生成组合页数据。

各标的腿定义取 dynamic_ratio.json 的卡玛最优方案（静态比例或动态分档）。
输出 outputs/backtest/strangle_portfolio.json。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
from build_report_data import apply_params  # noqa: E402
from optionlab.backtest.multileg_engine import (  # noqa: E402
    LegSpec,
    MultiLegConfig,
)
from optionlab.backtest.multileg_portfolio_engine import (  # noqa: E402
    run_multileg_portfolio,
)

BT = PROJECT_ROOT / "outputs" / "backtest"
DYNAMIC = BT / "dynamic_ratio.json"
STRANGLE = BT / "strangle_scan.json"
OUTPUT = BT / "strangle_portfolio.json"
SYMBOLS = ("510300", "510500", "159915")


def _best_legs(symbol: str) -> tuple[list[LegSpec], dict]:
    """从扫描数据取该标的卡玛最优卖宽跨腿定义。"""
    dyn = json.loads(DYNAMIC.read_text(encoding="utf-8"))["symbols"][symbol]
    scan = json.loads(STRANGLE.read_text(encoding="utf-8"))["symbols"][symbol]
    best_dyn = max(dyn, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
    best_scan = max(
        scan["B_卖沽跨度"] + scan["D_按价格调整"],
        key=lambda r: r["calmar"] if r["calmar"] is not None else -9,
    )
    p_mny = best_scan["p_mny"]
    c_mny = best_scan["c_mny"]
    # 动态比例方案：把 schedule 转成 weight_schedule
    if best_dyn["group"].startswith("动态") and best_dyn["schedule"]:
        p_leg = LegSpec("P", p_mny, "short", 1.0)
        p_leg.weight_schedule = best_dyn["schedule"]
        info = {
            "source": "dynamic_ratio", "group": best_dyn["group"],
            "p_mny": p_mny, "c_mny": c_mny,
        }
    else:
        pw = best_dyn.get("p_weight", 1.0)
        p_leg = LegSpec("P", p_mny, "short", pw)
        info = {
            "source": "dynamic_ratio", "group": best_dyn["group"],
            "p_mny": p_mny, "c_mny": c_mny, "p_weight": pw,
        }
    return [p_leg, LegSpec("C", c_mny, "short", 1.0)], info


def main() -> None:
    books = []
    infos = {}
    for sym in SYMBOLS:
        cfg = apply_params({})
        cfg.backtest.symbol = sym
        legs, info = _best_legs(sym)
        books.append((cfg, MultiLegConfig(name=sym, legs=legs)))
        infos[sym] = info

    print("=== 卖宽跨共享池组合回测 ===", flush=True)
    result = run_multileg_portfolio(books, start="20220919")
    perf = result["performance"]
    delta = result["equity"][-1] - 1_000_000
    pnl = sum(t["pnl"] for t in result["trades"])
    assert abs(delta - pnl) < 1.0, f"pnl 恒等式不成立: 差 {delta - pnl}"

    payload = {
        "primary": "dynamic_optimal",
        "variants": {
            "dynamic_optimal": {
                "label": "动态比例最优组合",
                "perf": {
                    "total_return": perf.total_return,
                    "annualized_return": perf.annualized_return,
                    "max_drawdown": perf.max_drawdown,
                    "win_rate": perf.win_rate,
                    "total_trades": len(result["trades"]),
                    "realized_pnl": pnl,
                    "final_equity": result["equity"][-1],
                    "calmar_ratio": perf.calmar_ratio,
                },
                "legs": infos,
            }
        },
        "equity": {"dates": result["dates"], "values": result["equity"]},
        "trades": result["trades"],
        "meta": result["meta"],
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(
        f"组合收益 {perf.total_return:+.2%} 回撤 {perf.max_drawdown:.2%} "
        f"卡玛 {perf.calmar_ratio:.2f} 交易 {len(result['trades'])}",
        flush=True,
    )
    print(f"数据已写入 {OUTPUT}")


if __name__ == "__main__":
    main()
