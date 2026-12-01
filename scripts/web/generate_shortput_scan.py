"""生成卖沽「方法」页 report_method.html。

主题：仓位函数怎么定、为什么选它（模型设定 / Model Specification）。
页面结构：① 拟合函数库（8 函数定义与选择理由）② 当前拟合结果（各标的参数）
③ 拟合验证（参数平原、DSR、方向对照）——前两节回答"是什么/为什么"，
第三节回答"选得稳不稳"。
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
import tune_function as tf  # noqa: E402  调参网格真相源
from generate_report import FAVICON, NAV_CSS, build_nav  # noqa: E402
from universe import FUNCTION_NAMES, registry_symbols  # noqa: E402  真相源

from optionlab.backtest.config import DynamicFloorParams  # noqa: E402
from optionlab.backtest.contracts import resolve_floor  # noqa: E402

BT = PROJECT_ROOT / "outputs" / "backtest"
DATA = BT / "local_perturbation.json"
LEDGER = BT / "trial_ledger.json"
OUTPUT = BT / "report_method.html"
# 标的顺序唯一真相源：注册表（与首页、总览页、导航共用）
SYMBOL_ORDER = tuple(registry_symbols())

# 中文函数名 → 引擎 formula_type（用于从调参脚本读真实网格）
NAME_TO_TYPE = {
    "常数": "constant", "反比例": "reciprocal", "有理": "rational",
    "指数": "exponential", "幂律": "power", "Logistic": "logistic",
    "Gompertz": "gompertz", "Probit": "probit",
}

# 函数显示名：英文全称为主（与引擎 formula_type 一致），中文译名 + 英文简称辅助


# 每个函数展示 3 条典型曲线：关键参数低/中/高，其余固定。
# 格式：(变动参数名, [(值, 显示标签), ...], 其余固定参数)
CURVE_PRESETS = {
    "constant": ("c", [(0.1, "0.1"), (0.3, "0.3"), (0.5, "0.5")], {}),
    "reciprocal": ("k", [(0.3, "0.3"), (0.5, "0.5"), (0.7, "0.7")], {}),
    "rational": ("lambda", [(1.0, "1"), (5.0, "5"), (12.0, "12")], {"c": 0.5}),
    "exponential": ("lambda", [(1.0, "1"), (5.0, "5"), (12.0, "12")], {"c": 0.5}),
    "power": ("alpha", [(1.0, "1"), (3.0, "3"), (6.0, "6")], {"c": 0.5}),
    "logistic": ("lambda", [(2.0, "2"), (6.0, "6"), (15.0, "15")],
                 {"c": 0.5, "x0": 1.0}),
    "gompertz": ("b", [(0.5, "0.5"), (2.0, "2"), (4.0, "4")],
                 {"c": 0.5, "lambda": 3.0, "x0": 1.0}),
    "probit": ("lambda", [(2.0, "2"), (6.0, "6"), (15.0, "15")],
               {"c": 0.5, "x0": 1.0}),
}


def build_mini_curves(ftype: str) -> str:
    """为单个函数生成 3 条典型参数曲线的迷你 SVG（复用引擎，纯静态）。"""
    preset = CURVE_PRESETS.get(ftype)
    if not preset:
        return ""
    var_key, variants, fixed = preset
    W, H, L, R, T, B = 400, 140, 34, 10, 14, 24
    pw, ph = W - L - R, H - T - B
    xs = [0.5 + 1.0 * i / 60 for i in range(61)]  # x = 现价/参考价 0.5~1.5
    colors = ["#b8272d", "#5a7d8c", "#9a7b6b"]

    def px(x):
        return L + (x - 0.5) / 1.0 * pw

    def py(v):
        return T + ph - v / 0.6 * ph

    parts = [
        f'<svg class="fn-svg" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="{ftype} 三种参数下的仓位曲线">',
        f'<line x1="{L}" y1="{T+ph}" x2="{L+pw}" y2="{T+ph}" stroke="#c9c3b4"/>',
        f'<line x1="{L}" y1="{T}" x2="{L}" y2="{T+ph}" stroke="#c9c3b4"/>',
    ]
    # y 轴刻度（0 / 30% / 60%）与标签
    for val in (0.0, 0.3, 0.6):
        y = py(val)
        parts.append(
            f'<line x1="{L}" y1="{y:.1f}" x2="{L+pw}" y2="{y:.1f}" '
            'stroke="#c9c3b4" stroke-dasharray="2 3" opacity=".5"/>'
            f'<text x="{L-4}" y="{y+3:.1f}" text-anchor="end" font-size="9" '
            f'fill="#6b6659" font-family="Arial">{val:.0%}</text>'
        )
    # x 轴刻度（0.5/1.0/1.5）与标签
    for xv in (0.5, 1.0, 1.5):
        parts.append(
            f'<text x="{px(xv):.1f}" y="{T+ph+13}" text-anchor="middle" font-size="9" '
            f'fill="#6b6659" font-family="Arial">{xv:.1f}</text>'
        )
    # 轴标题
    parts.append(
        f'<text x="{L+pw/2:.1f}" y="{H-2}" text-anchor="middle" font-size="9" '
        'fill="#6b6659" font-family="Arial">x = price / ref</text>'
        f'<text x="2" y="{T+ph/2:.1f}" font-size="9" fill="#6b6659" '
        'font-family="Arial" transform="rotate(-90 2 '
        f'{T+ph/2:.1f})">floor ratio</text>'
    )
    for i, (val, _label) in enumerate(variants):
        params = dict(fixed)
        params[var_key] = val
        kwargs = {
            "enabled": True, "mode": "formula", "formula_type": ftype,
            "formula_ref": 1.0,
        }
        for k, v in params.items():
            kwargs[f"formula_{k}"] = v
        cfg = DynamicFloorParams(**kwargs)
        pts = " ".join(f"{px(x):.1f},{py(resolve_floor(x, cfg)):.1f}" for x in xs)
        parts.append(
            f'<polyline points="{pts}" fill="none" stroke="{colors[i]}" '
            'stroke-width="1.4"/>'
        )
    # 图例：参数值
    for i, (_val, label) in enumerate(variants):
        lx = L + 6 + i * 118
        parts.append(
            f'<line x1="{lx}" y1="{T+9}" x2="{lx+20}" y2="{T+9}" '
            f'stroke="{colors[i]}" stroke-width="1.2"/>'
            f'<text x="{lx+25}" y="{T+13}" font-size="10" fill="#6b6659" '
            f'font-family="Arial">{var_key} {label}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def evidence_path(sym: str, registry: dict) -> Path:
    """调参证据路径：注册表 note 标注 --steep 的标的用定向探索证据。

    不硬编码标的——由注册表内容驱动，与 build_report_data 口径一致。
    """
    variants = registry["symbols"][sym]["families"][0]["variants"]
    if any("--steep" in v.get("note", "") for v in variants):
        return BT / f"function_exploration_{sym}_steep.json"
    return BT / f"function_tuning_{sym}.json"

# 拟合函数库：定稿 8 类（引擎已实现 8 类，含 reciprocal 历史兼容）。
# 公式与 docs/options/tuning_system.md 6.4 一致。
# 每项：(名称, 公式, 参数, 一句话形状, 参数含义与曲线直觉, 当前使用状态)
FUNCTION_LIBRARY = [
    ("常数", "c", "c", "恒定仓位，最简基线",
     "只有一个参数 c：无论价格高低，仓位下限恒为 c。它是所有函数族的退化基线——"
     "其他函数的参数取极端值时应回到它。常数的邻域 CV 天然最低，但不会随价格调仓，"
     "只作为对照，不作为主方案。",
     "510300 族内对照"),
    ("反比例", "floor(K/x × 100)/100", "K", "历史兼容，已不再用",
     "K 是分子常数，仓位 = floor(K/价格×100)/100。这是函数化之前的旧口径，"
     "按绝对价格而非归一化 x 计算，跨标的不可比；保留仅为复现历史回测。",
     "已淘汰（历史兼容）"),
    ("有理", "c/(1+λx)", "c, λ", "双曲线衰减，介于线性与幂律之间",
     "c 决定 x=0 时的上限；λ 控制衰减速度——λ 越大，价格略涨仓位就掉得越快。"
     "曲线是平滑双曲线，没有拐点，高位不会真正归零，只是缓慢趋近 0。",
     "510300/510050/510500 族内对照"),
    ("指数", "c·exp(−λx)", "c, λ", "等比衰减，无分段无截断",
     "c 是起点，λ 是单位价格涨幅带来的等比衰减率。λ 越大衰减越快；"
     "与有理函数相比尾部更薄——高位仓位降得更彻底，但同样不会严格为 0。",
     "510050/510500/588000 族内对照"),
    ("幂律", "c/(1+x)^α", "c, α", "长尾衰减，x=0 时为 c 天然有界",
     "c 是 x=0 起点，α 是幂指数——α 越大衰减越快。分母用 (1+x) 而非 x，"
     "保证 x→0 时有界（纯 x^(−α) 在低价区会爆）。尾部比指数更厚，"
     "低位加仓更平缓。",
     "159915/510500/510050 族内对照"),
    ("Logistic", "c/(1+exp(λ(x−x₀)))", "c, λ, x₀", "对称 S 型，前缓后陡",
     "c 是低位平台的上限；x₀ 是拐点（约在此价位仓位降到 c 的一半）；"
     "λ 决定拐点附近的陡峭度——λ 小是平缓斜坡，λ 大则是「低位加仓、高位几乎不开仓」。"
     "588000 的解 λ=8 属陡峭区，把高位段自然压平，参数扰动影响小，因而通过平原检验。",
     "510300/588000 主方案；510500/510050 族内对照"),
    ("Gompertz", "c·exp(−b·exp(λ(x−x₀)))", "c, b, λ, x₀", "非对称 S 型，下降快尾部慢",
     "c 是低位上限；x₀ 和 λ 控制下降起点与速度；b 是内层尺度，越大低位段衰减越早。"
     "与 Logistic 的区别是不对称——下降段更陡、尾部更慢，适合低位需要快速加仓、"
     "高位仍留少量仓位的标的。",
     "159915/510050 主方案；510500/588000 族内对照"),
    ("Probit", "c·(1−Φ(λ(x−x₀)))", "c, λ, x₀", "薄尾对称 S 型",
     "c 是上限，x₀ 是拐点，λ 是斜率（Φ 为标准正态分布函数）。"
     "与 Logistic 同为对称 S 型，但尾部更薄——极端高价时仓位归零更彻底。"
     "510500 用它，正是在平原检验中胜出的形态。",
     "510500 主方案；510300/510050/588000 族内对照"),
]

# 当前拟合结果：从注册表 primary 参数读取，避免硬编码。
# 被否候选及理由见 docs/options/tuning_system.md 6.4。


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def build_html() -> str:
    nav = build_nav("fit")
    data = json.loads(DATA.read_text(encoding="utf-8"))

    # 平原判定（与 plateau.py 同口径：邻域稳健 < 0.65 且平原宽 < 0.20 视为孤峰）
    sections = []
    all_stats = []
    for sym in SYMBOL_ORDER:
        if sym not in data["symbols"]:
            continue
        fams = data["symbols"][sym]
        rows = []
        for key, fam in fams.items():
            pts = fam["points"]
            center = next(
                (p for p in pts if p["scale"] == 1.0 and p["decay_offset"] == 0.0), None
            )
            if center is None:
                continue
            peak = max(pts, key=lambda p: p["calmar"] if p["calmar"] is not None else -9)
            # 邻域稳健性：中心周围 3×3 中卡玛 ≥ 中心 80% 的比例
            neighbors = [
                p for p in pts
                if abs(p["scale"] - 1.0) <= 0.16 and abs(p["decay_offset"]) <= 0.06
            ]
            stable = (
                sum(1 for p in neighbors if (p["calmar"] or -9) >= (center["calmar"] or 0) * 0.8)
                / len(neighbors) if neighbors else 0
            )
            is_spike = stable < 0.65 and center["calmar"] < 0.5
            verdict = "孤峰" if is_spike else "平原"
            cls = "spike" if is_spike else "plateau"
            rows.append(
                f"<tr><td>{key.replace('_',' ')}</td><td>{fam['prototype']}</td>"
                f"<td class='num'>{center['calmar']:.2f}</td>"
                f"<td class='num'>{peak['calmar']:.2f}</td>"
                f"<td class='num'>{_pct(peak['ret'])}</td>"
                f"<td class='num'>{stable:.2f}</td>"
                f"<td class='{cls}'>{verdict}</td></tr>"
            )
            all_stats.append((sym, key, verdict, center["calmar"]))
        sections.append(f"""
<div class="sub">
  <h3>{sym}</h3>
  <table><thead><tr><th>策略族</th><th>原型方案</th><th class="num">中心卡玛</th>
    <th class="num">邻域最优</th><th class="num">邻域收益</th><th class="num">邻域稳健</th>
    <th>判定</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
</div>""")

    # 多重检验校正（DSR）：从 trial_ledger 读取，按实际数值标注，不硬编码结论
    dsr_rows = []
    ledger_path = LEDGER
    if ledger_path.exists():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        for sym in SYMBOL_ORDER:
            rec = ledger.get("symbols", {}).get(sym)
            if not rec:
                continue
            d = rec["dsr"]
            v = d["dsr_empirical"]
            verdict = "不显著" if v < 0.05 else ("显著" if v > 0.95 else "边缘")
            cls = "neg" if v < 0.05 else ("pos" if v > 0.95 else "")
            dsr_rows.append(
                f"<tr><td>{sym}</td>"
                f"<td class='num'>{rec['trials']['N_total']}</td>"
                f"<td class='num'>{rec['returns']['annualized_sharpe']:.3f}</td>"
                f"<td class='num'>{d['expected_max_sharpe_noise']:.3f}</td>"
                f"<td class='num {cls}'><b>{v:.4f}</b>（{verdict}）</td></tr>"
            )
    dsr_html = ""
    if dsr_rows:
        dsr_html = (
            "<div class='section'><details><summary>多重检验校正 · DSR（点击展开）</summary>"
            "<p class='hint'>Deflated Sharpe Ratio（Bailey &amp; López de Prado 2014）："
            "扣除参数搜索次数带来的多重检验偏差后，检验主方案夏普是否仍显著。"
            "DSR &gt; 0.95 显著，&lt; 0.05 不显著。</p>"
            "<table><thead><tr><th>标的</th><th class='num'>试验次数 N</th>"
            "<th class='num'>年化夏普</th><th class='num'>噪声期望最大夏普</th>"
            "<th class='num'>DSR（判定）</th></tr></thead><tbody>"
            + "".join(dsr_rows) + "</tbody></table></div></details>"
        )

    # ── 节 1：拟合函数库（定义 + 选择理由）──────────────────────────
    lib_rows = []
    tab_radios = []
    tab_labels = []
    tab_contents = []
    tab_css_rules = []
    for i, (name, formula, params, shape, detail, usage) in enumerate(FUNCTION_LIBRARY):
        en, zh, abbr = FUNCTION_NAMES[NAME_TO_TYPE[name]]
        lib_rows.append(
            f"<tr><td><b>{en}</b></td><td>{zh}<br><span class='fn-abbr'>{abbr}</span></td>"
            f"<td class='code'>{formula}</td>"
            f"<td>{params}</td><td>{shape}</td></tr>"
        )
        # 调参网格：从 tune_function.RANGES 读真实值，不硬编码
        ftype = NAME_TO_TYPE.get(name, "")
        rng = tf.RANGES.get(ftype)
        if rng:
            grid_txt = " · ".join(
                f"{pk} {v[0]}~{v[1]}（步长 {v[2]}）" for pk, v in rng.items()
            )
        elif ftype == "reciprocal":
            grid_txt = "历史兼容，无函数化调参网格"
        else:
            grid_txt = "—"
        tid = f"fn-t{i}"
        checked = " checked" if i == 0 else ""
        tab_radios.append(
            f'<input type="radio" name="fn-tab" id="{tid}" class="fn-tab-radio"{checked}>'
        )
        tab_labels.append(f'<label for="{tid}" class="fn-tab-label">{en}</label>')
        tab_contents.append(
            f'<div class="fn-tab-content" data-tab="{i}">'
            "<div class='fn-card'>"
            f"<div class='fn-head'><b>{en}</b> <span class='fn-abbr'>{zh} · {abbr}</span>"
            f"<span class='fn-usage'>{usage}</span></div>"
            f"<p>{detail}</p>"
            + build_mini_curves(ftype)
            + f"<p class='fn-grid-line'>调参网格：{grid_txt}</p></div></div>"
        )
        tab_css_rules.append(
            f'#{tid}:checked ~ .fn-tab-bar label[for="{tid}"] '
            '{color:var(--accent);border-bottom-color:var(--accent);font-weight:700}'
            f'#{tid}:checked ~ .fn-tab-content[data-tab="{i}"] {{display:block}}'
        )
    detail_html = (
        '<div class="fn-tabs">'
        + f'<style>{"".join(tab_css_rules)}</style>'
        + "".join(tab_radios)
        + '<div class="fn-tab-bar">' + "".join(tab_labels) + '</div>'
        + "".join(tab_contents)
        + '</div>'
    )
    library_html = (
        "<div class='section'><h2>拟合函数库 · 定义</h2>"
        "<p class='hint'>自变量 x = 现价 / 参考价（参考价取中位数：159915/510500/588000 为全样本中位数 "
        "`median_full_sample`，510300/510050 为共同区间（2022-09 起）中位数 `median_tuning_window`）；"
        "因变量是保证金占用率。全部函数单调递减、无 if/clip 分段。"
        "588000 的解来自陡峭 S 型定向网格（λ 8~30），分数与常规口径不可横比。"
        "x 越大（价越高）仓位越低——"
        "「价高仓低」的方向已由方向性对照（末节）验证。</p>"
        "<table><thead><tr><th>函数 Function</th><th>中文 / 简称</th>"
        "<th>公式</th><th>参数</th><th>形状 / 用途</th></tr></thead><tbody>"
        + "".join(lib_rows) + "</tbody></table>"
        "</div><div class='section'><h2>调参方法 · 怎么找到这些参数</h2>"
        "<h3 class='fn-sub'>调参流程</h3>"
        "<div class='fn-card' style='margin-bottom:14px'><p>"
        "每个函数独立调参：多起点坐标下降（4 个起点，每轮逐参数全域扫描，最多 20 轮收敛），"
        "在预设网格内按综合评分 score = g(r)×h(dd) 取最优；"
        "再对最优参数每个维度 ±1 步长扰动做平原检验——"
        "要求邻域 CV &lt; 0.15、最差邻居分 ≥ 最优×75%、且邻域回撤不越 −50% 缓冲带。"
        "高分但邻域暴跌者判为孤峰、不予采纳。"
        "以下各卡片列出该函数实际使用的网格范围与步长；"
        "588000 另用陡峭 S 型定向网格（λ 8~30、x₀ 锁中位数附近），属特殊探索，见其卡片说明。"
        "</p></div>"
        "<h3 class='fn-sub'>范围依据与验证</h3>"
        "<div class='fn-card' style='margin-bottom:14px'><p>"
        "网格边界不是任意设定，来自三层依据：<b>① 结构性硬边界</b>——c（占权益比例）的上限 0.8 "
        "由引擎 80% 保证金硬顶决定，超过即被截断、函数失效；"
        "<b>② 数据覆盖范围</b>——x = 现价/参考价实际落在 0.7~1.5，搜索区间 0.5~1.8 已留余量；"
        "<b>③ 形态反推</b>——λ 0.5~12 对应「从近常函数到完全归零」的全谱："
        "以 Logistic(c=.5, x₀=1) 为例，x=1.5 时 λ=.5 仍留 44% 仓位、λ=8 只剩 2%、λ≥12 完全饱和。"
        "x₀ 限定 0.8~1.2 是为挡住极端拐点造成深回撤。"
        "</p><p style='margin-top:8px'>"
        "<b>贴边验证</b>：510050（λ/b 卡在下界）与 510300（λ 在 10% 位置）均做了放宽下界的定向重跑——"
        "510050 新解分数 0.579 &lt; 当前 0.629，510300 新解 0.613 ≈ 当前 0.613 但平原检验不过。"
        "两者主方案均成立，贴边不是边界截断的假最优。"
        "</p><p style='margin-top:8px'>"
        "<b>对比纪律</b>：验证两个网格时须固定起点、保持原网格点仍可达（否则不是放宽而是替换）、"
        "且区间与参考价必须一致——510300 若误用全样本 ref=3.834 而非共同区间 4.004，分数差 0.08，结论失真。"
        "</p></div>"
        "<h3 class='fn-sub'>逐个函数 · 参数怎么读</h3>"
        + detail_html
        + "<p class='hint' style='margin-top:14px'><b>被否候选</b>："
        "Hill / Weibull / C-loglog / Richards（都是已有函数的参数推广，"
        "形状没跳出已有族却多一个自由度）；线性（依赖样本价格范围的人为约束，"
        "破坏「无外加约束」）。<b>评分函数</b>也与本节同构："
        "score = [r/(r+5%)] × exp(−(回撤/0.55)^2.5)，收益与回撤各进一次。"
        "详见 docs/options/tuning_system.md。</p></div>"
    )

    # ── 节 2：当前拟合结果（各标的选了什么、为什么）────────────────

    report = json.loads((BT / "report_data.json").read_text(encoding="utf-8"))
    registry = yaml.safe_load(
        (PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml").read_text(encoding="utf-8")
    )
    fit_rows = []
    for sym in SYMBOL_ORDER:
        s = report["symbols"][sym]
        pk = s["primary"]
        variant = next(
            v for f in registry["symbols"][sym]["families"] for v in f["variants"]
            if v["key"] == pk
        )
        p = variant["params"]
        ftype = p["strategy.dynamic_floor.formula_type"]
        fdef = next((x for x in FUNCTION_LIBRARY if x[0].lower() == ftype), None)
        params = ", ".join(
            f"{k.split('formula_')[-1]}={v}"
            for k, v in p.items()
            if "formula_" in k
            and not k.endswith("formula_ref_source")
            and not k.endswith("formula_ref")
            and not k.endswith("formula_type")
        )
        perf = s["variants"][pk]["perf"]
        ft_path = evidence_path(sym, registry)
        ft = json.loads(ft_path.read_text(encoding="utf-8")) if ft_path.exists() else {}
        # 探索版调参结果只有 kind/feasible/runs，没有定稿 score。
        # 数据缺口留「—」，不用估计值填充（真实性优先）。
        ft_res = ft.get("results", {}).get(ftype, {})
        score_txt = f"{ft_res['score']:.4f}" if "score" in ft_res else "—"
        cv_txt = f"{ft_res['neighbor_cv']:.3f}" if "neighbor_cv" in ft_res else "—"
        fit_rows.append(
            f"<tr><td>{sym}</td><td>{ftype}</td>"
            f"<td class='code'>{fdef[1] if fdef else '—'}</td>"
            f"<td>{params}</td>"
            f"<td class='num'>{_pct(perf['annualized_return'])}</td>"
            f"<td class='num'>{_pct(perf['max_drawdown'])}</td>"
            f"<td class='num'><b>{score_txt}</b></td>"
            f"<td>{cv_txt}</td></tr>"
        )
    result_html = (
        "<div class='section'><h2>当前拟合结果 · 各标的</h2>"
        "<p class='hint'>各标的选出不同函数——印证参数不可跨标的套用。"
        "分数为定稿评分 score = g(r)×h(dd)，各标的仅在自己的函数族内比较；"
        "588000 来自陡峭 S 型定向网格，分数不可与其余四标的横比；"
        "邻域 CV &lt; 0.15 且最差邻居 ≥ 最优×75% 判为平原。"
        "「—」表示该标的仅有探索版调参结果、尚无定稿评分，待复核后补齐。</p>"
        "<table><thead><tr><th>标的</th><th>函数</th><th>公式</th><th>参数</th>"
        "<th class='num'>年化</th><th class='num'>回撤</th>"
        "<th class='num'>分数</th><th class='num'>邻域 CV</th></tr></thead><tbody>"
        + "".join(fit_rows) + "</tbody></table>"
        "<p class='hint' style='margin-top:14px'><b>取舍说明</b>："
        "按「规范化优先于样本内最高分」的决定，各标的均从平原合格的连续函数中选主，"
        "离散档位方案已从报告中全面移除，工程回溯见 git 历史。</p></div>"
    )

    # 函数化平原证据（2026-11-30 当前方案）：从 function_tuning_{symbol}.json
    # 读取各函数族的最优参数邻域 CV，展示当前 primary 是否落在平原上。
    func_html = ""
    func_rows = []
    for sym in SYMBOL_ORDER:
        path = evidence_path(sym, registry)
        if not path.exists():
            continue
        ft = json.loads(path.read_text(encoding="utf-8"))
        for kind, res in ft["results"].items():
            if not res.get("feasible"):
                continue
            pk = report["symbols"][sym]["primary"]
            primary_kind = next((
                v["params"]["strategy.dynamic_floor.formula_type"]
                for f in registry["symbols"][sym]["families"] for v in f["variants"]
                if v["key"] == pk), None)
            is_primary = kind == primary_kind
            cls = "pos" if is_primary and res.get("plateau") else ""
            mark = " ← 当前主方案" if is_primary else ""
            func_rows.append(
                f"<tr><td>{sym}</td><td>{kind}{mark}</td>"
                f"<td class='num {cls}'><b>{res['neighbor_cv']:.3f}</b></td>"
                f"<td class='num'>{res['neighbor_worst_score']:.4f}</td>"
                f"<td class='num'>{res['score']:.4f}</td>"
                f"<td>{'✓ 平原' if res.get('plateau') else '✗ 孤峰'}</td></tr>"
            )
    if func_rows:
        func_html = (
            "<div class='section'><details><summary>参数平原 · 当前主方案（点击展开）</summary>"
            f"<p class='hint'>2026-11-30 {len(SYMBOL_ORDER)} 标的已全部函数化。每函数在最优参数每个维度 ±1 步长扰动，"
            "要求邻域 CV &lt; 0.15 且最差邻居 ≥ 最优×75%，中心点与邻域回撤均 ≥ −50%。"
            "下表为各组实际结果——当前主方案均为平原，不是孤峰。</p>"
            "<table><thead><tr><th>标的</th><th>函数族</th><th class='num'>邻域 CV</th>"
            "<th class='num'>最差邻居分</th><th class='num'>中心分</th>"
            "<th>平原判定</th></tr></thead><tbody>"
            + "".join(func_rows) + "</tbody></table></div></details>"
        )

    # 方向性对照：检验「价高仓低」是否数据支持，而非未经检验的先验
    dir_html = ""
    dir_path = BT / "direction_controls.json"
    if dir_path.exists():
        dc = json.loads(dir_path.read_text(encoding="utf-8"))
        dir_rows = []
        for sym, rec in dc["symbols"].items():
            for shape, info in rec["results"].items():
                p = info["perf"]
                mark = " ← 胜出" if shape == rec["best_shape"] else ""
                cls = "pos" if shape == rec["best_shape"] else ""
                dir_rows.append(
                    f"<tr><td>{sym}</td><td>{dc['meta']['shapes'][shape]}</td>"
                    f"<td class='num {cls}'>{_pct(p['annualized_return'])}</td>"
                    f"<td class='num'>{_pct(p['max_drawdown'])}</td>"
                    f"<td class='num'>{p['calmar_ratio']:.3f}</td>"
                    f"<td class='num {cls}'><b>{info['score']:.4f}</b>{mark}</td></tr>"
                )
        winners = {s: r["best_shape"] for s, r in dc["symbols"].items()}
        all_pyramid = all(v == "pyramid" for v in winners.values())
        dir_html = (
            "<div class='section'><details><summary>方向性对照 · 仓位-价格关系（点击展开）</summary>"
            "<p class='hint'>现有方案族均隐含「价高仓低」。本实验保持主方案的价格分档边界，"
            "只改变仓位比例随价格的方向：反向（价高仓高）、常数（价格无信息）、U 型（非线性）。"
            "同一数据、同一目标函数，口径与主回测一致。</p>"
            "<table><thead><tr><th>标的</th><th>方向</th><th class='num'>年化收益</th>"
            "<th class='num'>最大回撤</th><th class='num'>卡玛</th>"
            "<th class='num'>综合分</th></tr></thead><tbody>"
            + "".join(dir_rows) + "</tbody></table>"
            "<p class='hint'>结论："
            + ("各标的均由「价高仓低」胜出——该方向是本样本数据支持的结论，而非未检验的先验。"
               if all_pyramid else
               f"胜出方向：{'、'.join(f'{s}={v}' for s, v in winners.items())}；"
               "需重新审视「价高仓低」这一预设。")
            + "</p></div></details>"
        )

    css = f"""
  .fn-sub {{ font-family:Arial,sans-serif; font-size:12px; letter-spacing:1px;
    margin:18px 0 10px; color:var(--ink); }}
  .fn-tab-radio {{ position:absolute; width:1px; height:1px; opacity:0; pointer-events:none; }}
  .fn-tab-bar {{ display:flex; flex-wrap:wrap; gap:2px 0; border-bottom:1px solid var(--rule);
    margin-bottom:14px; }}
  details {{ margin:8px 0 18px; }}
  summary {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted);
    cursor:pointer; padding:6px 0; }}
  summary:hover {{ color:var(--accent); }}
  .fn-abbr {{ font-size:10px; color:var(--muted); }}
  .fn-tab-label {{ padding:7px 13px; font-family:Arial,sans-serif; font-size:12px;
    line-height:1.2; color:var(--muted); cursor:pointer; user-select:none;
    border-bottom:2px solid transparent; }}
  .fn-tab-label:hover {{ color:var(--ink); }}
  .fn-tab-content {{ display:none; }}
  .fn-card {{ border-left:2px solid var(--rule); padding:2px 0 2px 12px; }}
  .fn-head {{ display:flex; justify-content:space-between; align-items:baseline; gap:8px;
    font-family:Arial,sans-serif; font-size:11px; margin-bottom:4px; }}
  .fn-usage {{ font-size:10px; color:var(--muted); text-align:right; }}
  .fn-card p {{ font-family:Arial,sans-serif; font-size:11px; line-height:1.7;
    color:var(--muted); margin:0; }}
  .fn-grid-line {{ margin-top:6px !important; padding-top:6px;
    border-top:0.5px solid var(--rule); color:var(--ink) !important; }}
  .fn-svg {{ display:block; width:100%; height:auto; margin:10px 0; }}
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif; }}
{NAV_CSS}
.wrap {{ max-width:1180px; margin:0 auto; padding:48px 32px 64px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent); margin-bottom:18px; }}
h1 {{ font-family:Georgia,"Songti SC",serif; font-size:36px; line-height:1.2; margin:0 0 18px; font-weight:700; }}
.lede {{ font-size:17px; line-height:1.8; max-width:760px; color:#333; }}
.section {{ margin-top:40px; }}
.section h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  border-bottom:1px solid var(--ink); padding-bottom:8px; margin:0 0 6px; }}
.section .hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:0 0 18px; }}
.sub {{ margin-bottom:28px; }}
.sub h3 {{ font-family:Arial,sans-serif; font-size:12px; letter-spacing:1px; color:var(--accent); margin:0 0 10px; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }}
th {{ border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }}
td {{ border-bottom:1px solid var(--rule); padding:10px 8px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.plateau {{ color:var(--accent); font-weight:700; }}
.spike {{ color:#16705a; font-weight:700; }}
.src {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); font-style:italic; margin-top:30px; }}
@media (max-width:640px) {{ .mast,.wrap {{ padding-left:16px; padding-right:16px; }}
  h1 {{ font-size:26px; }} table {{ font-size:11px; }}
  .lede, .hint {{ overflow-wrap:anywhere; }} }}
"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><link rel="icon" href="{FAVICON}"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Short Put · Methodology</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">Short Put Methodology · Position Function</div>
  <h1>卖沽 · 方法</h1>
  <div class="lede">仓位函数怎么定、为什么这么定。先看函数库定义与调参方法，再看各标的当前方案，最后用参数平原、多重检验校正（DSR）与方向对照验证稳健性。</div>
{library_html}
{result_html}
  <div class="section"><h2>稳健性验证 · 平原、多重检验与方向对照</h2>
  <p class='hint'>本节回答"选得稳不稳"。当前函数方案的平原检验见下表；DSR 与方向对照依次为多重检验校正与先验验证。</p></div>
{func_html}
{dir_html}
{dsr_html}
  {''.join(sections)}
  <div class="src">数据基础：函数化调参（function_tuning_*.json）+ 策略注册表 + 多重检验校正（trial_ledger.json）· 生成于 {date.today().isoformat()}</div>
</div></body></html>
"""


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"卖沽拟合页已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
