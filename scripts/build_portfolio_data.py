"""组合回测数据：N 标的共享资金池，构造与单标的相同的 report schema。

口径：引擎级组合回测——共享现金池，总担保 ≤ 组合权益 80%，单标的 ≤ 30%。
回测区间统一从共同起始日（默认 2022-09-19）起。
产出写入 report_data.json 的 portfolio 段，结构与 symbols.<标的> 一致，
使 generate_report.build_html() 可用同一套布局渲染组合页。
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
import pandas as pd  # noqa: E402

from build_report_data import _buy_hold, all_variants, apply_params  # noqa: E402
from optionlab.backtest.portfolio_engine import (  # noqa: E402
    SINGLE_SYMBOL_CAP,
    TOTAL_CAP,
    run_portfolio_backtest,
)
from optionlab.config import load_config  # noqa: E402
from optionlab.io.loaders import load_underlying  # noqa: E402

DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "strategy_registry.yaml"
COMMON_START = "20220919"
PORTFOLIO_KEY = "组合"


def _configs_for_variant(registry: dict, symbols: list[str], variant_key: str) -> list:
    """为每个标的取指定 key 的参数组配置；缺失则回退到该标的 primary。"""
    configs = []
    for symbol in symbols:
        reg = registry["symbols"][symbol]
        variants = all_variants(reg, report_only=True)
        variant = next((v for v in variants if v["key"] == variant_key), None)
        if variant is None:
            variant = next(v for v in variants if v["key"] == reg["primary"])
        cfg = apply_params(variant)
        cfg.backtest.symbol = symbol
        configs.append(cfg)
    return configs


def build_portfolio(symbols: list[str], common_start: str = COMMON_START) -> dict:
    """共享资金池组合回测，产出与单标的同 schema 的数据块。"""
    registry = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8")) or {}
    primary_key = registry["symbols"][symbols[0]]["primary"]

    # 组合参数组：主方案 + 每个策略族挑一个跨标的都有的代表组
    common_keys = set.intersection(
        *(
            set(v["key"] for v in all_variants(registry["symbols"][s], report_only=True))
            for s in symbols
        )
    )
    family_reps: dict[str, str] = {}
    for key in common_keys:
        for s in symbols:
            v = next(
                x for x in all_variants(registry["symbols"][s], report_only=True)
                if x["key"] == key
            )
            family_reps.setdefault(v["family"], key)
    combo_keys = [primary_key] + [
        k for fam, k in family_reps.items()
        if fam != next(
            x["family"] for x in all_variants(registry["symbols"][symbols[0]], report_only=True)
            if x["key"] == primary_key
        )
    ]

    results: dict[str, dict] = {}
    variant_data: dict[str, dict] = {}
    for key in combo_keys:
        configs = _configs_for_variant(registry, symbols, key)
        result = run_portfolio_backtest(configs, start=common_start)
        results[key] = result
        v = next(
            x for x in all_variants(registry["symbols"][symbols[0]], report_only=True)
            if x["key"] == key
        )
        variant_data[key] = {
            "family": v["family"],
            "family_label": v["family_label"],
            "label": v["label"].replace(f"[{symbols[0]}] ", "组合 · "),
            "role": v["role"] if key == primary_key else "peer",
            "note": v["note"],
            "params": v.get("params", {}),
            "perf": result.performance.to_dict(),
            "trades": [
                t
                for st in result.strategies.values()
                for t in st.trades_frame().to_dict("records")
            ],
        }

    primary = results[primary_key]
    eq = primary.equity_curve
    dates = eq["date"].dt.strftime("%Y-%m-%d").tolist()
    capital = float(registry["symbols"][symbols[0]].get("capital", 1000000.0))
    # 组合买入持有：各标的 ETF 等权买入持有的均值曲线
    proj = load_config()
    etf_prices: dict[str, pd.Series] = {}
    for sym in symbols:
        etf = load_underlying(proj, sym)
        etf = etf[etf["date"].ge(pd.to_datetime(common_start, format="%Y%m%d"))]
        etf_prices[sym] = etf.set_index("date")["close"]
    bh_values: list[float] = []
    for d in dates:
        ts = pd.Timestamp(d)
        day_vals = [float(s.loc[ts]) for s in etf_prices.values() if ts in s.index]
        bh_values.append(sum(day_vals) / len(day_vals) if day_vals else 0.0)
    bh = _buy_hold(bh_values, capital, dates)

    # ATM 对照：组合关净贷记
    atm_configs = _configs_for_variant(registry, symbols, primary_key)
    atm = run_portfolio_backtest(atm_configs, start=common_start, net_credit_enabled=False)

    return {
        "primary": primary_key,
        "benchmarks": {
            "atm_roll": {
                "label": "ATM 移仓（无净贷记）",
                "perf": atm.performance.to_dict(),
                "trades": [
                    t
                    for st in atm.strategies.values()
                    for t in st.trades_frame().to_dict("records")
                ],
                "values": [round(v, 2) for v in atm.equity_curve["equity"]],
            },
            "buy_hold": {
                "label": "ETF 等权买入持有",
                "perf": bh["perf"],
                "values": bh["values"],
            },
        },
        "variants": variant_data,
        "equity": {
            "dates": dates,
            "values": [round(v, 2) for v in eq["equity"]],
            "curves": {
                key: [round(v, 2) for v in r.equity_curve["equity"]]
                for key, r in results.items()
            },
        },
        # 组合特有的补充数据（详情页模板不读，汇总页/文档用）
        "meta": {
            "method": (
                f"引擎级共享现金池；总担保≤组合权益{TOTAL_CAP:.0%}，"
                f"单标的≤{SINGLE_SYMBOL_CAP:.0%}；先到先得"
            ),
            "start": common_start,
            "symbols": symbols,
            "cash": [round(v, 2) for v in eq["cash"]],
            "collateral": [round(v, 2) for v in eq["collateral"]],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成组合回测数据")
    parser.add_argument("--output", type=Path, default=DATA_PATH)
    args = parser.parse_args()

    data = json.loads(args.output.read_text(encoding="utf-8"))
    symbols = list(data["symbols"].keys())
    portfolio = build_portfolio(symbols)
    # 完整 schema 写入 portfolio 段；build_html("组合") 从此处读取，不污染 symbols
    data["portfolio"] = portfolio
    args.output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    p = portfolio["variants"][portfolio["primary"]]["perf"]
    print(f"组合（共享池，共同区间 {portfolio['meta']['start']} 起）:")
    print(
        f"  收益 {p['total_return']:+.2%} 回撤 {p['max_drawdown']:.2%} "
        f"卡玛 {p['calmar_ratio']:.2f} | 参数组 {len(portfolio['variants'])}"
    )
    print(f"  标的数 {len(symbols)}，写入 {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
