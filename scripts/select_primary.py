"""按参数平原法过滤孤峰 + 绝对综合分选择各标的的主方案（primary）。

方法（2026-11-29 定稿，见 docs/backtest_report.md「主方案选择方法」）：
1. 族内平原度：用年化收益与卡玛的变异系数（CV）衡量参数邻域稳定性，
   CV 越小越平。单方案族不构成平原；负均值 CV 视为无穷大。
2. 选最稳定族：年化收益 CV 与卡玛 CV 的均值最小者——过滤孤峰族，防过拟合。
3. 族内绝对综合分（无归一化，两个 Hill 函数 + 几何平均，2026-11-29 用户定稿）：
   g(r) = max(0, r) / (max(0, r) + 0.05)   年化收益分，5% 为合格线
   f(c) = c / (c + 1)                      卡玛分，c=1（收益覆盖回撤）得 0.5
   score = √[ g(r) × f(c) ]                几何平均，短板自动获更高权重
   几何平均让卡玛低时自动偏向卡玛（边际权重可达收益的 4~5 倍），
   卡玛 >1 后收益变短板、自动偏向收益——连续无需分段。
   两个函数都映射到 [0,1]，无需按族内最高归一化——分数是绝对的、
   可跨标的/跨时间比较。任一项为负则总分 0。

为何弃用旧的族内归一化综合分：归一化是相对排名，样本变化导致老方案分数全变，
且全为烂方案时最优者仍得 1.0 分（虚假高分）。Hill 函数给出绝对分，
参考点（5% 年化 / 卡玛 1）有明确含义。

用法：python scripts/select_primary.py [--apply]  （--apply 才写注册表）
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "strategy_registry.yaml"
RET_REFERENCE = 0.05  # 合格年化收益：g(5%) = 0.5


def _ret(perf: dict) -> float:
    """年化收益；旧数据缺该字段时回退到累计收益。"""
    if "annualized_return" in perf:
        return perf["annualized_return"]
    return perf["total_return"]


def return_score(r: float) -> float:
    """年化收益 Hill 分：max(0,r)/(max(0,r)+5%)，负收益 0 分。"""
    pos = max(0.0, r)
    return pos / (pos + RET_REFERENCE) if pos + RET_REFERENCE else 0.0


def calmar_score(c: float) -> float:
    """卡玛 Hill 分：c/(c+1)，c=1 得 0.5，1 以上边际递减。"""
    pos = max(0.0, c)
    return pos / (pos + 1.0)


def absolute_score(perf: dict) -> float:
    """绝对综合分：收益分与卡玛分的几何平均 √[g(r)×f(c)]。

    几何平均让短板获得更高边际权重：卡玛低时自动偏向卡玛，
    卡玛高（>1）时收益变成短板、自动偏向收益——连续无需分段。
    """
    g = return_score(_ret(perf))
    f = calmar_score(perf.get("calmar_ratio") or 0.0)
    return math.sqrt(g * f) if g > 0 and f > 0 else 0.0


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

    # 调参局部 CV（直接证据）：tuning_{symbol}.json 里推荐点的十字邻域 CV。
    # 注册表方案间 CV 是代理指标——注册表混有异质设计对照（底档20%/24%/等差…），
    # 新方案大幅改进会把 CV 拉高，误判族"不平"。有调参证据时优先用直接证据。
    tuning_path = DATA_PATH.parent / f"tuning_{symbol}.json"
    tuning_evidence: dict = {}
    if tuning_path.exists():
        try:
            tuning = json.loads(tuning_path.read_text(encoding="utf-8"))
            if tuning.get("meta", {}).get("symbol") == symbol:
                rec = tuning.get("recommended")
                if rec and tuning.get("meta", {}).get("family"):
                    tuning_evidence[tuning["meta"]["family"]] = {
                        "cv": rec["neighbor_cv"],
                        "scale": rec["scale"],
                        "offset": rec["offset"],
                    }
        except (json.JSONDecodeError, KeyError, TypeError):
            pass

    # 1. 族内平原度：有调参直接证据用局部 CV，否则退回方案间 CV
    family_cv: dict[str, float] = {}
    family_members: dict[str, list[str]] = {}
    family_cv_source: dict[str, str] = {}
    for fam in reg["families"]:
        keys = [v["key"] for v in fam["variants"] if v["key"] in variants]
        family_members[fam["key"]] = keys
        if fam["key"] in tuning_evidence:
            family_cv[fam["key"]] = tuning_evidence[fam["key"]]["cv"]
            family_cv_source[fam["key"]] = "调参局部CV"
            continue
        if len(keys) < 2:
            continue  # 单方案族不构成参数平原
        rets = [_ret(variants[k]["perf"]) for k in keys]
        calm = [variants[k]["perf"]["calmar_ratio"] for k in keys]
        family_cv[fam["key"]] = (_cv(rets) + _cv(calm)) / 2
        family_cv_source[fam["key"]] = "方案间CV(代理)"

    if not family_cv:
        raise ValueError(f"{symbol} 无可评估的多方案族")

    # 2. 最稳定族
    stable_family = min(family_cv, key=lambda k: family_cv[k])
    candidates = family_members[stable_family]

    # 3. 族内绝对综合分（Hill 函数，无归一化）
    scores = {k: absolute_score(variants[k]["perf"]) for k in candidates}
    primary = max(scores, key=lambda k: scores[k])

    return primary, {
        "family_cv": family_cv,
        "family_cv_source": family_cv_source,
        "stable_family": stable_family,
        "family_members": family_members,
        "scores": scores,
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
            src = detail.get("family_cv_source", {}).get(fam, "方案间CV(代理)")
            print(f"  族 {fam:16s} 平原度CV {cv:.3f} [{src}]")
        print(
            f"  最稳定族: {detail['stable_family']} "
            f"→ 成员 {detail['family_members'][detail['stable_family']]}"
        )
        print("  绝对综合分: √[年化/(年化+5%) × 卡玛/(卡玛+1)]（几何平均）")
        for key, sc in sorted(detail["scores"].items(), key=lambda kv: -kv[1]):
            perf = data["symbols"][symbol]["variants"][key]["perf"]
            print(
                f"    {key:24s} 年化 {_ret(perf):+7.2%} "
                f"卡玛 {(perf.get('calmar_ratio') or -9):6.3f} → 综合分 {sc:6.3f}"
            )
        print(f"  → 主方案 {primary}")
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
# 主方案选择（scripts/select_primary.py）：先用参数平原法（年化收益CV+卡玛CV）
# 选平原度最低的族过滤孤峰，再在族内按绝对综合分取最高——
# √[年化/(年化+5%) × 卡玛/(卡玛+1)]（几何平均），无归一化。见 docs/backtest_report.md。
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
