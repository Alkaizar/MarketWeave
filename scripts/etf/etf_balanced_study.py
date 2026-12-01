"""股债平衡 study 入口：510300 + 2% 理财，50/50 季度/月度对照。

三基准：满仓股票、纯理财、50/50 买入持有不再平衡。
显式调用 buy_hold_balanced 对照组，区分"再平衡贡献"与"资产配置贡献"。
用法：python scripts/etf/etf_balanced_study.py
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from optionlab.etf.balanced import (  # noqa: E402
    Setup,
    buy_hold_balanced,
    load_daily,
    metrics,
    run_backtest,
)

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "balanced_510300.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "balanced_510300.json"


def main() -> None:
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    su = cfg["setup"]
    fx = cfg["fixed"]
    df = load_daily(PROJECT_ROOT / su["data"], su["start"], su["end"])
    dates = [str(d.date()) for d in df["date"]]

    results: dict[str, dict] = {}
    for freq in fx["rebalance_options"]:
        setup = Setup(
            capital=su["capital"],
            commission=su["commission"],
            min_commission=su["min_commission"],
            cash_interest=su["cash_interest"],
            stock_ratio=fx["stock_ratio"],
            rebalance=freq,
        )
        res = run_backtest(df, setup)
        m = metrics(res["equity"])
        results[freq] = {
            "metrics": m,
            "n_rebalances": len(res["rebalances"]),
            "fees_total": res["fees_total"],
            "final_stock_weight": float(res["stock_weight"][-1]),
            "mean_stock_weight": float(np.mean(res["stock_weight"])),
            "rebalances": res["rebalances"],
        }
        print(
            f"{freq}: ret={m['total_return']:+.2%} mdd={m['max_drawdown']:.1%} "
            f"rebalances={len(res['rebalances'])}",
            flush=True,
        )

    # 三基准（与策略同区间、同计息口径）
    close = df["close"].to_numpy()
    stock_eq = close / close[0] * su["capital"]
    cash_eq = su["capital"] * (1 + su["cash_interest"]) ** (
        np.arange(len(df)) / 252
    )
    balanced_setup = Setup(
        capital=su["capital"], commission=su["commission"],
        min_commission=su["min_commission"], cash_interest=su["cash_interest"],
        stock_ratio=fx["stock_ratio"], rebalance="quarterly",
    )
    hold_eq = buy_hold_balanced(df, balanced_setup)
    benchmarks = {
        "stock_100": metrics(stock_eq),
        "cash_100": metrics(cash_eq),
        "balanced_hold": metrics(hold_eq),
    }

    crit = cfg["criteria"]
    conclusions = {}
    for freq, r in results.items():
        m, b = r["metrics"], benchmarks
        excess_cash = m["total_return"] - b["cash_100"]["total_return"]
        excess_hold = m["total_return"] - b["balanced_hold"]["total_return"]
        dd_advantage = m["max_drawdown"] - b["stock_100"]["max_drawdown"]
        conclusions[freq] = {
            "excess_vs_cash": excess_cash,
            "excess_vs_balanced_hold": excess_hold,
            "drawdown_advantage": dd_advantage,
            "pass": (
                dd_advantage >= crit["min_drawdown_advantage"]
                and excess_cash > crit["min_excess_vs_cash"]
                and excess_hold > crit["min_excess_vs_balanced_hold"]
            ),
        }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_balanced_study.py",
            "family": cfg["family"],
            "specification": cfg["specification"],
            "symbol": su["symbol"],
            "period": [su["start"], su["end"]],
            "trading_days": len(df),
            "setup": su,
            "fixed": fx,
            "criteria": crit,
            "note": (
                "债券腿用固定年化 2% 理财代替（按日复利），不含信用风险与申赎限制。"
                "三基准同区间同计息口径；再平衡贡献 = 策略收益 − 50/50 买入持有收益。"
                "单标的单比例，仅作描述性对照，不做显著性推断。"
            ),
        },
        "dates": [dates[0], dates[-1]],
        "benchmarks": benchmarks,
        "strategies": results,
        "conclusions": conclusions,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "benchmarks": {
                    k: round(v["total_return"], 4) for k, v in benchmarks.items()
                },
                "conclusions": {
                    k: {kk: round(vv, 4) if isinstance(vv, float) else vv
                        for kk, vv in v.items()}
                    for k, v in conclusions.items()
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
