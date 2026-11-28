"""组合回测数据：三标的在共同区间独立跑，权益等权合成。

口径：各标的独立资金池（非共享），各按自己的档位与主方案跑；
回测区间统一从 2022-09-19（三标的期权都有数据的最早日）起。
合成曲线 = 三标的权益曲线按日期对齐后的等权平均。
本脚本在 build_report_data.py 之后运行，把结果写入 report_data.json 的 portfolio 段。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from optionlab.backtest import load_backtest_config, run_backtest
from optionlab.backtest.metrics import compute_performance

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).parent) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(Path(__file__).parent))
from build_report_data import all_variants, apply_params  # noqa: E402

DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "strategy_registry.yaml"
COMMON_START = "20220919"


def build_portfolio(symbols: list[str], common_start: str = COMMON_START) -> dict:
    """共同区间内各标的独立回测，权益等权合成。"""
    registry = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8")) or {}
    curves: dict[str, list[float]] = {}
    dates: list[str] = []
    per_symbol: dict[str, dict] = {}

    for symbol in symbols:
        reg = registry["symbols"][symbol]
        variants = all_variants(reg, report_only=True)
        primary = next(v for v in variants if v["key"] == reg["primary"])
        cfg = apply_params(primary)
        cfg.backtest.symbol = symbol
        cfg.backtest.start = common_start
        result = run_backtest(cfg)
        perf = result.performance.to_dict()
        per_symbol[symbol] = {
            "perf": perf,
            "trades": result.strategy.trades_frame().to_dict("records"),
        }
        eq = result.equity_curve
        dates = eq["date"].dt.strftime("%Y-%m-%d").tolist()
        curves[symbol] = [round(v, 2) for v in eq["equity"]]

    capital = load_backtest_config().backtest.capital
    combined = [
        round(sum(curves[s][i] for s in symbols) / len(symbols), 2)
        for i in range(len(dates))
    ]

    # 组合绩效：以合成权益曲线按 capital 总额计算（三标的各出 1/3，合成规模=单标的资金）
    import pandas as pd

    eq_frame = pd.DataFrame({"date": pd.to_datetime(dates), "equity": combined})
    # 组合逐笔：各标的逐笔拼接（仅用于绩效函数的交易统计，不参与权益计算）
    trades = pd.concat(
        [pd.DataFrame(v["trades"]) for v in per_symbol.values()], ignore_index=True
    )
    perf_combined = compute_performance(eq_frame, trades, capital).to_dict()

    return {
        "method": "三标的独立资金池、等权合成；非共享资金池，无资金竞争",
        "start": common_start,
        "symbols": symbols,
        "dates": dates,
        "curves": curves,
        "combined": combined,
        "per_symbol": per_symbol,
        "perf": perf_combined,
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
    print(f"组合（共同区间 {portfolio['start']} 起）:")
    print(
        f"  收益 {p['total_return']:+.2%} 回撤 {p['max_drawdown']:.2%} "
        f"卡玛 {p['calmar_ratio']:.2f}"
    )
    print(f"  写入 {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
