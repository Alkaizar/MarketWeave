"""多腿策略批量回测：6 策略 × 3 参数组 × 3 标的。

产出 outputs/backtest/multileg_data.json，结构与 report_data.json 分离。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml

from optionlab.backtest.config import load_backtest_config
from optionlab.backtest.multileg_engine import LegSpec, MultiLegConfig, run_multileg_backtest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
REGISTRY = PROJECT_ROOT / "config" / "options" / "multileg_registry.yaml"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "multileg_data.json"
COMMON_START = "20220919"


def build(symbols: list[str], strategies: list[dict]) -> dict:
    data: dict = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "start": COMMON_START,
            "registry": "config/options/multileg_registry.yaml",
            "source_levels": "方法论：一手券商/交易所资料；实测参考：雪球社区（非一手）",
        },
        "symbols": {},
    }
    for sym in symbols:
        cfg = load_backtest_config()
        cfg.backtest.symbol = sym
        data["symbols"][sym] = {}
        for st in strategies:
            rows = {}
            for v in st["variants"]:
                legs = [
                    LegSpec(
                        call_put=lg["call_put"],
                        moneyness=lg["moneyness"],
                        direction=lg["direction"],
                        weight=lg.get("weight", 1),
                    )
                    for lg in v["legs"]
                ]
                strat = MultiLegConfig(
                    name=v["key"],
                    legs=legs,
                    capital_ratio=v.get("capital_ratio", 0.8),
                    hold_underlying=v.get("hold_underlying", False),
                )
                result = run_multileg_backtest(cfg, strat, start=COMMON_START)
                p = result.performance
                rows[v["key"]] = {
                    "label": v["label"],
                    "perf": p.to_dict(),
                    "equity": [round(x, 2) for x in result.equity_curve["equity"]],
                    "trades": result.trades.to_dict("records"),
                    "n_rolls": result.n_rolls,
                }
                print(
                    f"  [{sym}] {st['key']:18s} {v['key']:14s} "
                    f"收益{p.total_return:+7.2%} 回撤{p.max_drawdown:7.2%} "
                    f"卡玛{p.calmar_ratio:5.2f}"
                )
            data["symbols"][sym][st["key"]] = {
                "label": st["label"],
                "description": st["description"],
                "source": st["source"],
                "variants": rows,
            }
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="多腿策略批量回测")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}
    strategies = registry["strategies"]
    report_data = json.loads(
        (PROJECT_ROOT / "outputs" / "backtest" / "report_data.json").read_text(encoding="utf-8")
    )
    symbols = list(report_data["symbols"].keys())
    print(f"多腿策略回测：{len(strategies)} 策略 × {len(symbols)} 标的，共同区间 {COMMON_START} 起")
    data = build(symbols, strategies)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"数据已写入 {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
