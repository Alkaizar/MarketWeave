"""卖沽主方案的样本外稳定性分段检验。

设计说明（诚实标注局限）：
  参数来自全样本调参，因此这不是严格 Walk-Forward（训练段选参、测试段只开一次）。
  本检验把全样本按日期切成前后两段，用**相同的注册参数**各跑一次，对比绩效
  是否稳定——能发现"全靠某一段撑着"的不稳，但不能替代真正的 OOS。
  每段独立从初始资金起跑，故两段绩效可比。

输出：outputs/backtest/walk_forward.json
用法：python scripts/options/walk_forward_check.py
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import yaml
from build_report_data import apply_params

from optionlab.backtest import run_backtest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
BT = PROJECT_ROOT / "outputs" / "backtest"
REGISTRY = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"
OUTPUT = BT / "walk_forward.json"


def _perf_summary(perf) -> dict:
    return {
        "total_return": round(perf.total_return, 6),
        "annualized_return": round(perf.annualized_return, 6),
        "max_drawdown": round(perf.max_drawdown, 6),
        "calmar_ratio": round(perf.calmar_ratio, 4) if perf.calmar_ratio is not None else None,
        "total_trades": perf.total_trades,
    }


def main() -> None:
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    report = json.loads((BT / "report_data.json").read_text(encoding="utf-8"))
    result = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "method": (
                "前后两段独立回测（相同参数），非严格Walk-Forward；"
                "参数来自全样本，后段非真OOS"
            ),
            "caveat": "后段行情间接参与了全样本调参，结论仅作分段稳定性参考，不替代样本外验证",
        },
        "symbols": {},
    }

    for symbol in report["symbols"]:  # 从报告数据读，新增标的自动纳入
        s = report["symbols"][symbol]
        primary = s["primary"]
        variant = next(
            v
            for f in registry["symbols"][symbol]["families"]
            for v in f["variants"]
            if v["key"] == primary
        )
        dates = s["equity"]["dates"]
        mid = len(dates) // 2
        split_date = dates[mid].replace("-", "")

        # 注意：不能用 preloaded——引擎在 preloaded 分支会忽略 cfg.start/end，
        # 导致两段都跑全样本。分段检验必须让引擎自己按日期过滤（慢但正确）。
        segments = {}
        # 首段必须从展示区间首日（双区间标的即共同区间起点）起算；
        # start=None 会让引擎从全样本起点跑，与 second_half/full 口径失衡。
        window_start = dates[0].replace("-", "")
        for label, end, start in (
            ("first_half", split_date, window_start),
            ("second_half", None, split_date),
        ):
            seg_cfg = apply_params(variant)
            seg_cfg.backtest.symbol = symbol
            seg_cfg.backtest.start = start
            seg_cfg.backtest.end = end
            perf = run_backtest(seg_cfg).performance
            segments[label] = _perf_summary(perf)

        full = s["variants"][primary]["perf"]
        seg_ret = [segments[k]["total_return"] for k in ("first_half", "second_half")]
        result["symbols"][symbol] = {
            "primary": primary,
            "split_date": dates[mid],
            "full": _perf_summary(type("P", (), {
                "total_return": full["total_return"],
                "annualized_return": full["annualized_return"],
                "max_drawdown": full["max_drawdown"],
                "calmar_ratio": full["calmar_ratio"],
                "total_trades": full["total_trades"],
            })()),
            "segments": segments,
            "both_positive": all(r > 0 for r in seg_ret),
            "min_segment_return": min(seg_ret),
        }
        print(
            f"{symbol} {primary}: 前段 {segments['first_half']['total_return']:+.2%} "
            f"/ 后段 {segments['second_half']['total_return']:+.2%} "
            f"/ 全样本 {full['total_return']:+.2%}"
        )

    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"分段检验结果写入: {OUTPUT}")


if __name__ == "__main__":
    main()
