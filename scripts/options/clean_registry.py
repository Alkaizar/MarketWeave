"""把注册表收敛为纯函数化方案：删除全部离散档位变体。

从 function_tuning_{symbol}.json 读取所有"平原合格"的函数族，
按函数类型生成 formula 变体：
  - 当前 primary 对应的函数 → role: primary（保留现有 note）
  - 其余平原函数 → role: peer（作为族内对照）

清理后每个标的只有一个 families（dynamic_floor），
report_variants = 全部函数变体。

用法：python scripts/options/clean_registry.py [--write]
默认只打印计划；--write 才写注册表。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
BT = PROJECT_ROOT / "outputs" / "backtest"
REGISTRY = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"
PARAM_KEYS = ("c", "b", "lambda", "alpha", "x0")


def _resolve_ref(sym: str, tuning: dict, old_registry: dict) -> float:
    """参考价来源优先级：调参证据 meta → 注册表现值 → 报错。

    不再硬编码 REF 表：新增标的只需注册表有参数或证据有 meta。
    """
    ref = tuning.get("meta", {}).get("formula_ref")
    if ref is not None:
        return ref
    # 全样本调参的历史证据无 meta.formula_ref，从注册表现值继承
    variants = old_registry["symbols"][sym]["families"][0]["variants"]
    for v in variants:
        r = v.get("params", {}).get("strategy.dynamic_floor.formula_ref")
        if r is not None:
            return r
    raise ValueError(f"{sym} 无参考价来源（证据 meta 与注册表均缺），无法生成")


def build_symbol(sym: str, registry: dict) -> dict:
    old = registry["symbols"][sym]
    primary = old["primary"]
    # 当前 primary 的函数类型
    old_variants = {v["key"]: v for f in old["families"] for v in f["variants"]}
    ptype = old_variants[primary]["params"]["strategy.dynamic_floor.formula_type"]

    tuning = json.loads((BT / f"function_tuning_{sym}.json").read_text(encoding="utf-8"))
    # 平原合格的函数（primary 的函数即便 CV 不过也保留——它是规范化优先的既定选择）
    kinds = [
        k for k, v in tuning["results"].items()
        if v.get("feasible") and (v.get("plateau") or k == ptype)
    ]
    if ptype not in kinds:
        kinds.insert(0, ptype)

    variants = []
    for kind in kinds:
        res = tuning["results"][kind]
        key = f"{kind}_{sym}"
        is_primary = kind == ptype
        params = {
            "strategy.dynamic_floor.enabled": True,
            "strategy.dynamic_floor.mode": "formula",
            "strategy.dynamic_floor.formula_type": kind,
            "strategy.dynamic_floor.formula_ref_source": (
                "median_tuning_window" if tuning.get("meta", {}).get("window", {}).get("start")
                else "median_full_sample"
            ),
            "strategy.dynamic_floor.formula_ref": _resolve_ref(sym, tuning, registry),
        }
        for pk in PARAM_KEYS:
            if pk in res["params"]:
                params[f"strategy.dynamic_floor.formula_{pk}"] = res["params"][pk]
        label = (
            old_variants[primary]["label"]
            if is_primary else f"{kind.capitalize()} 函数化拟合"
        )
        note = (
            f"函数化调参(tune_function.py)：新评分 {res['score']:.4f}，"
            f"年化 {res['perf']['annualized_return']:+.2%}、"
            f"回撤 {res['perf']['max_drawdown']:.2%}；"
            f"邻域CV {res['neighbor_cv']:.3f}"
            + ("，已通过平原检验" if res.get("plateau") else "，未过平原（规范化优先保留）")
        )
        variants.append({
            "key": key,
            "label": label,
            "role": "primary" if is_primary else "peer",
            "note": note,
            "params": params,
        })

    return {
        "primary": f"{ptype}_{sym}",
        "report_variants": [f"{ptype}_{sym}"] + [
            v["key"] for v in variants if v["key"] != f"{ptype}_{sym}"
        ],
        "families": [{
            "key": "dynamic_floor",
            "label": "动态保证金率（函数化）",
            "description": (
                "以连续函数按标的价格设定保证金占用率：x=现价/全样本中位数，"
                "函数单调递减（价高仓低），80% 保证金为硬顶。族内对照为不同函数形态。"
            ),
            "variants": variants,
        }],
        # 基准保留
        "benchmarks": old.get("benchmarks"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    # 从注册表读标的（新增标的只需在注册表加一项），不再硬编码
    new_symbols = {sym: build_symbol(sym, registry) for sym in registry["symbols"]}
    # 移除 None 的 benchmarks 键（避免写出 null）
    for s in new_symbols.values():
        if s.get("benchmarks") is None:
            s.pop("benchmarks", None)

    for sym, s in new_symbols.items():
        print(f"{sym}: primary={s['primary']} 变体={s['report_variants']}")

    if not args.write:
        print("\n（预览模式，未写入。加 --write 执行）")
        return

    registry["symbols"] = new_symbols
    # 更新头部注释的选主口径
    text = yaml.safe_dump(registry, allow_unicode=True, sort_keys=False, width=120)
    text = text.replace(
        "# 主方案选择（scripts/options/select_primary.py）：先用参数平原法（年化收益CV+卡玛CV）\n"
        "# 选平原度最低的族过滤孤峰，再在族内按绝对综合分取最高——\n"
        "# √[年化/(年化+5%) × 卡玛/(卡玛+1)]（几何平均），无归一化。"
        "见 docs/options/backtest_report.md。",
        "# 主方案选择（scripts/options/select_primary.py）：族内按绝对综合分取最高——\n"
        "# score = [年化/(年化+5%)] × exp(−(回撤/0.55)^2.5)，无归一化；\n"
        "# 函数方案优先于离散方案（离散已全面移除）。见 docs/options/backtest_report.md。",
    )
    REGISTRY.write_text(text, encoding="utf-8")
    print(f"\n注册表已写入: {REGISTRY}")


if __name__ == "__main__":
    main()
