"""组合回测数据：N 标的共享资金池，通用（不硬编码标的数）。

口径：引擎级组合回测——共享现金池，总担保 ≤ 组合权益 80%，单标的 ≤ 30%。
回测区间统一从共同起始日（默认 2022-09-19）起。
本脚本在 build_report_data.py 之后运行，把结果写入 report_data.json 的 portfolio 段。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
from build_report_data import all_variants, apply_params  # noqa: E402
from optionlab.backtest.portfolio_engine import (  # noqa: E402
    SINGLE_SYMBOL_CAP,
    TOTAL_CAP,
    run_portfolio_backtest,
)

DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "strategy_registry.yaml"
COMMON_START = "20220919"


def build_portfolio(symbols: list[str], common_start: str = COMMON_START) -> dict:
    """共享资金池组合回测。"""
    registry = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8")) or {}
    configs = []
    for symbol in symbols:
        reg = registry["symbols"][symbol]
        variants = all_variants(reg, report_only=True)
        primary = next(v for v in variants if v["key"] == reg["primary"])
        cfg = apply_params(primary)
        cfg.backtest.symbol = symbol
        configs.append(cfg)

    result = run_portfolio_backtest(configs, start=common_start)
    eq = result.equity_curve
    dates = eq["date"].dt.strftime("%Y-%m-%d").tolist()

    per_symbol: dict[str, dict] = {
        sym: {
            "trades_count": len(st.trades),
        }
        for sym, st in result.strategies.items()
    }

    return {
        "method": (
            f"引擎级共享现金池；总担保≤组合权益{TOTAL_CAP:.0%}，"
            f"单标的≤{SINGLE_SYMBOL_CAP:.0%}；先到先得"
        ),
        "start": common_start,
        "symbols": symbols,
        "dates": dates,
        "combined": [round(v, 2) for v in eq["equity"]],
        "cash": [round(v, 2) for v in eq["cash"]],
        "collateral": [round(v, 2) for v in eq["collateral"]],
        "per_symbol": per_symbol,
        "perf": result.performance.to_dict(),
        "trades": [
            t for st in result.strategies.values() for t in st.trades_frame().to_dict("records")
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成组合回测数据")
    parser.add_argument("--output", type=Path, default=DATA_PATH)
    args = parser.parse_args()

    data = json.loads(args.output.read_text(encoding="utf-8"))
    symbols = list(data["symbols"].keys())
    portfolio = build_portfolio(symbols)
    data["portfolio"] = portfolio
    args.output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    p = portfolio["perf"]
    print(f"组合（共享池，共同区间 {portfolio['start']} 起）:")
    print(
        f"  收益 {p['total_return']:+.2%} 回撤 {p['max_drawdown']:.2%} "
        f"卡玛 {p['calmar_ratio']:.2f}"
    )
    print(f"  标的数 {len(symbols)}，写入 {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
