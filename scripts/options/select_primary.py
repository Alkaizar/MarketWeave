"""按参数平原法过滤孤峰 + 绝对综合分选择各标的的主方案（primary）。

方法（2026-11-30 定稿，见 docs/options/backtest_report.md「主方案选择方法」）：
1. 族内平原度（2026-11-30 适配函数化）：
   - 族内若有 formula 方案 → 用 function_tuning_{symbol}.json 中该函数族的
     邻域 CV（直接证据，且只取平原检验通过的）
   - 否则 → 用注册表中年化收益与卡玛的方案间 CV 均值（代理指标）
   单方案族不构成平原；负均值 CV 视为无穷大。
2. 选最稳定族：平原度 CV 最小者——过滤孤峰族，防过拟合。
3. 族内绝对综合分（无归一化，2026-11-30 定稿）：
   g(r)  = max(0, r) / (max(0, r) + 0.05)    收益分，5% 为合格线
   h(dd) = exp(−(dd / 0.55)^2.5)             回撤分，Weibull 型
   score = g(r) × h(dd)                      乘法，无根号
   收益与回撤各进一次，消除旧卡玛公式"收益拿两票"的耦合；
   乘法让短板自动获高权重，两个函数都映射到 [0,1]，分数绝对可跨标的比较。

为何弃用旧卡玛公式 √[g(r)×f(c)]：c = r/|dd| 使收益出现两次（收益拿两票、
回撤一票），"回撤可以买"——实测回撤 −70% 方案仍拿 0.365 分 > 离散 0.288。
新公式与 scripts/options/tune_function.py 的 new_score() 严格一致。

为何弃用族内归一化：归一化是相对排名，样本变化导致老方案分数全变，
且全为烂方案时最优者仍得 1.0 分（虚假高分）。

注意：--apply 会覆盖注册表 primary；当前三标的已函数化（见注册表），
重新选主前须确认平原度判据对连续参数方案仍适用。

用法：python scripts/options/select_primary.py [--apply]  （--apply 才写注册表）
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
REGISTRY_PATH = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"
RET_REFERENCE = 0.05  # 合格年化收益：g(5%) = 0.5
DD_SCALE = 0.55       # 回撤特征尺度（Weibull）
DD_SHAPE = 2.5        # 回撤惩罚加速指数


def _ret(perf: dict) -> float:
    """年化收益；旧数据缺该字段时回退到累计收益。"""
    if "annualized_return" in perf:
        return perf["annualized_return"]
    return perf["total_return"]


def return_score(r: float) -> float:
    """年化收益 Hill 分：max(0,r)/(max(0,r)+5%)，负收益 0 分。"""
    pos = max(0.0, r)
    return pos / (pos + RET_REFERENCE) if pos + RET_REFERENCE else 0.0


def drawdown_score(dd: float) -> float:
    """回撤 Weibull 分：exp(−(dd/0.55)^2.5)。

    0~10% 回撤几乎不扣分（降 1.4%），40% 后加速重罚；
    与 tune_function.py 的 h(dd) 严格一致。
    """
    return math.exp(-((abs(dd) / DD_SCALE) ** DD_SHAPE))


def absolute_score(perf: dict) -> float:
    """绝对综合分（2026-11-30 定稿）：g(r) × h(dd)。

    收益与回撤各进一次，消除旧卡玛公式"收益拿两票"的耦合；
    乘法让任一项趋 0 时总分趋 0，无根号（单调变换无语义价值）。
    """
    g = return_score(_ret(perf))
    h = drawdown_score(perf.get("max_drawdown") or 0.0)
    return g * h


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

    # 函数化调参的邻域 CV（直接证据）：function_tuning_{symbol}.json 按函数族
    # 记录最优参数的 ±1 步长邻域 CV。选主时若某族含 formula 方案，
    # 用该方案的邻域 CV 作为族的平原度——比异质方案的集合 CV 更贴近
    # "参数微调是否稳定"这一判据本身。
    func_tuning_path = DATA_PATH.parent / f"function_tuning_{symbol}.json"
    func_cv: dict[str, float] = {}
    if func_tuning_path.exists():
        try:
            tuning = json.loads(func_tuning_path.read_text(encoding="utf-8"))
            for ftype, res in tuning.get("results", {}).items():
                if res.get("feasible") and res.get("plateau"):
                    func_cv[ftype] = res["neighbor_cv"]
        except (json.JSONDecodeError, KeyError, TypeError):
            pass

    # 注意：不再读 tuning_{symbol}.json 的旧 band 局部 CV——那是离散调参时期的
    # 证据，prototype 多为已被淘汰的旧方案（如 510300 的 dyn_300_boost），
    # 混入会误判。band 族一律用方案间 CV。

    # 1. 族内平原度：formula 方案用其函数族的邻域 CV；band 族用方案间 CV。
    family_cv: dict[str, float] = {}
    family_members: dict[str, list[str]] = {}
    family_cv_source: dict[str, str] = {}
    for fam in reg["families"]:
        keys = [v["key"] for v in fam["variants"] if v["key"] in variants]
        family_members[fam["key"]] = keys
        # 找出族内的 formula 方案（取第一个即可——当前每族最多一个）
        formula_cv = None
        for v in fam["variants"]:
            p = v.get("params", {})
            if p.get("strategy.dynamic_floor.mode") == "formula":
                ftype = p.get("strategy.dynamic_floor.formula_type")
                if ftype in func_cv:
                    formula_cv = func_cv[ftype]
                    break
        if formula_cv is not None:
            family_cv[fam["key"]] = formula_cv
            family_cv_source[fam["key"]] = f"函数邻域CV({ftype})"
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

    # 3. 函数化优先（2026-11-30 用户决策）：若最稳族内已有 formula 方案，
    #    只在这些连续函数方案中按分数选；离散档位方案降为对照。
    #    这是"规范化优先于样本内最高分"的制度化——510300 的离散方案
    #    新分 0.567 > logistic 0.536，但仍应选函数方案。
    variant_modes = {
        v["key"]: v.get("params", {}).get("strategy.dynamic_floor.mode", "band")
        for fam in reg["families"] for v in fam["variants"]
    }
    formula_keys = [k for k in candidates if variant_modes.get(k) == "formula"]
    if formula_keys:
        candidates = formula_keys

    # 4. 族内绝对综合分（新公式，无归一化）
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
        print("  绝对综合分: [年化/(年化+5%)] × exp(−(回撤/0.55)^2.5)")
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
# 主方案选择（scripts/options/select_primary.py）：先用参数平原法（年化收益CV+卡玛CV）
# 选平原度最低的族过滤孤峰，再在族内按绝对综合分取最高——
# [年化/(年化+5%)] × exp(−(回撤/0.55)^2.5)，无归一化。见 docs/options/backtest_report.md。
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
