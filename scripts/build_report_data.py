"""生成回测报告数据 outputs/backtest/report_data.json。

从 config/backtest.yaml 读取回测参数，跑六组参数对照，
导出绩效、逐笔记录与权益曲线，供 generate_report.py 渲染。

六组对照：
- 30_80 / 20_80 / 30_70：固定下限/上限
- dyn_band：动态区间（级差 5%）
- dyn_step10：动态区间（级差 10%）
- dyn_formula：动态公式 K=0.5

用法：
    python scripts/build_report_data.py
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from optionlab.backtest import load_backtest_config, run_backtest
from optionlab.backtest.config import BandParams, CountBandParams

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"

# 参数对照：(名称, 下限, 上限, 动态模式)
# 保证金口径：上交所 ETF 期权公式 + 券商上浮 20%
VARIANTS = [
    ("20_80", 0.2, 0.8, None),       # 固定比例对照
    ("dyn_band", 0.2, 0.8, "band"),  # 动态比例对照
    ("count_linear30", 0.2, 0.8, "count_linear30"),  # 等差递减对照
    ("count_linear20", 0.2, 0.8, "count_linear20"),  # 等差递减对照
    ("count_pyramid35", 0.2, 0.8, "count_pyramid35"),
    ("count_pyramid45", 0.2, 0.8, "count_pyramid45"),
    ("count_pyramid50", 0.2, 0.8, "count_pyramid50"),  # 主方案
]

# 按价格定张数：价格边界（4.0 以上 0 张）
COUNT_UPPERS = [2.0, 2.5, 3.0, 3.5, 4.0, 999.0]
# 等差递减对照
COUNT_LINEAR30 = [30, 25, 20, 15, 10, 0]
COUNT_LINEAR20 = [20, 17, 14, 11, 8, 0]
# 金字塔递减（越高越少）：底 35/45/50，衰减约 45%
COUNT_PYRAMID35 = [35, 16, 7, 3, 1, 0]
COUNT_PYRAMID45 = [45, 20, 9, 4, 2, 0]
COUNT_PYRAMID50 = [50, 22, 10, 4, 2, 0]  # 最优：收益高、回撤低

COUNT_MODES = {
    "count_linear30": COUNT_LINEAR30,
    "count_linear20": COUNT_LINEAR20,
    "count_pyramid35": COUNT_PYRAMID35,
    "count_pyramid45": COUNT_PYRAMID45,
    "count_pyramid50": COUNT_PYRAMID50,
}

# 10% 级差备选档位
BANDS_STEP10 = [
    (1.0, 0.65), (1.5, 0.60), (2.0, 0.50), (2.5, 0.40),
    (3.0, 0.30), (3.5, 0.20), (4.0, 0.10), (999.0, 0.0),
]


def run_variant(name: str, lo: float, hi: float, mode: str | None):
    """按参数组跑回测，返回 (result, config)。"""
    cfg = load_backtest_config()
    cfg.strategy.collateral_ratio = lo
    cfg.strategy.max_collateral_ratio = hi
    if mode == "band":
        cfg.strategy.dynamic_floor.enabled = True
        cfg.strategy.dynamic_floor.mode = "band"
    elif mode == "step10":
        cfg.strategy.dynamic_floor.enabled = True
        cfg.strategy.dynamic_floor.mode = "band"
        cfg.strategy.dynamic_floor.bands = [
            BandParams(upper=u, ratio=r) for u, r in BANDS_STEP10
        ]
    elif mode == "formula":
        cfg.strategy.dynamic_floor.enabled = True
        cfg.strategy.dynamic_floor.mode = "formula"
    elif mode in COUNT_MODES:
        cfg.strategy.count_by_price.enabled = True
        cfg.strategy.count_by_price.bands = [
            CountBandParams(upper=u, count=c)
            for u, c in zip(COUNT_UPPERS, COUNT_MODES[mode], strict=True)
        ]
    return run_backtest(cfg), cfg


def main() -> int:
    results: dict = {}
    configs: dict = {}
    for name, lo, hi, mode in VARIANTS:
        result, cfg = run_variant(name, lo, hi, mode)
        results[name] = result
        configs[name] = cfg
        p = result.performance
        print(
            f"[{name}] 收益 {p.total_return:+.2%} 回撤 {p.max_drawdown:.2%} "
            f"笔数 {p.total_trades}"
        )

    # 主方案 = 优化后的动态比例区间（金字塔式比例，收益最高）
    # 金字塔定张数 50→0 作为对照（张数上限更低、尾部风险更小）
    MAIN_VARIANT = "dyn_band"
    main_result = results[MAIN_VARIANT]
    main_cfg = configs[MAIN_VARIANT]

    # 无净贷记对照（ATM 移仓）：用与主方案相同的张数表，只关掉净贷记约束
    bl_cfg = configs[MAIN_VARIANT].model_copy(deep=True)
    baseline = run_backtest(bl_cfg, net_credit_enabled=False)

    eq = main_result.equity_curve
    dates = eq["date"].dt.strftime("%Y-%m-%d").tolist()
    spot = [float(x) for x in eq["spot"]]
    capital = float(main_cfg.backtest.capital)

    # ETF 买入持有基准
    bh = [capital * s / spot[0] for s in spot]
    d0 = date.fromisoformat(dates[0])
    d1 = date.fromisoformat(dates[-1])
    years = (d1 - d0).days / 365.0
    bh_total = bh[-1] / capital - 1
    peak = bh[0]
    bh_mdd = 0.0
    for value in bh:
        peak = max(peak, value)
        bh_mdd = min(bh_mdd, (value - peak) / peak)

    data = {
        "perf_main": main_result.performance.to_dict(),
        "perf_bl": baseline.performance.to_dict(),
        "perf_bh": {
            "total_return": round(bh_total, 6),
            "annualized_return": round((1 + bh_total) ** (1 / years) - 1, 6),
            "max_drawdown": round(bh_mdd, 6),
        },
        "trades": main_result.strategy.trades_frame().to_dict("records"),
        "trades_bl": baseline.strategy.trades_frame().to_dict("records"),
        "variants": {
            name: {
                "perf": result.performance.to_dict(),
                "trades": result.strategy.trades_frame().to_dict("records"),
            }
            for name, result in results.items()
        },
        "equity": {
            "dates": dates,
            "values": [round(v, 2) for v in eq["equity"].tolist()],
            "baseline": [round(v, 2) for v in baseline.equity_curve["equity"].tolist()],
            "buyhold": [round(v, 2) for v in bh],
            "curves": {
                name: [round(v, 2) for v in result.equity_curve["equity"].tolist()]
                for name, result in results.items()
            },
        },
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"\n报告数据已写入 {OUTPUT}")
    print(f"样本区间 {dates[0]} ~ {dates[-1]}（{len(dates)} 个交易日）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
