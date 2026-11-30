"""生成回测报告数据 outputs/backtest/report_data.json。

方案来自 config/options/strategy_registry.yaml（策略族 + 参数组 + 调参记录），
每次跑全部参数组，导出绩效、逐笔记录与权益曲线，供 generate_report.py 渲染。

数据 schema 为多标的预留：{meta, symbols: {symbol: {...}}}。
当前默认只跑注册表里的 symbol，可用 --symbols 覆盖。

用法：
    python scripts/options/build_report_data.py                       # 跑注册表标的
    python scripts/options/build_report_data.py --symbols 159915 510300
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from optionlab.backtest import load_backtest_config, run_backtest
from optionlab.backtest.config import BacktestConfig, BandParams, CountBandParams
from optionlab.backtest.engine import prepare_data

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"


def load_registry(path: Path = REGISTRY_PATH) -> dict:
    """加载方案注册表（多标的：symbols.{标的}.{families, primary, ...}）。"""
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    symbols = payload.get("symbols")
    if not symbols:
        raise ValueError(f"{path} 缺少 symbols 段")
    for symbol, reg in symbols.items():
        if not reg.get("families") or not reg.get("primary"):
            raise ValueError(f"{path} 标的 {symbol} 缺少 families 或 primary")
    return payload


def _set_nested(config: BacktestConfig, key: str, value: Any) -> None:
    """按 'dynamic_floor.bands' 形式的路径覆盖配置字段。"""
    parts = key.split(".")
    obj: Any = config
    for part in parts[:-1]:
        obj = getattr(obj, part)
    setattr(obj, parts[-1], value)


def apply_params(variant: dict) -> BacktestConfig:
    """按参数组构造回测配置。"""
    cfg = load_backtest_config()
    for key, value in variant.get("params", {}).items():
        if key.endswith("dynamic_floor.bands"):
            value = [BandParams(upper=b["upper"], ratio=b["ratio"]) for b in value]
        elif key.endswith("count_by_price.bands"):
            value = [CountBandParams(upper=b["upper"], count=b["count"]) for b in value]
        _set_nested(cfg, key, value)
    return cfg


def all_variants(registry: dict, report_only: bool = False) -> list[dict]:
    """展平参数组，附族信息。

    report_only=True 时只保留 registry.report_variants 列出的组（报告精简），
    其余参数组仍留在注册表供回溯。
    """
    selected = set(registry.get("report_variants") or [])
    flat: list[dict] = []
    for family in registry["families"]:
        for variant in family["variants"]:
            if report_only and variant["key"] not in selected:
                continue
            item = dict(variant)
            item["family"] = family["key"]
            item["family_label"] = family["label"]
            flat.append(item)
    return flat


def _buy_hold(spot: list[float], capital: float, dates: list[str]) -> dict:
    """ETF 买入持有基准（与权益曲线同起点）。"""
    values = [capital * s / spot[0] for s in spot]
    d0 = date.fromisoformat(dates[0])
    d1 = date.fromisoformat(dates[-1])
    years = (d1 - d0).days / 365.0
    total = values[-1] / capital - 1
    peak = values[0]
    mdd = 0.0
    for value in values:
        peak = max(peak, value)
        mdd = min(mdd, (value - peak) / peak)
    return {
        "perf": {
            "total_return": round(total, 6),
            "annualized_return": round((1 + total) ** (1 / years) - 1, 6),
            "max_drawdown": round(mdd, 6),
            "calmar_ratio": (
                round(((1 + total) ** (1 / years) - 1) / abs(mdd), 4) if mdd < 0 else None
            ),
            # 期末按市值结算，与 ATM 移仓的已实现损益同口径
            "realized_pnl": round(values[-1] - capital, 2),
            "final_equity": round(values[-1], 2),
        },
        "values": [round(v, 2) for v in values],
    }


def _run_window(
    symbol: str, registry: dict,
    start: str | None = None, end: str | None = None,
) -> dict:
    """跑单个标的在指定区间的全部参数组。start/end 为 %Y%m%d 或 None(全样本)。"""
    variants = all_variants(registry, report_only=True)
    results: dict[str, dict] = {}

    # 函数化评分：从调参证据读取 score/CV，供报告按 score 排序展示。
    # 数据链标准化：score 的真相源是 function_tuning_{symbol}.json，不在报告里重算。
    # 双区间标的的全区间视图：优先用全样本调参证据备份；未做全样本调参时
    # 退回主证据（分数仅供参考，口径差异在页面注明）。
    default_tuning = OUTPUT.parent / f"function_tuning_{symbol}.json"
    full_tuning = OUTPUT.parent / f"function_tuning_{symbol}_full.json"
    tuning_path = (
        full_tuning if start is None and full_tuning.exists() else default_tuning
    )
    # 陡峭S型定向探索标的：注册表 note 标注"定向探索"时，分数真相源改用 steep 证据。
    # 不硬编码标的——由注册表内容驱动，新增类似标的自动适配。
    steep_tuning = OUTPUT.parent / f"function_exploration_{symbol}_steep.json"
    if steep_tuning.exists() and any(
        "--steep" in v.get("note", "")
        for v in registry["families"][0]["variants"]
    ):
        tuning_path = steep_tuning
    tuning_scores: dict[str, dict] = {}
    # 全族调参摘要：供详情页「拟合说明」展示选中 vs 落选的分数与平原对比。
    # 落选函数不在注册表里，但它们是"为什么选这个"的关键证据。
    fit_summary: dict[str, dict] = {}
    if tuning_path.exists():
        tuning = json.loads(tuning_path.read_text(encoding="utf-8"))
        for kind, res in tuning.get("results", {}).items():
            fit_summary[kind] = {
                "feasible": bool(res.get("feasible")),
                "score": round(res.get("score") or 0, 4),
                "neighbor_cv": res.get("neighbor_cv"),
                "plateau": res.get("plateau"),
            }
            if res.get("feasible"):
                tuning_scores[f"{kind}_{symbol}"] = {
                    "score": res["score"],
                    "neighbor_cv": res["neighbor_cv"],
                    "plateau": res.get("plateau", False),
                }

    # 一次预处理、全变体复用：prepare_data 约 3s，逐变体重载会浪费数分钟
    pre_cfg = load_backtest_config()
    pre_cfg.backtest.symbol = symbol
    if start:
        pre_cfg.backtest.start = start
    if end:
        pre_cfg.backtest.end = end
    preloaded = prepare_data(pre_cfg)

    for variant in variants:
        key = variant["key"]
        cfg = apply_params(variant)
        cfg.backtest.symbol = symbol
        if start:
            cfg.backtest.start = start
        if end:
            cfg.backtest.end = end
        result = run_backtest(cfg, preloaded=preloaded)
        p = result.performance
        results[key] = {"variant": variant, "result": result, "config": cfg}
        print(
            f"  [{symbol}] {key:22s} 收益 {p.total_return:+7.2%} "
            f"回撤 {p.max_drawdown:7.2%} 笔数 {p.total_trades}"
        )

    primary_key = registry["primary"]
    if primary_key not in results:
        raise ValueError(f"主方案 {primary_key} 不在参数组中")
    primary = results[primary_key]["result"]
    primary_cfg = results[primary_key]["config"]

    # ATM 无净贷记对照：与主方案同配置，只关净贷记
    bl_cfg = primary_cfg.model_copy(deep=True)
    baseline = run_backtest(bl_cfg, net_credit_enabled=False, preloaded=preloaded)

    eq = primary.equity_curve
    dates = eq["date"].dt.strftime("%Y-%m-%d").tolist()
    spot = [float(x) for x in eq["spot"]]
    capital = float(primary_cfg.backtest.capital)
    bh = _buy_hold(spot, capital, dates)

    # 参数组数据（绩效 + 逐笔 + 曲线 + 注册表元信息）
    variant_data: dict[str, dict] = {}
    for key, item in results.items():
        v = item["variant"]
        result = item["result"]
        variant_data[key] = {
            "family": v["family"],
            "family_label": v["family_label"],
            "label": v["label"],
            "role": v["role"],
            "note": v["note"],
            "params": v.get("params", {}),
            "fit": tuning_scores.get(key, {}),
            "perf": result.performance.to_dict(),
            "trades": result.strategy.trades_frame().to_dict("records"),
        }

    return {
        "primary": primary_key,
        "fit_summary": fit_summary,
        "benchmarks": {
            "atm_roll": {
                "label": "ATM 移仓（无净贷记）",
                "perf": baseline.performance.to_dict(),
                "trades": baseline.strategy.trades_frame().to_dict("records"),
                "values": [round(v, 2) for v in baseline.equity_curve["equity_mtm"]],
            },
            "buy_hold": {
                "label": "ETF 买入持有",
                "perf": bh["perf"],
                "values": bh["values"],
            },
        },
        "variants": variant_data,
        "equity": {
            "dates": dates,
            # 所有曲线统一在 curves 里（市值口径 equity_mtm，与 perf 同源）；
            # 不再存 values/market_values/realized_values 等重复或未使用的字段。
            "curves": {
                key: [round(v, 2) for v in item["result"].equity_curve["equity_mtm"]]
                for key, item in results.items()
            },
        },
    }


# 510300 的全样本区间比其他两个标的长（2019-12 起 vs 2022-09 起），
# 累计收益不可直接横向比较。为统一口径，顶层数据改用共同区间（2022-09-19 起），
# 全区间数据存 alt_window 供详情页切换查看（默认共同区间）。
COMMON_START = "20220919"
COMMON_END = "20261127"
def is_tuning_window(reg: dict) -> bool:
    """按调参区间定标的标的（ref_source=median_tuning_window）需双区间视图。

    不硬编码标的：新增标的只要按区间调参，自动纳入共同区间口径。
    """
    variants = reg["families"][0]["variants"]
    return any(
        v.get("params", {}).get("strategy.dynamic_floor.formula_ref_source")
        == "median_tuning_window"
        for v in variants
    )


def build_symbol(symbol: str, registry: dict) -> dict:
    if is_tuning_window(registry):
        print(f"  [{symbol}] 两套区间：默认共同区间 + 全区间备选")
        common = _run_window(symbol, registry, start=COMMON_START, end=COMMON_END)
        full = _run_window(symbol, registry)
        # 起点按实际数据算（510300 是 2019-12，510050 是 2015-02），不硬编码
        full["label"] = f"全区间（{full['equity']['dates'][0][:7]} 起）"
        full["window"] = "full"
        common["label"] = "共同区间（2022-09 起）"
        common["window"] = "common"
        common["alt_window"] = full
        return common
    return _run_window(symbol, registry)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成回测报告数据")
    parser.add_argument("--symbols", nargs="+", default=None, help="标的列表，默认读注册表")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="输出 JSON 路径")
    args = parser.parse_args(argv)

    registry = load_registry()
    symbols = args.symbols or list(registry["symbols"].keys())

    # 指定 --symbols 且用默认输出时，保留已有其他标的，避免单标的覆盖全表
    data = {"meta": {}, "symbols": {}}
    if args.symbols and args.output == OUTPUT and OUTPUT.exists():
        existing = json.loads(OUTPUT.read_text(encoding="utf-8"))
        data["symbols"] = existing.get("symbols", {})
    data["meta"] = {
        "generated_at": date.today().isoformat(),
        "registry": "config/options/strategy_registry.yaml",
        "margin_basis": "上交所ETF期权公式 + 券商上浮20%",
    }
    for symbol in symbols:
        print(f"\n=== {symbol} ===")
        if symbol not in registry["symbols"]:
            raise ValueError(f"注册表无标的 {symbol} 的档位配置，可用: {list(registry['symbols'])}")
        data["symbols"][symbol] = build_symbol(symbol, registry["symbols"][symbol])

    # 策略实验数据：2026-11-30 全面函数化后，旧实验以 fixed_20_80 离散方案
    # 为基准，与当前函数方案口径不一致，已从报告层移除。
    # 研究资产本身保留在 scripts/options/ 与 research/experiments/。
    data["experiments"] = []

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"\n报告数据已写入 {args.output}")
    print(f"标的: {', '.join(symbols)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
