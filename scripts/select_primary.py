"""按参数平原法选择各标的的主方案（primary）。

金融领域回测选参的最佳实践（见 docs/backtest_report.md「主方案选择方法」）：
1. 族内平原度：用收益与卡玛的变异系数（CV）衡量参数邻域稳定性，CV 越小越平。
   单方案族不构成平原，不参与比较；负均值 CV 视为无穷大。
2. 选最稳定族：收益 CV 与卡玛 CV 的均值最小者。
3. 两阶段筛选：在最稳定族内，先按收益门槛（全组最高收益 × 70%）筛，
   再在达标者里取卡玛最高者为主方案。

用法：python scripts/select_primary.py [--apply]  （--apply 才写注册表）
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "strategy_registry.yaml"
RET_FLOOR_RATIO = 0.70


def _cv(values: list[float]) -> float:
    """变异系数：标准差 / |均值|；均值为 0 或负时视为无穷大。"""
    mean = statistics.mean(values)
    if mean <= 0:
        return float("inf")
    sd = statistics.pstdev(values)
    return sd / mean


def select_primary(symbol: str, data: dict, registry: dict) -> tuple[str, dict]:
    """返回 (主方案 key, 选择过程详情)。"""
    sym_data = data["symbols"][symbol]
    variants = sym_data["variants"]
    reg = registry["symbols"][symbol]

    # 1. 族内平原度
    family_cv: dict[str, float] = {}
    family_members: dict[str, list[str]] = {}
    for fam in reg["families"]:
        keys = [v["key"] for v in fam["variants"] if v["key"] in variants]
        family_members[fam["key"]] = keys
        if len(keys) < 2:
            continue  # 单方案族不构成参数平原
        rets = [variants[k]["perf"]["total_return"] for k in keys]
        calm = [variants[k]["perf"]["calmar_ratio"] for k in keys]
        family_cv[fam["key"]] = (_cv(rets) + _cv(calm)) / 2

    if not family_cv:
        raise ValueError(f"{symbol} 无可评估的多方案族")

    # 2. 最稳定族
    stable_family = min(family_cv, key=lambda k: family_cv[k])
    candidates = family_members[stable_family]

    # 3. 两阶段：收益门槛 → 卡玛最高
    max_ret = max(variants[k]["perf"]["total_return"] for k in variants)
    floor = max_ret * RET_FLOOR_RATIO
    qualified = [k for k in candidates if variants[k]["perf"]["total_return"] >= floor]
    if not qualified:
        # 稳定族内无方案达门槛时，退而取族内收益最高者
        qualified = [max(candidates, key=lambda k: variants[k]["perf"]["total_return"])]
    primary = max(qualified, key=lambda k: variants[k]["perf"].get("calmar_ratio") or -9)

    return primary, {
        "family_cv": family_cv,
        "stable_family": stable_family,
        "family_members": family_members,
        "max_ret": max_ret,
        "floor": floor,
        "qualified": qualified,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="按参数平原法选主方案")
    parser.add_argument("--apply", action="store_true", help="写回注册表")
    args = parser.parse_args()

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    registry = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8")) or {}
    selections: dict[str, str] = {}
    for symbol in data["symbols"]:
        primary, detail = select_primary(symbol, data, registry)
        selections[symbol] = primary
        print(f"\n=== {symbol} ===")
        for fam, cv in sorted(detail["family_cv"].items(), key=lambda kv: kv[1]):
            print(f"  族 {fam:16s} 平原度CV {cv:.3f}")
        print(
            f"  最稳定族: {detail['stable_family']} "
            f"→ 成员 {detail['family_members'][detail['stable_family']]}"
        )
        print(f"  收益门槛 {detail['floor']:+.2%}（最高 {detail['max_ret']:+.2%} × 70%）")
        print(f"  达标 {detail['qualified']} → 主方案 {primary}")
        if args.apply:
            reg = registry["symbols"][symbol]
            for fam in reg["families"]:
                for v in fam["variants"]:
                    v["role"] = "primary" if v["key"] == primary else "sensitivity"
            reg["primary"] = primary

    if args.apply:
        header = """# 回测方案注册表（数据与报告的唯一方案来源）
#
# 结构：symbols.{标的}.{primary, report_variants, families} + 全局 benchmarks。
# 主方案选择：参数平原法（scripts/select_primary.py）——族内平原度最低者，
# 再按收益门槛（最高收益×70%）筛，最后取卡玛最高。见 docs/backtest_report.md。
# 每个标的有独立档位——绝对价格档位不可跨标的复用。
# 令牌不写入本文件。

"""
        REGISTRY_PATH.write_text(
            header + yaml.safe_dump(registry, allow_unicode=True, sort_keys=False, width=120),
            encoding="utf-8",
        )
        print(f"\n注册表已更新: {REGISTRY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
