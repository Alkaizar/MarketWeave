"""生成 ETF 现货策略报告两页：Overview 与 Grid。

读 outputs/etf/*.json（不入库产物），复用共享导航样式，风格对齐期权报告。
用法：python scripts/etf/generate_etf_pages.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from nav import FAVICON, NAV_CSS  # noqa: E402
from nav import build_nav as _build_nav  # noqa: E402
from paths import CATEGORIES_YAML  # noqa: E402

ETF_OUT = PROJECT_ROOT / "outputs" / "etf"
PAGE_OUT = PROJECT_ROOT / "outputs" / "backtest"   # 与期权页同目录，保证导航链接可用


def build_nav(active: str) -> str:
    return _build_nav(active, config_path=CATEGORIES_YAML)


def load(name: str) -> dict | None:
    p = ETF_OUT / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def pct(v: float) -> str:
    return f"{v * 100:+.1f}%"


def sign_cls(v: float) -> str:
    return "pos" if v > 0 else "neg" if v < 0 else ""


PAGE_CSS = (PROJECT_ROOT / "config" / "etf" / "pages.css").read_text(encoding="utf-8")


def shell(title: str, active: str, body: str) -> str:
    # 所有表格统一包一层横向滚动容器（借鉴期权页），窄屏不挤压
    import re
    body = re.sub(r"<table>", '<div class="table-wrap"><table>', body)
    body = body.replace("</table>", "</table></div>")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><link rel="icon" href="{FAVICON}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{NAV_CSS}{PAGE_CSS}</style></head><body>
{build_nav(active)}
<div class="wrap">
{body}
</div></body></html>
"""


def equity_chart(keys: list[tuple[str, str]], title: str) -> str:
    """画权益曲线 SVG；keys 为 [(数据key, 显示名), ...]。"""
    data = load("equity_curves.json")
    if not data:
        return ""
    curves = data["curves"]
    colors = {"grid": "#b8272d", "balance": "#16705a", "trend": "#9a7b6b",
              "benchmark": "#6b6659"}
    all_values = [
        v for key, _ in keys for v in curves.get(key, {}).get("values", [])
    ]
    if not all_values:
        return ""
    lo, hi = min(all_values), max(all_values)
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad
    n = max(len(curves[key]["values"]) for key, _ in keys if key in curves)
    x0, x1, y0, y1 = 52, 664, 34, 244

    def x(i: int) -> float:
        return x0 + (x1 - x0) * i / max(n - 1, 1)

    def y(v: float) -> float:
        return y1 - (y1 - y0) * (v - lo) / (hi - lo)

    parts = [f'<svg viewBox="0 0 680 280" role="img" aria-label="{title}">',
             f'<title>{title}</title>']
    for frac in (0, 0.5, 1):
        yy = y0 + (y1 - y0) * frac
        val = hi - (hi - lo) * frac
        parts.append(
            f'<line x1="{x0}" y1="{yy:.1f}" x2="{x1}" y2="{yy:.1f}" '
            'stroke="#c9c3b4" stroke-dasharray="2 4" opacity="0.5"/>'
            f'<text x="{x0 - 6}" y="{yy + 4:.1f}" text-anchor="end" '
            f'font-size="10" fill="#6b6659" font-family="Arial">'
            f'{val / 10000:.0f}万</text>'
        )
    parts.append(f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#c9c3b4"/>')
    for key, _label in keys:
        vals = curves.get(key, {}).get("values", [])
        if not vals:
            continue
        points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vals))
        dash = ' stroke-dasharray="5 3"' if key == "benchmark" else ""
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{colors[key]}" '
            f'stroke-width="2"{dash}/>'
        )
    dates = curves[keys[0][0]]["dates"]
    for i in (0, n // 2, n - 1):
        parts.append(
            f'<text x="{x(i):.1f}" y="260" text-anchor="middle" font-size="10" '
            f'fill="#6b6659" font-family="Arial">{dates[i][:7]}</text>'
        )
    parts.append("</svg>")
    legend = "".join(
        f'<span class="lg"><span class="sw" style="background:{colors[k]};'
        f'{"height:1px;border-top:1px dashed " + colors[k] if k == "benchmark" else ""}'
        f'"></span>{label}</span>'
        for k, label in keys
    )
    return (
        '<div class="chart-wrap">' + "".join(parts)
        + '<div class="chart-legend">' + legend + "</div></div>"
    )


def build_overview() -> str:
    fixed = load("grid_fixed_start.json")
    ma = load("price_ma_intervals.json")

    kpis = ""
    grob = load("grid_robustness.json")
    bal = load("balanced_510300.json")
    if bal:
        q = bal["strategies"]["quarterly"]
        kpis += (
            '<div class="k"><div class="kl">首选 · 股债平衡</div>'
            '<div class="kv pos">50/50 季度</div>'
            f'<div class="ks">总收益 {pct(q["metrics"]["total_return"])} · '
            "回撤 −23.0%</div></div>"
        )
    if grob:
        mean_alpha = (
            sum(s["mean_alpha"] for s in grob["summary"].values())
            / len(grob["summary"])
        )
        kpis += (
            '<div class="k"><div class="kl">次选 · 固定起点网格</div>'
            '<div class="kv pos">18/18 为正</div>'
            f'<div class="ks">扣息增量均值 {pct(mean_alpha)} · 需承担冲击成本</div></div>'
        )
    if ma:
        alphas = [v["mean_excess"] for v in ma["summary"].values()]
        kpis += (
            '<div class="k"><div class="kl">排除 · 趋势跟踪</div>'
            '<div class="kv neg">两标的均负</div>'
            f'<div class="ks">平均超额 {pct(sum(alphas) / len(alphas))} · '
            "510050 更差</div></div>"
        )
    kpis += (
        '<div class="k"><div class="kl">决策边界</div>'
        '<div class="kv">描述性证据</div>'
        '<div class="ks">区间重叠 · 不做显著性推断</div></div>'
    )

    rows = ""
    if fixed:
        for sym, payload in fixed["matrix"].items():
            for c in payload["cells"]:
                rows += (
                    "<tr>"
                    f"<td><b>{sym}</b></td><td>{c['sizing']}</td>"
                    f"<td class='num'>{pct(c['strategy_return'])}</td>"
                    f"<td class='num'>{pct(c['excess'])}</td>"
                    f"<td class='num {sign_cls(c['grid_alpha'])}'>{pct(c['grid_alpha'])}</td>"
                    f"<td class='num'>{c['trades']}</td>"
                    "</tr>"
                )
    table = (
        '<div class="section"><h2>固定起点网格 <span class="en">Grid · Fixed Boundary</span></h2>'
        '<p class="hint">区间 2022-09-15~2026-11-25 · 前 1000 日极值锁定边界 · 20 格 · 2% 计息 · '
        "真实增量 = 策略收益 − 半仓持有+计息</p>"
        '<table><thead><tr><th>标的</th><th>仓位</th><th class="num">策略收益</th>'
        '<th class="num">超额</th><th class="num">真实增量</th>'
        '<th class="num">交易</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    ) if rows else ""

    findings = (
        '<div class="section"><h2>三策略状态 <span class="en">Strategy Status</span></h2>'
        '<table><thead><tr><th>策略</th><th>证据</th><th class="num">结论</th>'
        "<th>说明</th></tr></thead><tbody>"
        "<tr><td><b>网格 Grid</b></td><td>18 组压测</td>"
        '<td class="num pos">正 alpha</td>'
        "<td>固定起点极值边界，扣息后增量全为正；格数越多越大</td></tr>"
        "<tr><td><b>股债平衡 Balance</b></td><td>162 组压测</td>"
        '<td class="num pos">正贡献</td>'
        "<td>9 标的 × 3 比例 × 3 利率 × 2 频率全部为正</td></tr>"
        "<tr><td><b>趋势 Trend</b></td><td>两标的各 6 段 + 多区间</td>"
        '<td class="num neg">负超额</td>'
        "<td>双均线/价格穿越均不稳定为正，结论跨标的稳健</td></tr>"
        "</tbody></table>"
        '<p class="note">三个策略都经过多组合压测，不再依赖单区间结果；'
        "区间有重叠，均只报描述统计、不做显著性推断。</p></div>"
        '<div class="section"><h2>方法论结论 <span class="en">Method Notes</span></h2>'
        '<div class="finding"><span class="fnum">01</span><div>'
        '<span class="flag good">扣息对照</span>'
        "任何收益假设（如 2% 计息）都必须设无策略动作的对照组。"
        "含计息版表面超额 +2%~+4.5%，扣除后网格一度全为负——"
        "不做这一步会把假设收益误算成 alpha。</div></div>"
        '<div class="finding"><span class="fnum">02</span><div>'
        '<span class="flag">边界口径</span>'
        "同为 1000 日极值，月度滚动边界每段仅 2–7 笔交易、增量为负；"
        "固定起点锁定边界后 195–239 笔、增量转正。格线稳定是触发充分的关键。</div></div>"
        '<div class="finding"><span class="fnum">03</span><div>'
        '<span class="flag">降回撤 ≠ 增收益</span>'
        "趋势策略六组合平均超额全负但回撤改善全为正；"
        "网格和股债平衡则同时做到正增量与降回撤，靠的是机制而非方向预测。</div></div>"
        "</div>"
    )

    src = (
        '<div class="src">数据来源：outputs/etf/ 下各回测 JSON（入库，'
        "Actions 据此重建页面）；本地 ETF 日线，510050 已补数至 2005-02-23。"
        "所有指标为回测结果，非投资建议。</div>"
    )

    return shell(
        "ETF Funds · Overview",
        "etf_overview",
        '<div class="kicker">ETF Spot Strategies · Research Overview</div>'
        "<h1>ETF 现货策略 · 回测总览</h1>"
        '<div class="grade mixed"><span class="gl">证据等级 · 已分层</span>'
        '<span class="gd">网格 18 组、股债平衡 162 组压测全为正；趋势两标的稳健为负。'
        "均不做显著性推断。</span></div>"
        '<div class="deck">在 ETF 现货上系统检验网格、趋势跟踪与股债平衡三类策略。'
        "以扣息后的真实增量为判断核心，避免把资金收益误算成策略能力。</div>"
        '<div class="conclusion"><div class="cl">回测结论 · Executive Summary</div>'
        "<p><b>做什么：</b>三类策略用统一口径回测——扣 2% 计息、设无策略对照组、"
        "多标的与多区间压测，不依赖单区间结果。</p>"
        "<p><b>结论：</b>网格与股债平衡为正（18/18、162/162 组），"
        "趋势跨两标的稳健为负；三者都表现为降回撤，"
        "但只有前两类同时做到正增量。</p>"
        "<p><b>风险：</b>区间重叠、只报描述统计；短区间标的的高贡献证据强度较弱。</p></div>"
        '<div class="meta">覆盖 9 个 ETF · 数据截至 2026-11-27 · 回测研究，非投资建议</div>'
        f'<div class="kpis">{kpis}</div>'
        '<div class="section"><h2>净值走势 '
        '<span class="en">Equity Curve · 510300 近十年</span></h2>'
        '<p class="hint">月末采样；四方案同标的同区间，注意纵轴为净值金额。</p>'
        + equity_chart(
            [("grid", "固定起点网格"), ("balance", "股债平衡 50/50"),
             ("benchmark", "买入持有"), ("trend", "趋势 MA10/60")],
            "四类方案净值走势对比",
        )
        + "</div>"
        f"{findings}{table}{src}",
    )


def build_grid() -> str:
    fixed = load("grid_fixed_start.json")
    extreme = load("grid_extreme.json")

    cells = []
    if fixed:
        for sym, payload in fixed["matrix"].items():
            for c in payload["cells"]:
                cells.append((sym, c))

    rows = ""
    for sym, c in cells:
        rows += (
            "<tr>"
            f"<td><b>{sym}</b></td><td>{c['sizing']}</td>"
            f"<td class='num'>{c['boundary_lower']:.3f}–{c['boundary_upper']:.3f}</td>"
            f"<td class='num'>{c['boundary_width_pct']:.1f}%</td>"
            f"<td class='num'>{pct(c['strategy_return'])}</td>"
            f"<td class='num'>{pct(c['benchmark_return'])}</td>"
            f"<td class='num {sign_cls(c['grid_alpha'])}'>{pct(c['grid_alpha'])}</td>"
            f"<td class='num'>{c['trades']}</td>"
            "</tr>"
        )

    grob = load("grid_robustness.json")
    kpis = ""
    if grob:
        total = sum(s["n"] for s in grob["summary"].values())
        positive = sum(s["positive_count"] for s in grob["summary"].values())
        mean_alpha = sum(s["mean_alpha"] for s in grob["summary"].values()) / len(grob["summary"])
        best_key = max(grob["summary"], key=lambda k: grob["summary"][k]["mean_alpha"])
        best = grob["summary"][best_key]
        kpis = (
            '<div class="k"><div class="kl">真实增量为正</div>'
            f'<div class="kv pos">{positive}/{total}</div>'
            '<div class="ks">18 组压测全过</div></div>'
            '<div class="k"><div class="kl">平均真实增量</div>'
            f'<div class="kv pos">{pct(mean_alpha)}</div>'
            '<div class="ks">扣除 2% 计息后</div></div>'
            '<div class="k"><div class="kl">最佳格数</div>'
            f'<div class="kv">{best_key}</div>'
            f'<div class="ks">均值 {pct(best["mean_alpha"])} · 但交易更多</div></div>'
            '<div class="k"><div class="kl">边界窗口</div><div class="kv">1000</div>'
            '<div class="ks">交易日 · 固定不滚动</div></div>'
        )

    table = (
        '<div class="section"><h2>区间3结果 '
        '<span class="en">Interval 3 · 2022-09~2026-11</span></h2>'
        '<p class="hint">边界只用区间起点前 1000 个交易日极值，全区间不更新、无未来函数。'
        "真实增量 = 策略收益 − 半仓持有+2%计息</p>"
        '<table><thead><tr><th>标的</th><th>仓位</th><th class="num">边界</th>'
        '<th class="num">宽度</th><th class="num">策略收益</th><th class="num">基准</th>'
        '<th class="num">真实增量</th><th class="num">交易</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    ) if rows else ""

    contrast = ""
    if extreme:
        contrast = (
            '<div class="section"><h2>边界口径对比 <span class="en">Boundary Regime</span></h2>'
            '<div class="panel"><p class="note">'
            "<b>固定起点 vs 月度滚动：</b>同一 1000 日极值口径下，"
            "月度更新边界的方案每段只有 2–7 笔交易，扣除计息后网格增量为负；"
            "固定起点锁定边界后交易达 195–239 笔，等金额仓位首次出现正增量。"
            "格线稳定是触发充分的关键——边界频繁漂移会让价格很少穿越格线。</p></div></div>"
        )

    robust = load("grid_robustness.json")
    robust_section = ""
    if robust:
        r_rows = ""
        for sym in robust["matrix"]:
            for key, iv in robust["matrix"][sym].items():
                for c in iv["cells"]:
                    r_rows += (
                        "<tr><td>" + sym + "</td><td>" + key + "</td>"
                        '<td class="num">' + str(c["grids"]) + "</td>"
                        '<td class="num pos">' + pct(c["grid_alpha"]) + "</td>"
                        '<td class="num">' + pct(c["dd_improvement"]) + "</td>"
                        '<td class="num">' + str(c["trades"]) + "</td></tr>"
                    )
        s_rows2 = ""
        for tag, s in robust["summary"].items():
            v = robust["verdict"][tag]
            s_rows2 += (
                "<tr><td>" + tag + " 格</td>"
                '<td class="num">' + str(s["positive_count"]) + "/" + str(s["n"]) + "</td>"
                '<td class="num">' + pct(s["mean_alpha"]) + "</td>"
                '<td class="num">' + pct(s["min_alpha"]) + "</td>"
                '<td class="num">' + str(s["min_trades"]) + "</td>"
                '<td class="num">' + ("是" if v["pass"] else "否") + "</td></tr>"
            )
        robust_section = (
            '<div class="section"><h2>稳健性验证 '
            '<span class="en">Robustness · 3×2×3</span></h2>'
            "<p class=\"hint\">3 格数 × 2 标的 × 3 区间，共 18 组；"
            "grid_alpha = 策略收益 − 半仓持有+2%计息。</p>"
            '<table><thead><tr><th>标的</th><th>区间</th><th class="num">格数</th>'
            '<th class="num">真实增量</th><th class="num">回撤改善</th>'
            '<th class="num">交易</th></tr></thead>'
            "<tbody>" + r_rows + "</tbody></table>"
            '<div class="panel"><p class="note">'
            "<b>按比例汇总：</b>18 组真实增量全部为正；格数越多 alpha 越大"
            "（15 格均值 +4.0%、20 格 +5.1%、25 格 +6.5%），"
            "但交易次数也同步上升（最少 178 / 240 / 317 笔）。</p>"
            '<table><thead><tr><th>格数</th><th class="num">为正</th>'
            '<th class="num">平均增量</th><th class="num">最差增量</th>'
            '<th class="num">最少交易</th><th class="num">稳健</th></tr></thead>'
            "<tbody>" + s_rows2 + "</tbody></table></div></div>"
        )

    method = (
        '<div class="section"><h2>方法边界 <span class="en">Limitations</span></h2>'
        '<div class="panel"><p class="note">'
        "1. 现已扩展至 2 标的 × 3 格数 × 3 区间共 18 组压测，"
        "但区间有重叠，只报描述统计，不做显著性推断。<br>"
        "2. 1000 日极值边界宽度 58%–66%，每格约 2.6%–3.3%；区间过宽时交易会稀疏，"
        "短周期与长周期各有适用行情。<br>"
        "3. 2% 计息为假设收益，已通过半仓持有对照组扣除，不代表真实产品收益。<br>"
        "4. 金字塔仓位在 510300 上真实增量 −5.7%，下跌段弹药消耗过快。<br>"
        "5. 格数越多 alpha 越大，但手续费与冲击成本也随交易次数上升，未计后者。</p></div></div>"
    )

    src = (
        '<div class="src">数据来源：outputs/etf/grid_fixed_start.json、'
        "grid_extreme.json、grid_robustness.json（入库）；"
        "510050 日线已补数至 2005-02-23。所有指标为回测结果，非投资建议。</div>"
    )

    return shell(
        "ETF Funds · Grid",
        "etf_grid",
        '<div class="kicker">ETF Spot Strategies · Grid Trading</div>'
        "<h1>网格交易 · 固定起点极值边界</h1>"
        '<div class="grade strong"><span class="gl">证据等级 · 已验证</span>'
        '<span class="gd">18 组压测（3 格数 × 2 标的 × 3 区间）真实增量全为正；'
        "但区间有重叠，仅作描述性证据。</span></div>"
        '<div class="deck">用区间起点前 1000 个交易日的最高/最低价锁定网格边界，'
        "中枢取上下界中点，20 格均分；月内格线固定，收盘价穿越触发。</div>"
        '<div class="conclusion"><div class="cl">回测结论 · Executive Summary</div>'
        "<p><b>做什么：</b>用区间起点前 1000 日的极值锁定上下界，全区间格线不滚动，"
        "收盘价穿越触发；收益须扣除 2% 计息对照组后才是真实增量。</p>"
        "<p><b>结论：</b>18 组压测（3 格数 × 2 标的 × 3 区间）真实增量全为正，"
        "均值 +4.0%~+6.5%；格数越多增量越大，但交易次数同步上升。</p>"
        "<p><b>风险：</b>边界固定依赖起点窗口代表性；未计冲击成本，"
        "且区间重叠，只报描述统计。</p></div>"
        '<div class="meta">510300 / 510050 · 主区间 2022-09-15~2026-11-25 · '
        '回测研究，非投资建议</div>'
        f'<div class="kpis">{kpis}</div>'
        '<div class="section"><h2>净值走势 '
        '<span class="en">Equity Curve · 510300 近十年</span></h2>'
        '<p class="hint">月末采样；网格为固定起点 20 格等金额。</p>'
        + equity_chart(
            [("grid", "固定起点网格"), ("benchmark", "买入持有")],
            "网格与基准净值走势",
        )
        + "</div>"
        f"{table}{contrast}{robust_section}{method}{src}",
    )


def build_trend() -> str:
    dual = load("trend_510300_wf.json")
    single = load("price_ma_510300_wf.json")
    multi = load("price_ma_intervals.json")

    kpis = ""
    if dual:
        s = dual["summary"]
        kpis += (
            '<div class="k"><div class="kl">双均线 OOS 均值</div>'
            f'<div class="kv neg">{pct(s["oos_mean"])}</div>'
            '<div class="ks">6 段滚动 · 胜率 '
            f'{s["oos_win_rate"] * 100:.0f}%</div></div>'
        )
    if single:
        s = single["summary"]
        kpis += (
            '<div class="k"><div class="kl">价格穿越 OOS 均值</div>'
            f'<div class="kv neg">{pct(s["oos_mean"])}</div>'
            f'<div class="ks">胜率 {s["oos_win_rate"] * 100:.0f}% · '
            f'平原 {s["plateau_pass_count"]}/6</div></div>'
        )
    if multi:
        vals = [v["mean_excess"] for v in multi["summary"].values()]
        kpis += (
            '<div class="k"><div class="kl">多区间平均超额</div>'
            f'<div class="kv neg">{pct(sum(vals) / len(vals))}</div>'
            '<div class="ks">6 组合 · 两标的各 3 区间</div></div>'
        )
    kpis += (
        '<div class="k"><div class="kl">重校准净贡献</div>'
        f'<div class="kv neg">{pct(dual["recalibration"]["gain"]) if dual else "—"}</div>'
        '<div class="ks">滚动 vs 锁定参数</div></div>'
    )

    dual50 = load("trend_510050_wf.json")

    # 结论矩阵：两标的并列，看负收益是否跨标的稳定
    matrix = ""
    if dual and dual50:
        s300, s50 = dual["summary"], dual50["summary"]
        matrix = (
            '<div class="section"><h2>结论矩阵 '
            '<span class="en">Cross-Symbol Summary</span></h2>'
            '<p class="hint">双均线 walk-forward 在两标的上的对照；'
            "OOS 段间重叠 4 年，非独立样本。</p>"
            '<table><thead><tr><th>指标</th><th class="num">510300</th>'
            '<th class="num">510050</th></tr></thead><tbody>'
            "<tr><td>OOS 收益均值</td>"
            '<td class="num neg">' + pct(s300["oos_mean"]) + "</td>"
            '<td class="num neg">' + pct(s50["oos_mean"]) + "</td></tr>"
            "<tr><td>OOS 收益中位数</td>"
            '<td class="num">' + pct(s300["oos_median"]) + "</td>"
            '<td class="num">' + pct(s50["oos_median"]) + "</td></tr>"
            "<tr><td>最差段</td>"
            '<td class="num neg">' + pct(s300["oos_worst"]) + "</td>"
            '<td class="num neg">' + pct(s50["oos_worst"]) + "</td></tr>"
            "<tr><td>胜率</td>"
            '<td class="num">' + f"{s300['oos_win_rate'] * 100:.0f}%" + "</td>"
            '<td class="num">' + f"{s50['oos_win_rate'] * 100:.0f}%" + "</td></tr>"
            "<tr><td>平原检验通过</td>"
            '<td class="num">' + f"{s300['plateau_pass_count']}/6" + "</td>"
            '<td class="num">' + f"{s50['plateau_pass_count']}/6" + "</td></tr>"
            "<tr><td>重校准净贡献</td>"
            '<td class="num neg">' + pct(dual["recalibration"]["gain"]) + "</td>"
            '<td class="num neg">' + pct(dual50["recalibration"]["gain"]) + "</td></tr>"
            "</tbody></table></div>"
        )

    rows = ""
    if dual:
        for seg in dual["segments"]:
            sel = seg["selected"]
            plateau = (
                '<td class="num">是</td>'
                if seg["plateau"]["pass"]
                else '<td class="num">否</td>'
            )
            rows += (
                "<tr>"
                f'<td>{seg["segment"]}</td>'
                f'<td>{seg["oos"][0]}~{seg["oos"][1]}</td>'
                f'<td>MA{sel["fast"]}/{sel["slow"]}</td>'
                f'<td class="num {sign_cls(seg["is_metrics"]["calmar"])}">'
                f'{seg["is_metrics"]["calmar"]:.3f}</td>'
                f'<td class="num {sign_cls(seg["oos_metrics"]["total_return"])}">'
                f'{pct(seg["oos_metrics"]["total_return"])}</td>'
                f'<td class="num">{pct(seg["oos_buy_hold"]["total_return"])}</td>'
                f"{plateau}</tr>"
            )
    table = (
        '<div class="section"><h2>双均线 walk-forward '
        '<span class="en">MA Cross · 6 Segments</span></h2>'
        '<p class="hint">IS 5 年调参 / OOS 5 年验证，逐年推进；每段时间参数独立选定，'
        "OOS 只验证一次。平原检验 0/6 通过。</p>"
        '<table><thead><tr><th>段</th><th>OOS 区间</th><th>选中</th>'
        '<th class="num">IS 卡玛</th><th class="num">OOS 收益</th>'
        '<th class="num">买入持有</th><th class="num">平原</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    ) if rows else ""

    multi_rows = ""
    if multi:
        for key, v in multi["summary"].items():
            multi_rows += (
                "<tr>"
                f"<td>{key.split('_')[0]}</td>"
                f"<td>{key.split('_')[-1]}</td>"
                f'<td class="num">{v["excess_positive_count"]}/{v["n_intervals"]}</td>'
                f'<td class="num {sign_cls(v["mean_excess"])}">'
                f'{pct(v["mean_excess"])}</td>'
                f'<td class="num pos">{pct(v["mean_drawdown_improvement"])}</td>'
                "</tr>"
            )
    multi_table = (
        '<div class="section"><h2>多区间对比 '
        '<span class="en">Price × MA · 2 Symbols × 3 Intervals</span></h2>'
        '<p class="hint">用价格穿越均线，三段对齐区间并排比较；'
        "超额 = 策略收益 − 买入持有，回撤改善 = 策略回撤 − 基准回撤。</p>"
        '<table><thead><tr><th>标的</th><th>均线</th>'
        '<th class="num">超额为正</th><th class="num">平均超额</th>'
        '<th class="num">回撤改善</th></tr></thead>'
        f"<tbody>{multi_rows}</tbody></table></div>"
    ) if multi_rows else ""

    findings = (
        '<div class="section"><h2>负面结果的价值 '
        '<span class="en">Why Negative Results Matter</span></h2>'
        '<div class="finding"><span class="fnum">01</span><div>'
        '<span class="flag">两标的均为负</span>'
        "双均线 OOS 均值 510300 −3.0%、510050 −14.8%；价格穿越 −11.2%。"
        "换标的后负收益更显著，排除了单标的偶然性——"
        "趋势信号在慢牛 + 震荡市中天然滞后。</div></div>"
        '<div class="finding"><span class="fnum">02</span><div>'
        '<span class="flag">重校准无效</span>'
        "按 IS 卡玛逐段重选参数，净贡献 −2.8%；锁定首段 10/60 反而更好。"
        "频繁重校准把参数追到阶段性噪声上。</div></div>"
        '<div class="finding"><span class="fnum">03</span><div>'
        '<span class="flag">回撤改善</span>'
        "多区间对比中六个组合平均超额全负，但回撤改善全为正（+10~+15pp）——"
        "趋势策略同样表现为降回撤、不增收益。</div></div>"
        '<div class="finding"><span class="fnum">04</span><div>'
        '<span class="flag">标的差异</span>'
        "510300 上 MA120 有 2/3 段超额为正，510050 三个参数全部 0/3——"
        "基准方向刻意设计成相反，差异来自标的属性而非市场方向。</div></div>"
        "</div>"
    )

    src = (
        '<div class="src">数据来源：outputs/etf/trend_510300_wf.json、'
        "trend_510050_wf.json、price_ma_510300_wf.json、"
        "price_ma_intervals.json（入库）。所有指标为回测结果，非投资建议。</div>"
    )

    return shell(
        "ETF Funds · Trend",
        "etf_trend",
        '<div class="kicker">ETF Spot Strategies · Trend Following</div>'
        "<h1>趋势跟踪 · 双均线与价格穿越</h1>"
        '<div class="grade mixed"><span class="gl">证据等级 · 稳定为负</span>'
        '<span class="gd">两标的各 6 段 walk-forward 加多区间对比，'
        "结论一致指向负超额；负面结果同样有参考价值。</span></div>"
        '<div class="deck">用 walk-forward 与多区间对比检验趋势族在 510300/510050 上的表现。'
        "两种规格的收益均为负，如实呈现——负面结果同样约束后续方向。</div>"
        '<div class="conclusion"><div class="cl">回测结论 · Executive Summary</div>'
        "<p><b>做什么：</b>双均线交叉与价格穿越均线两种趋势规格，"
        "用 IS 5 年调参 / OOS 5 年验证的 walk-forward 逐年推进，参数只在 IS 段选。</p>"
        "<p><b>结论：</b>两标的 OOS 均值均为负（510300 −3.0%、510050 −14.8%），"
        "六组合平均超额全负；换标的后更差，排除了单标的偶然性。</p>"
        "<p><b>风险：</b>OOS 段间重叠 4 年、非独立样本；"
        "回撤改善全正但收益为负，说明只能降波动、不能增收益。</p></div>"
        '<div class="meta">510300 / 510050 · 数据截至 2026-11-27 · 回测研究，非投资建议</div>'
        f'<div class="kpis">{kpis}</div>'
        '<div class="section"><h2>净值走势 '
        '<span class="en">Equity Curve · 510300 近十年</span></h2>'
        '<p class="hint">月末采样；趋势为 MA10/60 双均线，信号收盘确认、次日开盘成交。</p>'
        + equity_chart(
            [("trend", "趋势 MA10/60"), ("benchmark", "买入持有")],
            "趋势与基准净值走势",
        )
        + "</div>"
        f"{findings}{matrix}{table}{multi_table}{src}",
    )


def build_balance() -> str:
    data = load("balanced_510300.json")
    if not data:
        return shell(
            "ETF Funds · Balance",
            "etf_balance",
            "<h1>股债平衡</h1><div class=note>产物尚未生成</div>",
        )

    bench = data["benchmarks"]
    strat = data["strategies"]
    concl = data["conclusions"]
    q = strat["quarterly"]
    m = strat["monthly"]
    qm = q["metrics"]
    cq = concl["quarterly"]
    mq = m["metrics"]
    cm = concl["monthly"]

    q_ret = pct(qm["total_return"])
    q_dd = pct(qm["max_drawdown"])
    q_contrib = pct(cq["excess_vs_balanced_hold"])
    n_q = q["n_rebalances"]
    n_m = m["n_rebalances"]
    # 季度相对月度的收益优势（百分点），突出季度频率的价值
    freq_edge = (qm["total_return"] - mq["total_return"]) * 100
    freq_edge_text = f"{freq_edge:+.2f}pp"

    kpis = (
        '<div class="k"><div class="kl">季度总收益</div>'
        f'<div class="kv pos">{q_ret}</div>'
        f'<div class="ks">{n_q} 次再平衡</div></div>'
        '<div class="k"><div class="kl">最大回撤</div>'
        f'<div class="kv">{q_dd}</div>'
        '<div class="ks">满仓股票 −45.1%</div></div>'
        '<div class="k"><div class="kl">再平衡贡献</div>'
        f'<div class="kv pos">{q_contrib}</div>'
        '<div class="ks">相对 50/50 买入持有</div></div>'
        '<div class="k"><div class="kl">季度 vs 月度</div>'
        f'<div class="kv pos">{freq_edge_text}</div>'
        f'<div class="ks">{q_ret} / {pct(mq["total_return"])} · '
        f'{n_q} 对 {n_m} 次调仓</div></div>'
    )

    b_rows = ""
    for key, label in (
        ("stock_100", "满仓股票"),
        ("cash_100", "纯理财 2%"),
        ("balanced_hold", "50/50 买入持有"),
    ):
        v = bench[key]
        b_rows += (
            "<tr><td>" + label + "</td>"
            '<td class="num">' + pct(v["total_return"]) + "</td>"
            '<td class="num">' + pct(v["max_drawdown"]) + "</td>"
            '<td class="num">' + format(v["sharpe"], ".3f") + "</td></tr>"
        )

    s_rows = ""
    for key, label, mm, cc in (
        ("quarterly", "季度（主）", qm, cq),
        ("monthly", "月度（对照）", mq, cm),
    ):
        flags = "是" if cc["pass"] else "否"
        s_rows += (
            "<tr><td>" + label + "</td>"
            '<td class="num">' + pct(mm["total_return"]) + "</td>"
            '<td class="num">' + pct(mm["max_drawdown"]) + "</td>"
            '<td class="num">' + str(strat[key]["n_rebalances"]) + "</td>"
            '<td class="num">' + format(strat[key]["fees_total"], ".0f") + "</td>"
            '<td class="num">' + pct(cc["excess_vs_balanced_hold"]) + "</td>"
            '<td class="num">' + flags + "</td></tr>"
        )

    bench_table = (
        '<div class="section"><h2>基准对照 '
        '<span class="en">Benchmarks</span></h2>'
        '<p class="hint">同区间、同计息口径；纯理财无风险故回撤为零。</p>'
        '<table><thead><tr><th>基准</th><th class="num">总收益</th>'
        '<th class="num">最大回撤</th><th class="num">夏普</th></tr></thead>'
        "<tbody>" + b_rows + "</tbody></table></div>"
    )

    strat_table = (
        '<div class="section"><h2>再平衡结果 '
        '<span class="en">Rebalance · 50/50</span></h2>'
        '<p class="hint">季度为主、月度对照；再平衡贡献 = 策略收益 − '
        "50/50 买入持有收益（+17.81%）。</p>"
        '<table><thead><tr><th>频率</th><th class="num">总收益</th>'
        '<th class="num">最大回撤</th><th class="num">次数</th>'
        '<th class="num">费用</th><th class="num">再平衡贡献</th>'
        '<th class="num">通过</th></tr></thead>'
        "<tbody>" + s_rows + "</tbody></table></div>"
    )

    findings = (
        '<div class="section"><h2>结论 <span class="en">Findings</span></h2>'
        '<div class="finding"><span class="fnum">01</span><div>'
        '<span class="flag good">三条全过</span>'
        "季度 50/50 总收益 +22.91%，高于纯理财 +1.92%、高于不再平衡 +5.10%，"
        "回撤比满仓股票低 22.1 个百分点。本系列首个三项判断标准全过的策略。</div></div>"
        '<div class="finding"><span class="fnum">02</span><div>'
        '<span class="flag">季度优于月度</span>'
        "季度多赚 0.47%，再平衡次数只有月度的三分之一（41 对 120），费用 83 对 128。"
        "月度在 1.3% 的平均漂移上就调仓，多数是无效交易。</div></div>"
        '<div class="finding"><span class="fnum">03</span><div>'
        '<span class="flag">贡献可归因</span>'
        "再平衡贡献 +5.10% 独立于资产配置——同样 50/50 起点、同样理财计息，"
        "差别只在是否定期恢复到目标权重。</div></div>"
        "</div>"
    )

    robust = load("balanced_robustness.json")
    robust_section = ""
    if robust:
        r_rows = ""
        for sym in robust["matrix"]:
            for key, iv in robust["matrix"][sym].items():
                cell50 = next(c for c in iv["cells"] if c["ratio"] == 0.5)
                contrib = pct(cell50["contribution"])
                ddadv = pct(cell50["dd_advantage"])
                r_rows += (
                    "<tr><td>" + sym + "</td><td>" + key + "</td>"
                    '<td class="num">' + str(iv["rows"]) + "</td>"
                    '<td class="num pos">' + contrib + "</td>"
                    '<td class="num">' + ddadv + "</td></tr>"
                )
        s_rows2 = ""
        for tag, s in robust["summary"].items():
            v = robust["verdict"][tag]
            s_rows2 += (
                "<tr><td>" + tag + "%</td>"
                '<td class="num">' + str(s["positive_count"]) + "/" + str(s["n"]) + "</td>"
                '<td class="num">' + pct(s["mean_contribution"]) + "</td>"
                '<td class="num">' + pct(s["min_contribution"]) + "</td>"
                '<td class="num">' + str(s["dd_advantage_pass_count"]) + "/" + str(s["n"]) + "</td>"
                '<td class="num">' + ("是" if v["pass"] else "否") + "</td></tr>"
            )
        robust_section = (
            '<div class="section"><h2>稳健性验证 '
            '<span class="en">Robustness · 3×2×3</span></h2>'
            "<p class=\"hint\">3 比例 × 2 标的 × 3 区间，共 18 组。"
            "再平衡贡献 = 策略收益 − 同比例买入持有；"
            "回撤优势 = 策略回撤 − 满仓股票回撤。</p>"
            '<table><thead><tr><th>标的</th><th>区间</th><th class="num">交易日</th>'
            '<th class="num">贡献</th><th class="num">回撤优势</th></tr></thead>'
            "<tbody>" + r_rows + "</tbody></table>"
            '<div class="panel"><p class="note">'
            "<b>按比例汇总：</b>再平衡贡献为正的组合数、均值与最差值。"
            "三个比例全部通过——18/18 组贡献为正、回撤优势均达标。</p>"
            '<table><thead><tr><th>股票比例</th><th class="num">为正</th>'
            '<th class="num">平均贡献</th><th class="num">最差贡献</th>'
            '<th class="num">回撤达标</th><th class="num">稳健</th></tr></thead>'
            "<tbody>" + s_rows2 + "</tbody></table></div>"
            '<div class="panel"><p class="note">'
            "<b>关键观察：</b>十年整体的贡献 +4.1%~+5.1% 明显高于两个五年段"
            "（+1.1%~+1.9%）。再平衡的价值主要来自跨周期的大幅偏离回归；"
            "短区间里贡献较小但始终为正，说明这不是单一区间的偶然结果。</p></div></div>"
        )

    universe = load("balanced_universe.json")
    universe_section = ""
    if universe:
        by_rate = universe["by_rate"]
        verdict = universe["verdict"]

        # 每标的 50/50@2% 的季度/月度贡献对照
        u_rows = ""
        for sym, payload in universe["matrix"].items():
            span = "近十年" if payload["full_decade"] else payload["period"][0] + "起"
            q = next(
                c for c in payload["cells"]
                if c["ratio"] == 0.5 and c["rate"] == 0.02 and c["rebalance"] == "quarterly"
            )
            m = next(
                c for c in payload["cells"]
                if c["ratio"] == 0.5 and c["rate"] == 0.02 and c["rebalance"] == "monthly"
            )
            u_rows += (
                "<tr><td>" + sym + "</td><td>" + span + "</td>"
                '<td class="num">' + str(payload["rows"]) + "</td>"
                '<td class="num pos">' + pct(q["contribution"]) + "</td>"
                '<td class="num pos">' + pct(m["contribution"]) + "</td>"
                '<td class="num">' + str(q["n_rebalances"]) + " / "
                + str(m["n_rebalances"]) + "</td></tr>"
            )

        # 频率 × 利率汇总
        u_rate_rows = ""
        for freq in ("quarterly", "monthly"):
            label = "季度" if freq == "quarterly" else "月度"
            for tag, s in by_rate[freq].items():
                v = verdict[freq][tag]
                u_rate_rows += (
                    "<tr><td>" + label + "</td><td>" + tag + "%</td>"
                    '<td class="num">' + str(s["positive_count"]) + "/" + str(s["n"]) + "</td>"
                    '<td class="num">' + pct(s["mean_contribution"]) + "</td>"
                    '<td class="num">' + pct(s["min_contribution"]) + "</td>"
                    '<td class="num">' + ("是" if v["pass"] else "否") + "</td></tr>"
                )

        universe_section = (
            '<div class="section"><h2>跨标的与假设敏感性 '
            '<span class="en">9 Symbols × 3 Rates × 2 Frequencies</span></h2>'
            "<p class=\"hint\">9 标的 × 3 比例 × 3 理财利率 × 2 频率 = 162 组；"
            "各标的优先用近十年，不足则从上市首日起，短区间标的不与长区间直接比较。</p>"
            '<table><thead><tr><th>标的</th><th>区间</th><th class="num">交易日</th>'
            '<th class="num">季度贡献</th><th class="num">月度贡献</th>'
            '<th class="num">再平衡次数</th></tr></thead>'
            "<tbody>" + u_rows + "</tbody></table>"
            '<div class="panel"><p class="note">'
            "<b>50/50、理财 2% 下的季度 vs 月度：</b>两者都全部为正，"
            "季度略优（平均 6.3% 对 5.9%），但并非碾压——"
            "510050、510500、159922 在月度下反而更高。"
            "列中次数为季度 / 月度，月度约为季度的 3 倍。</p>"
            '<table><thead><tr><th>频率</th><th>理财利率</th><th class="num">为正</th>'
            '<th class="num">平均贡献</th><th class="num">最差贡献</th>'
            '<th class="num">稳健</th></tr></thead>'
            "<tbody>" + u_rate_rows + "</tbody></table></div>"
            '<div class="panel"><p class="note">'
            "<b>关键观察：</b>162/162 组贡献为正，跨标的、跨利率、跨频率全部成立。"
            "理财利率 1%/2%/3% 下均值几乎不变，说明结论不依赖 2% 假设；"
            "创业板与科创板贡献最高（+9%~+14%），但数据仅 3.5~6.9 年，"
            "证据强度低于两个近十年标的。</p></div></div>"
        )

    method = (
        '<div class="section"><h2>方法边界 '
        '<span class="en">Limitations</span></h2>'
        '<div class="panel"><p class="note">'
        "1. 债券腿用固定年化 2% 理财代替，不含信用风险、申赎限制与利率波动。<br>"
        "2. 现已扩展至 2 标的 × 3 比例 × 3 区间共 18 组压测，"
        "但两段五年区间有重叠，只报描述统计，不做显著性推断。<br>"
        "3. 再平衡按期末最后一个交易日收盘成交，未计滑点与冲击成本。<br>"
        "4. 2016 年后区间避开 2015 股灾，结果不代表极端行情下的表现。</p></div></div>"
    )

    src = (
        '<div class="src">数据来源：outputs/etf/balanced_510300.json、'
        "balanced_robustness.json、balanced_universe.json（入库）；"
        "9 个 ETF 日线。所有指标为回测结果，非投资建议。</div>"
    )

    return shell(
        "ETF Funds · Balance",
        "etf_balance",
        '<div class="kicker">ETF Spot Strategies · Asset Allocation</div>'
        "<h1>股债平衡 · 50/50</h1>"
        '<div class="grade strong"><span class="gl">证据等级 · 已验证</span>'
        '<span class="gd">162 组压测（9 标的 × 3 比例 × 3 利率 × 2 频率）贡献全为正；'
        "跨标的、跨假设均稳健。</span></div>"
        '<div class="deck">股票腿用宽基 ETF，债券腿用固定年化 2% 的理财产品代替。'
        "定期把股票权重恢复到目标比例，检验再平衡本身能否创造价值——"
        "并用 162 组压测验证结果是否稳健。</div>"
        '<div class="conclusion"><div class="cl">回测结论 · Executive Summary</div>'
        "<p><b>做什么：</b>按固定股债比例起步，期末把股票权重恢复到目标值；"
        "债券腿用 2% 理财按日复利，收益须减去同比例买入持有才是再平衡贡献。</p>"
        "<p><b>结论：</b>510300 上 50/50 季度总收益 +22.9%，"
        "高于纯理财 +1.9%、高于买入持有 +5.1%；"
        "162 组压测（9 标的 × 3 比例 × 3 利率 × 2 频率）贡献全为正。</p>"
        "<p><b>风险：</b>季度略优于月度但并非碾压；"
        "短区间标的的高贡献证据较弱；理财利率假设已做 1%~3% 敏感性检验。</p></div>"
        '<div class="meta">9 个 ETF · 主区间 2016-12-01~2026-11-27 · 回测研究，非投资建议</div>'
        f'<div class="kpis">{kpis}</div>'
        '<div class="section"><h2>净值走势 '
        '<span class="en">Equity Curve · 510300 近十年</span></h2>'
        '<p class="hint">月末采样；股债平衡为 50/50 季度再平衡。</p>'
        + equity_chart(
            [("balance", "股债平衡 50/50"), ("benchmark", "买入持有")],
            "股债平衡与基准净值走势",
        )
        + "</div>"
        f"{findings}{bench_table}{strat_table}{robust_section}{universe_section}{method}{src}",
    )


def main() -> None:
    PAGE_OUT.mkdir(parents=True, exist_ok=True)
    for name, builder in (
        ("report_etf_overview.html", build_overview),
        ("report_etf_grid.html", build_grid),
        ("report_etf_trend.html", build_trend),
        ("report_etf_balance.html", build_balance),
    ):
        (PAGE_OUT / name).write_text(builder(), encoding="utf-8")
        print("generated:", PAGE_OUT / name)


if __name__ == "__main__":
    main()