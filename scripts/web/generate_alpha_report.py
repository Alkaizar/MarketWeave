"""生成卖沽「Alpha · 超额」页 report_alpha.html。

一次性实验：在期权数据共同区间内，选四标的 ETF 价格首尾差 ≤±2% 的最长区间
（2023-02-01 ~ 2026-10-29，907 交易日），各标的用同一流程重新调参
（v2 平原优先、参考价按区间中位数重算），排除标的净涨跌后比较策略表现。

证据：function_tuning_{sym}_alpha_p2.json（独立文件，不覆盖正式证据）；
可视化数据：alpha_equity.json / alpha_positions.json / alpha_sharpe.json / alpha_roll_stats.json。
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from generate_report import FAVICON, NAV_CSS, build_nav  # noqa: E402
from universe import FUNCTION_NAMES  # noqa: E402

BT = PROJECT_ROOT / "outputs" / "backtest"
OUTPUT = BT / "report_alpha.html"
SYMBOLS = ("510050", "510300", "510500", "159915")
TAG = "alpha_p2"
WINDOW = "2023-02-01 ~ 2026-10-29"
DAYS = 907
TOL = "±2%"
COLORS = {"510050": "#b8272d", "510300": "#185fa5", "510500": "#0f6e56", "159915": "#854f0b"}
YEARS = 907 / 244


def _pct(v: float) -> str:
    return f"{v:+.2%}".replace("-", "−")  # 负号统一 Unicode，与正文排版一致


def _load(name: str) -> dict:
    return json.loads((BT / name).read_text(encoding="utf-8"))


def _svg_equity(equity: dict, colors: dict) -> str:
    """权益曲线（归一化 100），纯 SVG。"""
    w, h, left, right, top, bottom = 680, 250, 48, 16, 18, 34
    pw, ph = w - left - right, h - top - bottom
    allv = [v for s in SYMBOLS for v in equity[s]]
    vmin, vmax = min(allv) - 3, max(allv) + 3

    def X(i: int, n: int) -> float:
        return left + i / (n - 1) * pw

    def Y(v: float) -> float:
        return top + (vmax - v) / (vmax - vmin) * ph

    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" '
        'aria-label="四标的权益曲线对比">',
        "<title>权益曲线</title><desc>归一化到100的四标的权益走势</desc>",
    ]
    for gv in range(int(vmin // 25 * 25), int(vmax) + 25, 25):
        if vmin <= gv <= vmax:
            y = Y(gv)
            parts.append(
                f'<line x1="{left}" y1="{y:.1f}" x2="{w-right}" y2="{y:.1f}" '
                f'stroke="#ddd8cc" stroke-width="0.5"/>'
                f'<text x="{left-6}" y="{y+3:.1f}" font-size="10" fill="#6b6659" '
                f'text-anchor="end">{gv}</text>'
            )
    parts.append(
        f'<line x1="{left}" y1="{Y(100):.1f}" x2="{w-right}" y2="{Y(100):.1f}" '
        'stroke="#999" stroke-width="0.5" stroke-dasharray="3 3"/>'
    )
    for s in SYMBOLS:
        vals = equity[s]
        pts = " ".join(f"{X(i,len(vals)):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
        parts.append(
            f'<polyline points="{pts}" fill="none" stroke="{colors[s]}" '
            'stroke-width="1.8" stroke-linejoin="round"/>'
        )
    parts.append(
        f'<text x="{left}" y="{h-8}" font-size="10" fill="#6b6659">2023-02</text>'
        f'<text x="{w-right}" y="{h-8}" font-size="10" fill="#6b6659" '
        'text-anchor="end">2026-10</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def _svg_equity_pair(strategy: list, hold: list, color: str, sym: str) -> str:
    """单标的：策略权益 vs 买入持有ETF（前复权），归一化100。"""
    w, h, left, right, top, bottom = 680, 260, 46, 16, 16, 30
    pw, ph = w - left - right, h - top - bottom
    allv = strategy + hold
    vmin, vmax = min(allv) - 5, max(allv) + 5

    def X(i: int, n: int) -> float:
        return left + i / (n - 1) * pw

    def Y(v: float) -> float:
        return top + (vmax - v) / (vmax - vmin) * ph

    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" '
        f'aria-label="{sym} 策略与ETF持有权益对比">',
        f"<title>{sym} 策略 vs 持有ETF</title>",
    ]
    for gv in [100, 125, 150, 175, 200]:
        if vmin <= gv <= vmax:
            y = Y(gv)
            parts.append(
                f'<line x1="{left}" y1="{y:.1f}" x2="{w-right}" y2="{y:.1f}" '
                f'stroke="#ddd8cc" stroke-width="0.5"/>'
                f'<text x="{left-5}" y="{y+3:.1f}" font-size="9" fill="#6b6659" '
                f'text-anchor="end">{gv}</text>'
            )
    pts_hold = " ".join(f"{X(i,len(hold)):.1f},{Y(v):.1f}" for i, v in enumerate(hold))
    parts.append(
        f'<polyline points="{pts_hold}" fill="none" stroke="#888780" '
        'stroke-width="1.6" stroke-dasharray="4 3"/>'
    )
    pts_str = " ".join(f"{X(i,len(strategy)):.1f},{Y(v):.1f}" for i, v in enumerate(strategy))
    parts.append(
        f'<polyline points="{pts_str}" fill="none" stroke="{color}" '
        'stroke-width="2" stroke-linejoin="round"/>'
    )
    parts.append(
        f'<text x="{left}" y="{h-8}" font-size="10" fill="#6b6659">2023-02</text>'
        f'<text x="{w-right}" y="{h-8}" font-size="10" fill="#6b6659" '
        f'text-anchor="end">2026-10</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def _svg_equity_interactive(equity: dict, hold: dict, colors: dict) -> str:
    """四标的策略vs ETF持有，融合为一张可点选切换的图，图例在上。"""
    # 各标的的 SVG（复用双线绘制逻辑）
    svgs = []
    for s in SYMBOLS:
        svgs.append(
            f'<div class="alpha-series" data-sym="{s}" '
            f'style="display:{"block" if s == SYMBOLS[0] else "none"}">'
            f'{_svg_equity_pair(equity[s], hold[s], colors[s], s)}</div>'
        )
    # 标的切换按钮
    buttons = "".join(
        f'<button type="button" class="alpha-tab{" active" if i == 0 else ""}" '
        f'data-target="{s}" style="--tab-color:{colors[s]}">{s}</button>'
        for i, s in enumerate(SYMBOLS)
    )
    return (
        '<div class="alpha-interactive" id="alphaEquityChart">'
        f'<div class="alpha-controls">{buttons}</div>'
        '<div class="alpha-legend">'
        '<span><i class="solid"></i>卖沽策略（市值口径）</span>'
        '<span><i class="dashed"></i>买入持有 ETF（前复权含分红）</span>'
        '</div>'
        + "".join(svgs) +
        '</div>'
        '<script>(function(){'
        'var root=document.getElementById("alphaEquityChart");'
        'if(!root)return;'
        'var tabs=root.querySelectorAll(".alpha-tab");'
        'var series=root.querySelectorAll(".alpha-series");'
        'tabs.forEach(function(t){t.addEventListener("click",function(){'
        'tabs.forEach(function(x){x.classList.remove("active")});'
        't.classList.add("active");'
        'series.forEach(function(s){s.style.display=s.dataset.sym===t.dataset.target?"block":"none"});'
        '})})'
        '})();</script>'
    )



def _svg_positions(pos: dict, colors: dict) -> str:
    """仓位形态曲线：x=现价/参考价 从 0.7 到 1.3。"""
    w, h, left, right, top, bottom = 680, 250, 48, 16, 18, 34
    pw, ph = w - left - right, h - top - bottom
    xs = pos[SYMBOLS[0]]["xs"]
    vmax = 0.35

    def X(i: int) -> float:
        return left + i / (len(xs) - 1) * pw

    def Y(v: float) -> float:
        return top + (vmax - v) / vmax * ph

    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" '
        'aria-label="四标的仓位形态曲线">',
        "<title>仓位形态</title><desc>价格相对参考价与仓位比例的关系</desc>",
    ]
    for gv in [0, 0.1, 0.2, 0.3]:
        y = Y(gv)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{w-right}" y2="{y:.1f}" '
            f'stroke="#ddd8cc" stroke-width="0.5"/>'
            f'<text x="{left-6}" y="{y+3:.1f}" font-size="10" fill="#6b6659" '
            f'text-anchor="end">{gv:.0%}</text>'
        )
    x1 = X(xs.index(min(xs, key=lambda x: abs(x - 1.0))))
    parts.append(
        f'<line x1="{x1:.1f}" y1="{top}" x2="{x1:.1f}" y2="{h-bottom}" '
        'stroke="#999" stroke-width="0.5" stroke-dasharray="3 3"/>'
        f'<text x="{x1+4:.1f}" y="{top+10}" font-size="10" fill="#6b6659">x=1</text>'
    )
    for s in SYMBOLS:
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(pos[s]["curve"]))
        parts.append(
            f'<polyline points="{pts}" fill="none" stroke="{colors[s]}" '
            'stroke-width="1.8" stroke-linejoin="round"/>'
        )
    parts.append(
        f'<text x="{left}" y="{h-8}" font-size="10" fill="#6b6659">x=0.7（低价）</text>'
        f'<text x="{w-right}" y="{h-8}" font-size="10" fill="#6b6659" '
        'text-anchor="end">x=1.3（高价）</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def _svg_scatter(pos: dict, colors: dict) -> str:
    """波动率 vs 平均仓位散点。"""
    w, h, left, right, top, bottom = 680, 260, 56, 24, 20, 42
    pw, ph = w - left - right, h - top - bottom
    vols = [pos[s]["vol"] for s in SYMBOLS]
    avgs = [pos[s]["avg"] for s in SYMBOLS]
    xmin, xmax = 0.12, 0.36
    ymin, ymax = 0.0, 0.34

    def X(v: float) -> float:
        return left + (v - xmin) / (xmax - xmin) * pw

    def Y(v: float) -> float:
        return top + (ymax - v) / (ymax - ymin) * ph

    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" '
        'aria-label="波动率与平均仓位散点图">',
        "<title>波动率与仓位</title><desc>波动率越低平均仓位越高</desc>",
    ]
    for gv in [0.0, 0.1, 0.2, 0.3]:
        y = Y(gv)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{w-right}" y2="{y:.1f}" '
            f'stroke="#ddd8cc" stroke-width="0.5"/>'
            f'<text x="{left-6}" y="{y+3:.1f}" font-size="10" fill="#6b6659" '
            f'text-anchor="end">{gv:.0%}</text>'
        )
    for gv in [0.15, 0.20, 0.25, 0.30, 0.35]:
        x = X(gv)
        parts.append(
            f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{h-bottom}" '
            f'stroke="#eeeade" stroke-width="0.5"/>'
            f'<text x="{x:.1f}" y="{h-bottom+16}" font-size="10" fill="#6b6659" '
            f'text-anchor="middle">{gv:.0%}</text>'
        )
    mx, my = sum(vols) / 4, sum(avgs) / 4
    num = sum((v-mx)*(a-my) for v, a in zip(vols, avgs, strict=True))
    den = sum((v-mx)**2 for v in vols)
    if den > 0:
        slope = num / den
        x0, x1 = min(vols) - 0.01, max(vols) + 0.01
        y0, y1 = my + slope*(x0-mx), my + slope*(x1-mx)
        parts.append(
            f'<line x1="{X(x0):.1f}" y1="{Y(y0):.1f}" x2="{X(x1):.1f}" '
            f'y2="{Y(y1):.1f}" stroke="#6b6659" stroke-width="1" '
            'stroke-dasharray="4 3"/>'
        )
    for s in SYMBOLS:
        x, y = X(pos[s]["vol"]), Y(pos[s]["avg"])
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{colors[s]}" '
            'stroke="#fff" stroke-width="1.5"/>'
            f'<text x="{x:.1f}" y="{y-13:.1f}" font-size="11" fill="{colors[s]}" '
            f'text-anchor="middle" font-weight="700">{s}</text>'
        )
    parts.append(
        f'<text x="{left+pw/2:.0f}" y="{h-6}" font-size="10" fill="#6b6659" '
        'text-anchor="middle">ETF 年化波动率 →</text>'
        f'<text x="12" y="{top+12}" font-size="10" fill="#6b6659">平均仓位</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


WINDOW_STUDIES = [
    ("510050", "W1", "w_w1", "2015-03-30", "2019-05-07", "独有"),
    ("510050", "W2", "w_w2", "2018-01-15", "2022-03-02", "独有"),
    ("510050", "A1", "w_a1", "2020-03-19", "2024-05-07", "对齐"),
    ("510050", "A2", "w_a2", "2021-09-03", "2025-10-27", "对齐"),
    ("510050", "A3", "w_a3", "2022-08-31", "2026-10-22", "对齐"),
    ("510300", "A1", "w_a1", "2020-03-19", "2024-05-07", "对齐"),
    ("510300", "A2", "w_a2", "2021-09-03", "2025-10-27", "对齐"),
    ("510300", "A3", "w_a3", "2022-08-31", "2026-10-22", "对齐"),
]
FAMILY_ORDER = ["probit", "gompertz", "logistic", "power", "exponential", "rational", "constant"]
FAMILY_CN = {"probit": "Probit", "gompertz": "Gompertz", "logistic": "Logistic",
             "power": "Power", "exponential": "Exp", "rational": "Rational", "constant": "Const"}


def _load_window_studies() -> list[dict]:
    out = []
    for sym, tag, fn, start, end, scope in WINDOW_STUDIES:
        d = _load(f"function_tuning_{sym}_{fn}.json")
        w = d["winner"]
        v = d["results"][w]
        out.append({
            "sym": sym, "tag": tag, "start": start, "end": end, "scope": scope,
            "winner": w, "score": v["score"], "perf": v["perf"],
            "plateau": v["plateau"], "cv": v["neighbor_cv"],
        })
    return out


def _svg_window_timeline(studies: list[dict], colors: dict) -> str:
    """时间轴：横轴窗口起点，纵轴函数族；两标的用实心/空心区分。"""
    w, h = 680, 300
    left, right, top, bottom = 92, 20, 18, 44
    pw, ph = w - left - right, h - top - bottom
    years = [2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023]
    fy = {f: top + (len(FAMILY_ORDER) - 1 - i) / (len(FAMILY_ORDER) - 1) * ph
          for i, f in enumerate(FAMILY_ORDER)}

    def X(date: str) -> float:
        y = int(date[:4]) + (int(date[5:7]) - 1) / 12
        return left + (y - 2015) / (2023 - 2015) * pw

    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" '
        'aria-label="跨窗口函数选择时间轴">',
        "<title>跨窗口函数选择</title>",
    ]
    for f in FAMILY_ORDER:
        y = fy[f]
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{w-right}" y2="{y:.1f}" '
            f'stroke="#ddd8cc" stroke-width="0.5"/>'
            f'<text x="{left-8}" y="{y+3:.1f}" font-size="10" fill="#6b6659" '
            f'text-anchor="end">{FAMILY_CN[f]}</text>'
        )
    for yr in years:
        x = left + (yr - 2015) / (2023 - 2015) * pw
        parts.append(
            f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{h-bottom}" '
            f'stroke="#eeeade" stroke-width="0.5"/>'
            f'<text x="{x:.1f}" y="{h-bottom+16}" font-size="10" fill="#6b6659" '
            f'text-anchor="middle">{yr}</text>'
        )
    # 对齐窗口：两标的间画连线
    for tag in ("A1", "A2", "A3"):
        pair = [s for s in studies if s["tag"] == tag]
        if len(pair) == 2:
            x = X(pair[0]["start"])
            ys = sorted(fy[s["winner"]] for s in pair)
            parts.append(
                f'<line x1="{x:.1f}" y1="{ys[0]:.1f}" x2="{x:.1f}" '
                f'y2="{ys[1]:.1f}" stroke="#6b6659" stroke-width="1" '
                'stroke-dasharray="2 2"/>'
            )
    for s in studies:
        x, y = X(s["start"]), fy[s["winner"]]
        c = colors[s["sym"]]
        if s["sym"] == "510050":
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{c}" '
                'stroke="#fff" stroke-width="1.2"/>'
            )
        else:
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{c}" '
                'stroke="#fff" stroke-width="1.2"/>'
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.2" fill="#f4f1e8"/>'
            )
        parts.append(
            f'<text x="{x+8:.1f}" y="{y-8:.1f}" font-size="9" fill="{c}">'
            f'{s["sym"][-3:]}{s["tag"]}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _legend(items: list[tuple[str, str]]) -> str:
    parts = ['<div class="legend">']
    for label, color in items:
        parts.append(f'<span><i style="background:{color}"></i>{label}</span>')
    parts.append("</div>")
    return "".join(parts)


def build_html(nav: str) -> str:
    sharpe = _load("alpha_sharpe.json")["symbols"]
    equity = _load("alpha_equity.json")["symbols"]
    etf_hold = _load("alpha_etf_hold.json")["symbols"]
    pos = _load("alpha_positions.json")["symbols"]
    rolls = _load("alpha_roll_stats.json")["symbols"]
    adj = _load("alpha_etf_adjusted.json")["symbols"]
    const_relaxed = _load("function_exploration_159915_constant_relaxed.json")

    rows, summary, const_rows = [], {}, []
    for sym in SYMBOLS:
        d = _load(f"function_tuning_{sym}_{TAG}.json")
        w = d["winner"]
        v = d["results"][w]
        p = v["perf"]
        en, zh, _ = FUNCTION_NAMES.get(w, (w.capitalize(), "", ""))
        plateau_fams = [k for k, r in d["results"].items()
                        if r.get("feasible") and r.get("plateau")]

        etf_ann = adj[sym]["ann"]  # 前复权总回报（含分红），见 alpha_etf_adjusted.json
        summary[sym] = v["score"]

        rows.append(
            "<tr>"
            f"<td><b>{sym}</b></td>"
            f"<td>{en}（{zh}）</td>"
            f"<td class='num'><b>{v['score']:.4f}</b></td>"
            f"<td class='num up'>{_pct(p['annualized_return'])}</td>"
            f"<td class='num'>{_pct(p['max_drawdown'])}</td>"
            f"<td class='num'>{p['calmar_ratio']:.2f}</td>"
            f"<td class='num'>{sharpe[sym]['sharpe']:.2f}</td>"
            f"<td class='num'>{_pct(etf_ann)}</td>"
            f"<td class='num up'>{_pct(p['annualized_return'] - etf_ann)}</td>"
            f"<td class='num'>{pos[sym]['avg']:.2%}</td>"
            f"<td class='num'>{pos[sym]['vol']:.2%}</td>"
            f"<td class='num'>{len(plateau_fams)}/7</td>"
            "</tr>"
        )

        c = d["results"]["constant"]
        if c.get("feasible"):
            const_rows.append(
                "<tr>"
                f"<td><b>{sym}</b></td>"
                f"<td class='num'>{c['params']['c']:.2f}</td>"
                f"<td class='num'>{c['score']:.4f}</td>"
                f"<td class='num'>{_pct(c['perf']['annualized_return'])}</td>"
                f"<td class='num'>{_pct(c['perf']['max_drawdown'])}</td>"
                f"<td>{en}（{zh}）</td>"
                f"<td class='num'><b>{v['score']:.4f}</b></td>"
                f"<td class='num'>{_pct(p['annualized_return'])}</td>"
                f"<td class='num'>{_pct(p['max_drawdown'])}</td>"
                "</tr>"
            )
        else:
            # 159915：回撤硬约束下无解，用放宽口径的最优（年化最高）填表并标注
            cr = const_relaxed["best"]
            crp = cr["perf"]
            const_rows.append(
                "<tr>"
                f"<td><b>{sym}</b> <span class='muted'>*</span></td>"
                f"<td class='num'>{cr['c']:.2f}</td>"
                f"<td class='num'>{cr['score']:.4f}</td>"
                f"<td class='num'>{_pct(crp['annualized_return'])}</td>"
                f"<td class='num'>{_pct(crp['max_drawdown'])}</td>"
                f"<td>{en}（{zh}）</td>"
                f"<td class='num'><b>{v['score']:.4f}</b></td>"
                f"<td class='num'>{_pct(p['annualized_return'])}</td>"
                f"<td class='num'>{_pct(p['max_drawdown'])}</td>"
                "</tr>"
            )

    ranked = " > ".join(
        f"{sym}（{score:.3f}）"
        for sym, score in sorted(summary.items(), key=lambda kv: -kv[1])
    )

    kinds = list(FUNCTION_NAMES.keys())
    matrix_rows = []
    for sym in SYMBOLS:
        d = _load(f"function_tuning_{sym}_{TAG}.json")
        cells = []
        for k in kinds:
            r = d["results"].get(k, {})
            if r.get("feasible"):
                mark = " ✓" if r.get("plateau") else " ✗"
                cells.append(
                    f"<td class='num'>{r['score']:.3f}"
                    f"<span class='muted'>{mark}</span></td>"
                )
            else:
                cells.append("<td class='num muted'>—</td>")
        matrix_rows.append(f"<tr><td><b>{sym}</b></td>{''.join(cells)}</tr>")
    matrix_head = "".join(
        f"<th class='num'>{FUNCTION_NAMES[k][0]}<br>"
        f"<span class='muted'>{FUNCTION_NAMES[k][2]}</span></th>"
        for k in kinds
    )

    pair_fig = _svg_equity_interactive(equity, etf_hold, COLORS)

    max_excess = max(
        _load(f"function_tuning_{s}_{TAG}.json")["results"][
            _load(f"function_tuning_{s}_{TAG}.json")["winner"]]["perf"]["annualized_return"]
        - adj[s]["ann"] for s in SYMBOLS
    )
    max_sharpe = max(sharpe[s]["sharpe"] for s in SYMBOLS)

    total_credit = sum(rolls[s].get("净贷记", 0) for s in SYMBOLS)
    total_debit = sum(rolls[s].get("净借记(退化ATM)", 0)
                      + rolls[s].get("净借记(不可达)", 0) for s in SYMBOLS)

    # 跨窗口函数稳定性数据
    studies = _load_window_studies()
    study_rows = "".join(
        "<tr>"
        f"<td><b>{s['sym']}</b></td>"
        f"<td>{s['tag']}</td>"
        f"<td>{s['start']}~{s['end']}</td>"
        f"<td>{s['scope']}</td>"
        f"<td><b>{s['winner']}</b></td>"
        f"<td class='num'>{s['score']:.4f}</td>"
        f"<td class='num'>{_pct(s['perf']['annualized_return'])}</td>"
        f"<td class='num'>{_pct(s['perf']['max_drawdown'])}</td>"
        f"<td class='num'>{s['cv']:.3f}</td>"
        f"<td class='num'>{'✓' if s['plateau'] else '✗'}</td>"
        "</tr>"
        for s in studies
    )
    timeline = _svg_window_timeline(studies, COLORS)
    # 对齐窗口对比（A1/A2/A3）
    align_rows = []
    for tag in ("A1", "A2", "A3"):
        pair = {s["sym"]: s for s in studies if s["tag"] == tag}
        a, b = pair["510050"], pair["510300"]
        same = a["winner"] == b["winner"]
        align_rows.append(
            "<tr>"
            f"<td><b>{tag}</b></td>"
            f"<td>{a['start']}~{a['end']}</td>"
            f"<td>{a['winner']}</td>"
            f"<td>{b['winner']}</td>"
            f"<td>{'✓ 一致' if same else '✗ 不同'}</td>"
            "</tr>"
        )
    align_table = "".join(align_rows)

    css = f"""
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:0; font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif;
  background:var(--paper); color:var(--ink); }}
{NAV_CSS}
.container {{ max-width:1180px; margin:0 auto; padding:40px 32px 64px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px;
  color:var(--accent); text-transform:uppercase; margin-bottom:12px; }}
h1 {{ font-family:Georgia,"Songti SC","Times New Roman",serif; font-size:36px;
  line-height:1.2; font-weight:700; margin:0 0 10px; }}
h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px; text-transform:uppercase;
  font-weight:600; margin:34px 0 12px; padding-bottom:8px; border-bottom:1px solid var(--ink); }}
.subtitle {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted);
  margin-bottom:28px; line-height:1.7; }}
.tldr {{ border-left:3px solid var(--accent); padding:4px 0 4px 18px; margin-bottom:28px; }}
.tldr p {{ margin:8px 0; font-size:14px; line-height:1.85; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:0;
  border-top:2px solid var(--ink); border-bottom:1px solid var(--rule); margin-bottom:28px; }}
.card {{ padding:16px 16px 18px 0; border-right:1px solid var(--rule); }}
.card:last-child {{ border-right:none; }}
.card:not(:first-child) {{ padding-left:16px; }}
.card {{ text-align:center; }}
.card .label {{
  font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:8px; }}
.card .value {{ font-size:26px; font-weight:700; line-height:1.1; }}
.card .value.up {{ color:var(--accent); }}
.card .value.down {{ color:#16705a; }}
.panel {{ margin-bottom:24px; }}
.hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:10px 0 0;
  line-height:1.7; }}
.risk {{ border-left:3px solid var(--accent); background:rgba(184,39,45,.04);
  padding:10px 14px; font-family:Arial,sans-serif; font-size:12px;
  line-height:1.7; margin-top:12px; }}
.risk.neutral {{ border-left-color:var(--muted); background:transparent; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12.5px; }}
th {{ padding:9px 8px; text-align:left; font-weight:600; border-bottom:1px solid var(--ink);
  white-space:nowrap; box-sizing:border-box; }}
th.num {{ text-align:right; }}
td {{ padding:8px; border-bottom:1px solid var(--rule); white-space:nowrap;
  box-sizing:border-box; }}
tr:hover td {{ background:rgba(184,39,45,.03); }}
td.num,th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.table-wrap {{ overflow-x:auto; border-top:1px solid var(--rule); }}
b {{ font-weight:700; }}
.up {{ color:var(--accent); }} .down,.neg {{ color:#16705a; }} .pos {{ color:var(--accent); }}
.muted {{ color:var(--muted); font-size:10px; }}
.grid2 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:20px; }}
.figure {{ background:rgba(255,255,255,.35); padding:16px 18px 10px; }}
.figure h3 {{ font-family:Arial,sans-serif; font-size:12px; font-weight:500;
  margin:0 0 4px; letter-spacing:.5px; }}
.figure p {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted);
  margin:0 0 8px; line-height:1.6; }}
.legend {{ display:flex; flex-wrap:wrap; gap:14px; margin:6px 0 2px;
  font-family:Arial,sans-serif; font-size:11px; color:var(--muted); }}
.legend span {{ display:inline-flex; align-items:center; gap:5px; }}
.legend i {{ width:10px; height:10px; border-radius:2px; display:inline-block; }}
.alpha-interactive {{ font-family:Arial,sans-serif; }}
.alpha-controls {{ display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px; }}
.alpha-tab {{ font-family:Arial,sans-serif; font-size:12px; font-weight:600;
  padding:6px 14px; border:1px solid var(--rule); background:transparent;
  color:var(--muted); cursor:pointer; border-radius:2px; }}
.alpha-tab:hover {{ border-color:var(--ink); color:var(--ink); }}
.alpha-tab.active {{ background:var(--tab-color); color:#fff; border-color:var(--tab-color); }}
.alpha-legend {{ display:flex; flex-wrap:wrap; gap:18px; margin-bottom:8px;
  font-size:11px; color:var(--muted); align-items:center; }}
.alpha-legend i {{ display:inline-block; width:22px; height:0; margin-right:6px;
  vertical-align:middle; border-top:2px solid var(--ink); }}
.alpha-legend i.dashed {{ border-top-style:dashed; border-top-color:#888780; }}
.footer {{ margin-top:36px; padding-top:16px; border-top:1px solid var(--rule);
  font-family:Arial,sans-serif; font-size:10px; color:var(--muted);
  text-align:center; font-style:italic; }}
@media (max-width:900px) {{ h1 {{ font-size:28px; }} .container {{ padding:28px 20px; }} }}
@media (max-width:640px) {{
  body {{ font-size:14px; }} .container {{ padding:22px 16px 40px; }}
  h1 {{ font-size:24px; line-height:1.3; overflow-wrap:break-word; }}
  h2 {{ font-size:12px; margin:24px 0 10px; }}
  .subtitle, .hint {{ overflow-wrap:anywhere; }}
  .cards {{ grid-template-columns:repeat(2,1fr); }}
  .card {{ padding:12px 10px 14px 0; }}
  .card:not(:first-child) {{ padding-left:10px; }}
  .card .value {{ font-size:21px; }}
  .grid2 {{ grid-template-columns:1fr; }}
  .table-wrap {{ overflow-x:auto; }}
}}
"""

    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="{FAVICON}">
<title>Short Put · Alpha</title><style>{css}</style></head><body>
{nav}
<div class="container">
<div class="kicker">Short Put · Controlled Comparison</div>
<h1>Alpha · 同起跑线下的策略超额收益检验</h1>
<div class="tldr"><p>把四个标的放到同一起跑线：在区间内让各标的 ETF 价格首尾差不超过 {TOL}，
从而剔除标的净涨跌（beta）的干扰。在同一区间、同一流程下各自调参，
比较的不再是"谁涨得多"，而是策略本身在不同标的上的表现。</p></div>

<div class="cards">
<div class="card"><div class="label">最高超额 · 510050</div>
<div class="value up">{_pct(max_excess)}</div></div>
<div class="card"><div class="label">最佳标的</div><div class="value">510050</div></div>
<div class="card"><div class="label">净贷记移仓</div>
<div class="value">{total_credit}/{total_credit+total_debit}</div></div>
<div class="card"><div class="label">最高夏普 · 510050</div>
<div class="value">{max_sharpe:.2f}</div></div>
</div>

<div class="panel"><h2>实验设计</h2>
<p class="hint">一次性实验 · 生成于 {date.today().isoformat()} · 不随常规报告流程更新</p>
<div class="risk">
<b>区间选择</b>：{WINDOW}，{DAYS} 个交易日（约 3.6 年）。
以期权数据的共同交易日（2022-09-19 起）为基准，取 ETF 收盘价首尾差 ≤{TOL} 的最长区间。
各标的<未复权>首尾差：510050 +1.45%、510300 −1.89%、510500 +1.80%、159915 −0.08%。
<br><b>口径分离</b>：区间与策略回测均用未复权价（策略运行的价格口径，自洽）；
而 ETF 持有对照收益用前复权价（含分红再投资，是持有者的真实总回报）。
前复权后首尾差为 +5%~+8%（分红贡献），因此"排除 beta"指策略价格路径的净涨跌被抵消，
不代表 ETF 持有者没有获得市场收益——这部分已在超额计算中扣除。
</div>
<div class="risk neutral">
<b>调参口径</b>：四标的均用 v2 平原优先逻辑在该区间内重新调参；
参考价取该区间 ETF 收盘价中位数（无前视）；不沿用现有主方案参数。<br>
<b>不做什么</b>：这不是 Jensen 回归 alpha（未做收益对市场的回归），
而是通过区间设计控制 beta。区间内路径波动差异仍然保留——那是卖沽策略的收益来源，不是要剔除的噪声。
</div>
</div>

<div class="panel"><h2>结果 · 四标的对比</h2>
<p class="hint">各标的自身的平原最优方案 · 综合分 = g(r)×h(dd) · 分数越高越好
· ETF 年化用前复权价（已含分红再投资）· 超额 = 策略年化 − ETF 年化</p>
<div class="table-wrap"><table><thead><tr>
<th>标的</th><th>胜出函数</th><th class="num">综合分</th>
<th class="num">策略年化</th><th class="num">最大回撤</th><th class="num">卡玛</th>
<th class="num">夏普</th><th class="num">ETF 年化</th><th class="num">超额</th>
<th class="num">平均仓位</th><th class="num">ETF 波动</th><th class="num">平原族数</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<div class="risk"><b>综合分排序</b>：{ranked}。
排序与全样本口径一致——即便剔除标的净涨跌，510050 仍然领先。
各标的策略均显著跑赢买入持有 ETF：510050 超额 +14.53pp、510300 +8.57pp、
510500 +2.16pp、159915 +5.89pp（ETF 收益用前复权价，已含分红）。
</div>
<h2 style="font-size:12px;margin-top:24px">策略 vs 持有 · 权益走势</h2>
<p class="hint">点选标的切换 · 归一化 = 100 · 实线策略、虚线买入持有 ETF</p>
<div class="figure">{pair_fig}</div>
</div>

<div class="panel"><h2>机制 · 波动率与仓位形态</h2>
<p class="hint">为什么 510050 收益最高、回撤最小？下图给出答案：
低波动允许高仓位，且仓位几乎不随价格变化。</p>
<div class="grid2">
<div class="figure"><h3>仓位形态：x = 现价 / 参考价</h3>
<p>510050 的幂律曲线几乎水平（近恒定仓位）；
510500/159915 的 Gompertz 在高位快速衰减——这是降回撤的代价。</p>
{_svg_positions(pos, COLORS)}
{_legend([(s, COLORS[s]) for s in SYMBOLS])}
</div>
<div class="figure"><h3>波动率越低 → 平均仓位越高</h3>
<p>横轴 ETF 年化波动率，纵轴策略平均仓位，虚线为线性趋势。
510050 位于左下角（低波动 + 高仓位）是最有利位置。
159915 略偏离趋势线（波动率最高但仓位 11.63% > 510500 的 7.55%）——
这是函数形态差异：510500 的 Gompertz 在高位快速衰减压低了平均仓位，并非波动率规律失效。</p>
{_svg_scatter(pos, COLORS)}
</div>
</div>
<div class="risk"><b>机制</b>：510050 波动率最低（15.73%），因此可以承受最高仓位
（28.25%，且波动范围仅 27%~30%），在几乎不掉仓的情况下持续收权利金，
年化 +16.62%、回撤却只有 −18.63%。高波动标的无法这样参与——
159915 波动率 33.19%，动态方案也只能把平均仓位压到 11.63%，回撤仍达 −39.33%。</div>
</div>

<div class="panel"><h2>对照 · 固定比例仓位</h2>
<p class="hint">如果不用动态函数、只按固定比例开仓会怎样？
各标的取其固定比例的最优 c（在同样回撤约束下调出）——这是"动态调仓有没有用"的直接检验。</p>
<div class="table-wrap"><table><thead><tr>
<th>标的</th><th class="num">固定 c</th><th class="num">固定分</th>
<th class="num">固定年化</th><th class="num">固定回撤</th>
<th>动态函数</th><th class="num">动态分</th>
<th class="num">动态年化</th><th class="num">动态回撤</th>
</tr></thead><tbody>{''.join(const_rows)}</tbody></table></div>
<p class="hint" style="margin-top:8px">* 159915 在回撤硬约束（−50%）下所有固定比例均亏损，
表中数值为放宽回撤约束后全网格年化最高者（c=0.15，年化 −11.24%、回撤 −49.68%），
其综合分为 0（收益非正），与其他标的的正式最优解口径不同，仅供对照。</p>
<div class="risk">
<b>结论</b>：低波动标的（510050/510300）用固定仓位就能获得接近动态方案的收益——
510050 固定 25% 甚至回撤更小（−16.24% vs −18.63%），说明动态调仓在此并非必需。<br>
高波动标的则相反：159915 所有固定比例均亏损（放宽回撤后最优仍为 −11.24%），
510500 固定仓位回撤 −42.56%，
动态 gompertz 把它压到 −25.49%。<b>动态调仓的核心价值是降回撤，而不是提高收益。</b>
</div>
</div>

<div class="panel"><h2>机制 · 净贷记移仓约束</h2>
<p class="hint">函数定下限决定开多少张；净贷记约束决定移仓用哪个行权价（新仓权利金 ≥ 平旧仓成本）。
移仓时函数下限作为 min_collateral_ratio 传入 select_roll，
两个约束同时生效。</p>
<div class="risk">
实测：四标的各 45 笔移仓，<b>{total_credit} 笔全部净贷记成功、零退化</b>
（另各有 1 笔为区间末 FINAL CLOSE）。
净借记兜底一次都没触发——移仓现金流始终净流入，这是权益得以持续累积的直接原因。<br>
限定：该区间首尾价格相同、中间剧烈波动，新旧合约权利金水平相近，净贷记容易满足；
极端单边行情下的表现不能由此推断。
</div>
</div>

<div class="panel"><h2>各函数族表现</h2>
<p class="hint">单元格为综合分 · ✓ 平原合格 / ✗ 孤峰 · — 无可行解</p>
<div class="table-wrap"><table><thead>
<tr><th>标的</th>{matrix_head}</tr></thead>
<tbody>{''.join(matrix_rows)}</tbody></table></div>
<p class="hint" style="margin-top:12px">510050 的 7 个函数族全部平原合格且分数接近（0.71~0.72）——
这段区间的形态对函数选择不敏感；159915 只有 2 个族平原合格，形态适配度明显更低。</p>
</div>

<div class="panel"><h2>稳健性 · 跨区间的函数一致性</h2>
<p class="hint">同标的换区间、首尾价格仍对齐（≤±2%），最优函数会不会变？
1000 交易日（约 4.1 年）窗口 · 8 组独立调参 · 全部为平原解 · 不用于主方案。</p>
<div class="figure"><h3>时间轴 · 各窗口选出的函数</h3>
<p>横轴为窗口起点，纵轴为函数族；实心点 = 510050，带内芯点 = 510300。
对齐窗口（A1/A2/A3）两标的之间用虚线连接——连线越短表示函数越一致。</p>
{timeline}
{_legend([("510050（实心）", COLORS["510050"]), ("510300（内芯）", COLORS["510300"])])}
</div>
<div class="table-wrap" style="margin-top:16px"><table><thead><tr>
<th>标的</th><th>窗</th><th>区间</th><th>类型</th><th>winner</th>
<th class="num">综合分</th><th class="num">年化</th><th class="num">回撤</th>
<th class="num">CV</th><th class="num">平原</th>
</tr></thead><tbody>{study_rows}</tbody></table></div>
<p class="hint" style="margin-top:8px">W3（2019-02~2023-04）因单次回测耗时超 50 分钟未完成；
它与 A1 重叠约 75%，对结论无实质影响。510300 在 W1/W2 期间无期权数据，无法参与。</p>
<h3 style="font-family:Arial,sans-serif;font-size:12px;
margin:20px 0 6px">对齐窗口 · 两标的横向对比</h3>
<div class="table-wrap"><table><thead><tr>
<th>窗</th><th>区间</th><th>510050</th><th>510300</th><th>一致性</th>
</tr></thead><tbody>{align_table}</tbody></table></div>
<div class="risk" style="margin-top:16px">
<b>510050 高度稳定、但有时间段分界</b>：W1/W2（起点 2015/2018）都是 Gompertz，
A1/A2/A3（起点 2020/2021/2022）都是 Probit——段内 100% 一致，切换点在 2018~2020 之间。<br>
<b>510300 不稳定</b>：三个对齐窗口选出三种不同 S 型（Probit → Gompertz → Logistic），
且全部平原合格（CV 0.014~0.058）——不是调参失败，
是几个 S 型之间分数曲面平缓，微幅领先就会换冠军。<br>
<b>跨标的</b>：A1 同为 Probit，A2/A3 均不同——标的特性确实影响函数选择。<br>
<b>限定</b>：相邻窗口共享约 80% 交易日，这 8 组并非独立样本；
结论仅说明"起点扰动下 510050 的选择更稳、510300 更飘"。
</div>
</div>

<div class="panel"><h2>结论与局限</h2>
<div class="risk">
<b>结论</b>：排除标的净涨跌后，510050 仍是最佳标的——年化 +16.62%、回撤 −18.63%、
卡玛 0.89、夏普 2.02、7 族全部平原；159915 最弱（分数 0.350、回撤 −39.33%、仅 2 族平原）。
<br>根本原因不是参数调得更巧，而是<b>低波动率允许高仓位参与，同时回撤可控</b>——
510050 平均仓位 28.25% 且几乎不随价格变化，其他标的或因高波动被迫低仓、
或因函数形态在高位快速减仓。标的自身的价格特性决定了策略上限。
</div>
<div class="risk neutral">
<b>局限</b>：① 仅一个区间，未做区间稳健性对照；② 首尾价格相同不等于路径相同，
高波动标的依然经历深回撤，策略差异部分来自波动本身；
③ 策略权益曲线峰度极高（64~515），正态假设失效——夏普 2.02 会高估风险调整表现，
DSR 校正后各标的不显著，不要把夏普当作显著性证据；
④ 权益曲线用市值口径 equity_mtm，与全站报告一致；区间末强平仍可能造成末端回撤；
⑤ 样本内调参，本页结果不构成样本外验证；
⑥ 结果既不改变注册表也不改变主方案，仅供方法学参考。
</div>
</div>
</div></body></html>"""


if __name__ == "__main__":
    OUTPUT.write_text(build_html(build_nav("alpha")), encoding="utf-8")
    print(f"Alpha 页已生成: {OUTPUT}")
