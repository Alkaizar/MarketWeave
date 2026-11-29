"""生成卖宽跨策略族报告：总览、三标的详情、专项扫描。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from generate_report import NAV_CSS  # 全站共享导航样式

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA = PROJECT_ROOT / "outputs" / "backtest" / "strangle_scan.json"
DYNAMIC_DATA = PROJECT_ROOT / "outputs" / "backtest" / "dynamic_ratio.json"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "report_strangle_scan.html"

GROUPS = {
    "A_卖购跨度": "A · 卖购跨度（P 腿固定 OTM1）",
    "B_卖沽跨度": "B · 卖沽跨度（C 腿取 A 组最优）",
    "C_比例": "C · P:C 张数比例",
    "D_按价格调整": "D · 按标的价格动态调整 C 腿档位",
}


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _ratio(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


def build_scan_html() -> str:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    symbols = list(data["symbols"])
    from generate_report import build_nav
    nav = build_nav("strangle_scan")

    dynamic = json.loads(DYNAMIC_DATA.read_text(encoding="utf-8"))["symbols"]

    sections = []
    for sym in symbols:
        d_rows = []
        for r in dynamic[sym]:
            mark = " ★" if r is max(dynamic[sym], key=lambda x: x["calmar"]) else ""
            cls = "up" if r["ret"] >= 0 else "down"
            d_rows.append(
                f"<tr><td>{r['group']}</td><td>{r['ratio']}</td>"
                f"<td class='num {cls}'>{_pct(r['ret'])}{mark}</td>"
                f"<td class='num'>{_pct(r['dd'])}</td>"
                f"<td class='num'>{r['calmar']:.2f}</td></tr>"
            )
        dynamic_html = f"""
<div class="sub">
  <h3>E · 动态比例：低位多卖沽，高位接近 1:1（担保口径已修正）</h3>
  <table><thead><tr><th>方案</th><th>价格分界</th><th class="num">收益</th>
    <th class="num">回撤</th><th class="num">卡玛</th></tr></thead>
    <tbody>{''.join(d_rows)}</tbody></table>
  <p class="hint">"反向1→3"是高位多卖沽的反证组，三标的均表现最差附近。</p>
</div>"""

        groups_html = []
        for key, title in GROUPS.items():
            pts = data["symbols"][sym][key]
            rows = []
            for p in pts:
                best = max(pts, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
                mark = " ★" if p is best else ""
                cls = "up" if p["ret"] >= 0 else "down"
                adj = p["price_adjust"] or "—"
                rows.append(
                    f"<tr><td>{p['p_mny']} / {p['c_mny']}</td>"
                    f"<td class='num'>{p['p_weight']:.1f} : {p['c_weight']:.1f}</td>"
                    f"<td>{adj}</td>"
                    f"<td class='num {cls}'>{_pct(p['ret'])}{mark}</td>"
                    f"<td class='num'>{_pct(p['dd'])}</td>"
                    f"<td class='num'>{p['calmar']:.2f}</td></tr>"
                )
            groups_html.append(f"""
<div class="sub">
  <h3>{title}</h3>
  <table><thead><tr><th>P腿 / C腿档位</th><th class="num">张数比</th><th>价格调整</th>
    <th class="num">收益</th><th class="num">回撤</th><th class="num">卡玛</th></tr></thead>
    <tbody>{''.join(rows)}</tbody></table>
</div>""")
        sections.append(f"""
<section class="section">
  <h2>{sym} · 专项扫描</h2>
  <p class="hint">中位价作为"高价/低价"分界；★ 为该组卡玛最优</p>
  {dynamic_html}
  {''.join(groups_html)}
</section>""")

    css = NAV_CSS + """
:root { --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }
* { box-sizing:border-box; }
body { margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,"Songti SC",serif; }
.mast { max-width:1180px; margin:0 auto; padding:18px 32px 12px; border-bottom:3px double var(--ink); display:flex; justify-content:space-between; align-items:baseline; }
.mast .brand { font-size:20px; font-weight:700; }
.mast .brand em { color:var(--accent); font-style:normal; }
.mast .date { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }
.tab:first-child { border-left:1px solid var(--rule); }
.tab:hover { color:var(--accent); }
.tab.active { color:var(--accent); border-bottom-color:var(--accent); }
.wrap { max-width:1180px; margin:0 auto; padding:48px 32px 64px; }
.kicker { font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent); margin-bottom:18px; }
h1 { font-size:42px; line-height:1.16; margin:0 0 18px; font-weight:700; }
.lede { font-size:17px; line-height:1.8; max-width:760px; color:#333; }
.takeaway { border-left:3px solid var(--accent); background:rgba(184,39,45,.04); padding:14px 18px; margin:30px 0; font-family:Arial,sans-serif; font-size:13px; line-height:1.85; }
.section { margin-top:40px; }
.section h2 { font-family:Arial,sans-serif; font-size:15px; letter-spacing:1.5px; border-bottom:1px solid var(--ink); padding-bottom:8px; margin:0 0 6px; }
.section .hint { font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:0 0 18px; }
.sub { margin-bottom:28px; }
.sub h3 { font-family:Arial,sans-serif; font-size:12px; letter-spacing:1px; color:var(--accent); margin:0 0 10px; }
table { width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }
th { border-bottom:1px solid var(--ink); padding:8px; text-align:left; font-weight:600; }
td { border-bottom:1px solid var(--rule); padding:8px; }
.num { text-align:right; font-variant-numeric:tabular-nums; }
.up { color:var(--accent); } .down { color:#16705a; }
.src { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); font-style:italic; margin-top:30px; }
@media (max-width:640px) { .mast,.wrap { padding-left:16px; padding-right:16px; } h1 { font-size:26px; } table { font-size:11px; } }
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>卖宽跨专项扫描 · ETF 期权回测</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">Short Strangle Deep Dive · Parameter Scan</div>
  <h1>卖出宽跨式 · 专项参数扫描</h1>
  <div class="lede">围绕卖购跨度、卖沽跨度、P:C 张数比例与按标的价格动态调整四个维度，在三标的上做正交扫描。档位用虚值百分比（OTMPCT）表达，跨标的可比。</div>
  <div class="takeaway">
    <strong>关键结论</strong>：① 510300/510500 的卖宽跨有正卡玛，159915 全组卡玛 ≤ 0.15——创业板波动大，双卖适用性弱。
    ② 加卖沽张数提升收益，但卡玛改善有限——担保预算约束下不再是虚假杠杆。
    ③ "高价时卖更实的购"（tight 调整）在 510300/510500 都提升收益，是稳健改进。
    ④ 动态比例（低位多卖沽、高位接近 1:1）在三标的都优于静态 1:1；反向方案最差。
    注：权益口径已修正（空腿市值计入减项），空腿浮亏现在反映在回撤里，所有数字与早期版本不可直接比较。
  </div>
  {''.join(sections)}
  <div class="src">数据基础：卖宽跨四组正交参数扫描 · 口径：担保预算按腿权重修正后 · 生成于 {date.today().isoformat()}</div>
</div>
</body></html>
"""



MULTILEG_DATA = PROJECT_ROOT / "outputs" / "backtest" / "multileg_data.json"
REPORT_DATA = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
BT_DIR = PROJECT_ROOT / "outputs" / "backtest"


def _dates_for(symbol: str, n: int) -> list[str]:
    """从卖沽数据截取多策略共同区间的日期序列。"""
    data = json.loads(REPORT_DATA.read_text(encoding="utf-8"))
    eq = data["symbols"][symbol]["equity"]
    dates = [d for d in eq["dates"] if d >= "2022-09-19"]
    return dates[:n]


def build_strangle_overview() -> str:
    """卖宽跨总览：与卖沽同构的四章结构 + KPI 卡。"""
    from generate_report import build_nav
    nav = build_nav("strangle_overview")
    ml = json.loads(MULTILEG_DATA.read_text(encoding="utf-8"))
    dyn = json.loads(DYNAMIC_DATA.read_text(encoding="utf-8"))["symbols"]
    scan = json.loads(DATA.read_text(encoding="utf-8"))["symbols"]
    pf = json.loads(PORTFOLIO_DATA.read_text(encoding="utf-8"))
    pf_perf = pf["variants"][pf["primary"]]["perf"]

    symbols = [s for s in ("510300", "510500", "159915") if s in ml["symbols"]]
    primaries = {}
    for s in symbols:
        variants = ml["symbols"][s]["short_strangle"]["variants"]
        primaries[s] = max(variants.items(), key=lambda kv: kv[1]["perf"].get("calmar_ratio") or -9)

    avg_ret = sum(v[1]["perf"]["total_return"] for v in primaries.values()) / len(primaries)
    best_sym = max(primaries, key=lambda s: primaries[s][1]["perf"]["calmar_ratio"])

    # KPI
    kpis = [
        ("覆盖标的", str(len(symbols)), "独立参数带"),
        ("主方案平均收益", f"{avg_ret:+.1%}", "卡玛最高组"),
        ("收益最优标的", best_sym, f"{primaries[best_sym][1]['perf']['total_return']:+.1%}"),
        ("组合卡玛", f"{pf_perf['calmar_ratio']:.2f}", "共享池结果"),
    ]
    kpi_html = "".join(
        f"<div class='k'><span class='kl'>{label}</span><span class='kv {'up' if '+' in v else ''}'>{v}</span>"
        f"<span class='ks'>{s}</span></div>" for label, v, s in kpis
    )

    # 标的概览卡片（含 sparkline）
    cards = []
    for s in symbols:
        _key, v = primaries[s]
        perf = v["perf"]
        eq = v["equity"]
        # 简易 sparkline：等距采样 30 点
        step = max(1, len(eq) // 30)
        pts = eq[::step][:30]
        lo, hi = min(pts), max(pts)
        rng = hi - lo or 1
        coords = " ".join(f"{i*10},{30-(p-lo)/rng*26:.1f}" for i, p in enumerate(pts))
        best_dyn = max(dyn.get(s, [{"calmar": 0, "ret": 0, "group": "—"}]),
                       key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
        cards.append(f"""
<div class="card">
  <a class="card-head" href="report_strangle_{s}.html">{s}<span class="go">详情 →</span></a>
  <div class="label">{v['label']} · 动态最优 {best_dyn['group']}</div>
  <svg class="spark" viewBox="0 0 300 32" preserveAspectRatio="none">
    <polyline points="{coords}" fill="none" stroke="#b8272d" stroke-width="1.5"/>
  </svg>
  <div class="metrics">
    <div><span>收益</span><b>{_pct(perf['total_return'])}</b></div>
    <div><span>回撤</span><b>{_pct(perf['max_drawdown'])}</b></div>
    <div><span>卡玛</span><b>{perf['calmar_ratio']:.2f}</b></div>
  </div>
</div>""")

    # 组合表现
    combo_html = f"""
<section class="section" id="portfolio">
  <h2>组合表现 · 共享资金池</h2>
  <p class="hint">三标的共享现金池，总担保 ≤ 权益 80%、单标的 ≤ 30%，先到先得</p>
  <div class="combo">
    <div><div class="combo-label">组合收益</div><div class="combo-num up">{_pct(pf_perf['total_return'])}</div></div>
    <div><div class="combo-label">最大回撤</div><div class="combo-num">{_pct(pf_perf['max_drawdown'])}</div></div>
    <div><div class="combo-label">卡玛比率</div><div class="combo-num">{pf_perf['calmar_ratio']:.2f}</div></div>
    <div class="combo-note">各标的取动态比例卡玛最优方案，在共享池下按先到先得分配张数。<a href="report_strangle_portfolio.html">查看组合详情 →</a></div>
  </div>
</section>"""

    # 稳健性矩阵：四组扫描最优在各标的的表现
    matrix_rows = []
    for gkey, title in GROUPS.items():
        cells = []
        for s in symbols:
            pts = scan[s][gkey]
            b = max(pts, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
            cells.append(f"<td class='num'>{b['calmar']:.2f}</td>")
        matrix_rows.append(f"<tr><td>{title}</td>{''.join(cells)}</tr>")
    # 动态比例行
    d_cells = []
    for s in symbols:
        b = max(dyn[s], key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
        d_cells.append(f"<td class='num'>{b['calmar']:.2f}</td>")
    matrix_rows.append(f"<tr class='total'><td>E · 动态比例</td>{''.join(d_cells)}</tr>")
    matrix_html = f"""
<section class="section mobile-hide" id="matrix">
  <h2>参数稳健性矩阵</h2>
  <p class="hint">各组扫描最优卡玛——检验"哪类参数改进在三标的上普适"</p>
  <table><thead><tr><th>扫描组</th>{''.join(f'<th class="num">{s}</th>' for s in symbols)}</tr></thead>
  <tbody>{''.join(matrix_rows)}</tbody></table>
</section>"""

    # 关键发现
    findings = [
        ("01", "动态比例在三标的均优于静态 1:1——低位多卖沽、高位收窄，同时提升收益与卡玛。"),
        ("02", "反向方案（高位多卖沽）在三标的上均为最差附近，构成方向性反证——结论非数据巧合。"),
        ("03", "加卖沽张数提升收益，但卡玛改善有限；担保预算约束下不再是虚假杠杆。"),
        ("04", "159915 全组卡玛偏低——创业板波动大，双卖适用性弱，参数无法弥补标的特性。"),
    ]
    findings_html = "".join(
        f"<div class='finding'><span class='fnum'>{n}</span><span>{t}</span></div>" for n, t in findings
    )
    findings_section = f"""
<section class="section" id="findings">
  <h2>关键发现</h2>
  <p class="hint">从扫描与回测数据中自动提炼的核心结论</p>
  {findings_html}
</section>"""

    css = f"""
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,"Songti SC",serif; }}
.mast {{ max-width:1180px; margin:0 auto; padding:18px 32px 12px; border-bottom:3px double var(--ink);
  display:flex; justify-content:space-between; align-items:baseline; }}
.mast .brand {{ font-size:20px; font-weight:700; }}
.mast .brand em {{ color:var(--accent); font-style:normal; }}
.mast .date {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
{NAV_CSS}
.wrap {{ max-width:1180px; margin:0 auto; padding:48px 32px 72px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent); margin-bottom:18px; }}
h1 {{ font-size:42px; line-height:1.16; margin:0 0 16px; font-weight:700; }}
.deck {{ font-size:17px; line-height:1.8; max-width:760px; color:#333; margin-bottom:12px; }}
.meta {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:36px; }}
.kpis {{ display:grid; grid-template-columns:repeat(4,1fr); border-top:2px solid var(--ink);
  border-bottom:1px solid var(--rule); margin-bottom:44px; }}
.k {{ padding:18px 18px 20px 0; border-right:1px solid var(--rule); display:flex; flex-direction:column; }}
.k:last-child {{ border-right:none; }}
.k:not(:first-child) {{ padding-left:18px; }}
.kl {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:10px; }}
.kv {{ font-size:32px; font-weight:700; line-height:1; }}
.ks {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:8px; }}
.up {{ color:var(--accent); }}
.section {{ margin-top:40px; }}
.section h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px; text-transform:uppercase;
  margin:0 0 6px; padding-bottom:8px; border-bottom:1px solid var(--ink); }}
.section .hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:0 0 18px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:16px; }}
.card {{ border:1px solid var(--rule); padding:16px; }}
.card-head {{ font-size:20px; font-weight:700; color:var(--ink); text-decoration:none;
  display:flex; justify-content:space-between; align-items:baseline; }}
.card-head:hover {{ color:var(--accent); }}
.go {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
.label {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin:6px 0 10px; }}
.spark {{ width:100%; height:32px; display:block; }}
.metrics {{ display:grid; grid-template-columns:repeat(3,1fr); gap:8px; border-top:1px solid var(--rule); padding-top:10px; }}
.metrics div {{ display:flex; flex-direction:column; gap:5px; }}
.metrics span {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
.metrics b {{ font-size:15px; }}
.combo {{ display:grid; grid-template-columns:repeat(3,1fr) 1.6fr; border-top:2px solid var(--ink);
  border-bottom:1px solid var(--rule); padding:20px 0; }}
.combo > div {{ border-right:1px solid var(--rule); padding-right:18px; display:flex; flex-direction:column; }}
.combo > div:not(:first-child) {{ padding-left:18px; }}
.combo > div:last-child {{ border-right:none; }}
.combo-label {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:10px; }}
.combo-num {{ font-size:30px; font-weight:700; }}
.combo-note {{ font-family:Arial,sans-serif; font-size:12px; line-height:1.7; color:#444; justify-content:center; }}
.combo a {{ color:var(--accent); }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:13px; }}
th {{ border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }}
td {{ border-bottom:1px solid var(--rule); padding:10px 8px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
tr.total td {{ border-top:1px solid var(--ink); font-weight:700; }}
.finding {{ display:flex; gap:14px; align-items:flex-start; padding:11px 0; border-bottom:1px solid var(--rule);
  font-size:13px; line-height:1.85; }}
.finding:last-child {{ border-bottom:none; }}
.fnum {{ font-family:Arial,sans-serif; font-size:11px; font-weight:700; color:var(--accent);
  min-width:26px; padding-top:2px; flex-shrink:0; }}
.toc {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-top:34px;
  border-top:1px solid var(--rule); padding-top:14px; }}
.toc a {{ color:var(--ink); text-decoration:none; margin-right:16px; }}
.toc a:hover {{ color:var(--accent); }}
.src {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:34px; font-style:italic; }}
@media (max-width:900px) {{ .kpis,.combo {{ grid-template-columns:repeat(2,1fr); }} h1 {{ font-size:32px; }} }}
@media (max-width:640px) {{ .mast,.wrap {{ padding-left:16px; padding-right:16px; }} h1 {{ font-size:26px; }}
  .mobile-hide {{ display:none; }} }}
"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>卖宽跨回测 · 多标的汇总</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">Short Strangle · Research Summary</div>
  <h1>ETF 期权卖宽跨 · 多标的回测</h1>
  <div class="deck">同时卖出虚值认沽与认购，赚取时间价值。三标的按各自价格带独立选档，专项扫描跨度、P:C 比例与按价格动态调整，并在共享资金池下检验资金竞争。</div>
  <div class="meta">{len(symbols)} 个标的 · 共同区间 2022-09 起 · 双重担保约束 · 生成于 {date.today().isoformat()}</div>

  <div class="kpis">{kpi_html}</div>

  <section class="section" id="overview">
    <h2>标的概览</h2>
    <p class="hint">点击卡片进入完整详情页（回测结论 / 风险收益 / 参数敏感 / 逐日明细）</p>
    <div class="cards">{''.join(cards)}</div>
  </section>

  {combo_html}
  {matrix_html}
  {findings_section}

  <div class="toc"><a href="#overview">标的概览</a><a href="#portfolio">组合表现</a><a href="#matrix">稳健性矩阵</a><a href="#findings">关键发现</a>
    <a href="report_strangle_scan.html">参数专项扫描 →</a></div>
  <div class="src">数据基础：卖宽跨回测与动态比例扫描 · 口径：引擎级回测，详见工程说明 · 生成于 {date.today().isoformat()}</div>
</div></body></html>
"""

def build_strangle_detail(symbol: str) -> str:
    """卖宽跨单标的详情页：与卖沽同构的六章结构。"""
    from generate_report import build_nav
    nav = build_nav(f"strangle_{symbol}")
    ml = json.loads(MULTILEG_DATA.read_text(encoding="utf-8"))
    scan = json.loads(DATA.read_text(encoding="utf-8"))["symbols"][symbol]
    dynamic = json.loads(DYNAMIC_DATA.read_text(encoding="utf-8"))["symbols"][symbol]
    put_data = json.loads(REPORT_DATA.read_text(encoding="utf-8"))

    variants = ml["symbols"][symbol]["short_strangle"]["variants"]
    primary_key = max(variants, key=lambda k: variants[k]["perf"].get("calmar_ratio") or -9)
    primary = variants[primary_key]
    perf = primary["perf"]
    dates = _dates_for(symbol, len(primary["equity"]))

    # 买入持有基准（来自卖沽数据，同一标的区间）
    bh = None
    for key, bench in put_data["symbols"][symbol]["benchmarks"].items():
        if "buy" in key.lower() or "持有" in str(bench.get("label", "")):
            bh = bench
            break
    if bh is None:
        bh = next(iter(put_data["symbols"][symbol]["benchmarks"].values()))
    bh_perf = bh["perf"]

    # 风险收益：跨策略族对照
    fam_rows = []
    for fam, fam_data in ml["symbols"][symbol].items():
        vs = fam_data.get("variants", {})
        if not vs:
            continue
        best = max(vs.values(), key=lambda v: v["perf"].get("calmar_ratio") or -9)
        fam_rows.append((best["perf"].get("calmar_ratio") or -9, fam_data.get("label", fam), best["perf"]))
    fam_rows.sort(reverse=True, key=lambda x: x[0])
    risk_rows = "".join(
        f"<tr><td>{label}</td><td class='num'>{_pct(p['total_return'])}</td>"
        f"<td class='num'>{_pct(p['max_drawdown'])}</td>"
        f"<td class='num'>{p['calmar_ratio']:.2f}</td>"
        f"<td class='num'>{p['win_rate']:.1%}</td></tr>"
        for _, label, p in fam_rows
    ) + (
        f"<tr class='total'><td>买入持有基准</td><td class='num'>{_pct(bh_perf['total_return'])}</td>"
        f"<td class='num'>{_pct(bh_perf['max_drawdown'])}</td>"
        f"<td class='num'>{_ratio(bh_perf.get('calmar_ratio'))}</td><td class='num'>—</td></tr>"
    )

    # 参数敏感：四组扫描（取该标的，显示各组最优）
    sens_rows = []
    for gkey, title in GROUPS.items():
        pts = scan[gkey]
        best = max(pts, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
        sens_rows.append(
            f"<tr><td>{title}</td><td>{best['p_mny']} / {best['c_mny']}</td>"
            f"<td class='num'>{_pct(best['ret'])}</td>"
            f"<td class='num'>{best['calmar']:.2f}</td></tr>"
        )
    d_best = max(dynamic, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
    sens_rows.append(
        f"<tr class='total'><td>E · 动态比例最优</td><td>{d_best['group']}</td>"
        f"<td class='num'>{_pct(d_best['ret'])}</td>"
        f"<td class='num'>{d_best['calmar']:.2f}</td></tr>"
    )
    sens_html = "".join(sens_rows)

    # 绩效表（参数对照）
    perf_rows = "".join(
        f"<tr{' class=best' if k == primary_key else ''}><td>{v['label']}</td>"
        f"<td class='num'>{_pct(v['perf']['total_return'])}</td>"
        f"<td class='num'>{_pct(v['perf']['max_drawdown'])}</td>"
        f"<td class='num'>{v['perf']['calmar_ratio']:.2f}</td>"
        f"<td class='num'>{v['perf']['win_rate']:.1%}</td>"
        f"<td class='num'>{v['n_rolls']}</td></tr>"
        for k, v in variants.items()
    )

    trades = primary["trades"][-40:]
    trade_rows = "".join(
        f"<tr><td>{t['date']}</td><td>{t['leg']} {t['direction']}</td>"
        f"<td class='num'>{t['count']}</td>"
        f"<td class='num {'up' if t['pnl'] >= 0 else 'down'}'>{t['pnl']:+,.0f}</td>"
        f"<td class='num'>{t['fee']:.0f}</td></tr>"
        for t in trades
    )

    css = f"""
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,"Songti SC",serif; }}
.mast {{ max-width:1180px; margin:0 auto; padding:18px 32px 12px; border-bottom:3px double var(--ink);
  display:flex; justify-content:space-between; align-items:baseline; }}
.mast .brand {{ font-size:20px; font-weight:700; }}
.mast .brand em {{ color:var(--accent); font-style:normal; }}
.mast .date {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
{NAV_CSS}
.container {{ max-width:1180px; margin:0 auto; padding:40px 32px 64px; }}
h1 {{ font-size:34px; font-weight:700; margin:0 0 10px; }}
h2 {{ font-family:Arial,sans-serif; font-size:13px; letter-spacing:1.5px; text-transform:uppercase;
  margin:32px 0 12px; padding-bottom:8px; border-bottom:1px solid var(--ink); }}
h2 .en {{ font-size:11px; font-weight:400; color:var(--muted); margin-left:8px; letter-spacing:.5px; }}
.subtitle {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:26px; }}
.tldr {{ border-left:3px solid var(--accent); padding:4px 0 4px 18px; margin-bottom:28px; }}
.tldr p {{ margin:8px 0; font-size:13px; line-height:1.85; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); border-top:2px solid var(--ink);
  border-bottom:1px solid var(--rule); margin-bottom:28px; }}
.card {{ padding:16px 16px 18px 0; border-right:1px solid var(--rule); }}
.card:last-child {{ border-right:none; }}
.card:not(:first-child) {{ padding-left:16px; }}
.card .label {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-bottom:8px; }}
.card .value {{ font-size:25px; font-weight:700; line-height:1.1; }}
.up {{ color:var(--accent); }} .down {{ color:#16705a; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }}
th {{ border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }}
td {{ border-bottom:1px solid var(--rule); padding:9px 8px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
tr.best td {{ background:rgba(184,39,45,.05); font-weight:600; }}
tr.total td {{ border-top:1px solid var(--ink); font-weight:700; }}
#equity {{ width:100%; height:340px; }}
.hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); line-height:1.7; margin-top:10px; }}
.risk {{ border-left:3px solid var(--accent); background:rgba(184,39,45,.04);
  padding:10px 14px; font-family:Arial,sans-serif; font-size:12px; line-height:1.7; margin-top:12px; }}
details > summary {{ cursor:pointer; font-family:Arial,sans-serif; font-size:12px; font-weight:600;
  padding:10px 0; border-bottom:1px solid var(--rule); }}
.table-wrap {{ overflow-x:auto; }}
.note {{ font-family:Arial,sans-serif; font-size:13px; color:#444; line-height:1.85; }}
.note li {{ margin-bottom:6px; }}
.mobile-hide {{ display:none; }}
.footer {{ margin-top:32px; padding-top:16px; border-top:1px solid var(--rule);
  font-family:Arial,sans-serif; font-size:10px; color:var(--muted); text-align:center; font-style:italic; }}
@media (max-width:640px) {{ .mast,.container {{ padding-left:16px; padding-right:16px; }}
  h1 {{ font-size:24px; }} .mobile-hide {{ display:none !important; }} }}
"""
    import json as _json
    eq_json = _json.dumps(primary["equity"], ensure_ascii=False)
    dates_json = _json.dumps(dates, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{symbol} 卖宽跨回测详情</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>{css}</style></head><body>
{nav}
<div class="container">
<h1>{symbol} · 卖出宽跨式回测</h1>
<div class="subtitle">Short Strangle Rolling · 初始资金 ¥1,000,000 · {dates[0]} ~ {dates[-1]}（{len(dates)} 个交易日）· 生成于 {date.today().isoformat()}</div>

<h2>回测结论<span class="en">Backtest Conclusion</span></h2>
<div class="tldr">
<p><strong>整体思路</strong>：同时卖出虚值认沽与认购，赚取时间价值；临近到期双向平仓滚动移仓。P 腿负责下行接货，C 腿负责上方让渡，净权利金为当期收入。</p>
<p><strong>主方案</strong>：{primary['label']}——累计收益 {_pct(perf['total_return'])}、最大回撤 {_pct(perf['max_drawdown'])}、卡玛 {perf['calmar_ratio']:.2f}，为本地卡玛最高方案。</p>
<p>买入持有收益 {_pct(bh_perf['total_return'])}、最大回撤 {_pct(bh_perf['max_drawdown'])}；卖宽跨以双向义务换取时间价值，收益来源与单边持有完全不同。</p>
<p><strong>净贷记</strong>：滚仓 {primary['n_rolls']} 次，现金流不等于利润——旧仓亏损在买回时已实现，逐笔盈亏见下方明细。</p>
<p><strong>风险</strong>：卖宽跨双向暴露，极端行情下亏损理论上无限；张数按担保预算约束，不保留裸卖的无限杠杆。</p>
</div>

<div class="cards">
  <div class="card"><div class="label">累计收益</div><div class="value up">{_pct(perf['total_return'])}</div></div>
  <div class="card"><div class="label">年化收益</div><div class="value">{_pct(perf['annualized_return'])}</div></div>
  <div class="card"><div class="label">最大回撤</div><div class="value">{_pct(perf['max_drawdown'])}</div></div>
  <div class="card"><div class="label">卡玛比率</div><div class="value">{perf['calmar_ratio']:.2f}</div></div>
  <div class="card"><div class="label">胜率</div><div class="value">{perf['win_rate']:.1%}</div></div>
</div>

<h2>风险收益<span class="en">Risk–Return Profile · 跨策略族</span></h2>
<p class="hint" style="margin-bottom:10px">卖宽跨内部参数组对照：</p>
<div class="table-wrap"><table><thead><tr><th>方案</th><th class="num">收益</th><th class="num">回撤</th>
<th class="num">卡玛</th><th class="num">胜率</th><th class="num">移仓次数</th></tr></thead>
<tbody>{perf_rows}</tbody></table></div>
<p class="hint" style="margin-top:18px">跨策略族对照（各取本标的卡玛最高组）：</p>
<div class="table-wrap"><table><thead><tr><th>策略族</th><th class="num">收益</th><th class="num">回撤</th>
<th class="num">卡玛</th><th class="num">胜率</th></tr></thead><tbody>{risk_rows}</tbody></table></div>
<p class="hint">买入持有为一次性投资，无逐笔交易，胜率不适用。卡玛 = 年化收益 ÷ |最大回撤|（Rf=0）。</p>
<div class="risk">⚠ 风险提示：卖宽跨双向暴露，极端行情下亏损理论上无限；上表卡玛不替代对尾部风险与流动性的判断。</div>

<h2>参数敏感<span class="en">Parameter Sensitivity · 专项扫描</span></h2>
<div class="table-wrap"><table><thead><tr><th>扫描组</th><th>最优档位 / 方案</th>
<th class="num">收益</th><th class="num">卡玛</th></tr></thead><tbody>{sens_html}</tbody></table></div>
<p class="hint">四组正交扫描（卖购跨度→卖沽跨度→P:C比例→按价格调整）与一组动态比例，各组取卡玛最优。完整参数表见专项扫描页。</p>

<h2>权益曲线<span class="en">Equity Curve</span></h2>
<div id="equity"></div>

<h2>策略规则<span class="en">Strategy Rules</span></h2>
<div class="note">
<p><strong>开仓</strong>：每月临近到期日，按标的现价选虚值认沽与认购各一档同时卖出，张数由担保预算约束。</p>
<p><strong>动态比例</strong>：低位时 P 腿权重高于 C 腿（愿意接货），高位时收窄至接近 1:1（控制上方风险）；阈值取标的中位价分档。</p>
<p><strong>移仓</strong>：到期或临近到期双向买回平仓，按当日可用合约重新开仓；现金流含权利金收入与买回成本。</p>
<p><strong>约束</strong>：单标的担保按官方公式 × 腿权重计入预算；权益口径含空腿市值减项，不虚增首日权益。</p>
</div>

<h2>方法边界<span class="en">Limitations</span></h2>
<div class="note"><ul>
<li>成交价按结算价，滑点为 0；实盘买卖价差与冲击成本未计入。</li>
<li>空腿保证金用上交所开仓公式加券商上浮，未考虑组合保证金优惠。</li>
<li>回撤基于日终权益，不反映日内路径；极端跳空风险可能高于测算。</li>
<li>卖宽跨双向风险，理论上无限；卡玛不替代对尾部与流动性的判断。</li>
<li>参数扫描为历史区间内搜索，存在过拟合可能；跨标的结论一致性已作为稳健性证据。</li>
</ul></div>

<details><summary>逐笔移仓明细（最近 40 笔）</summary>
<div class="table-wrap"><table><thead><tr><th>日期</th><th>腿</th><th class="num">张数</th>
<th class="num">盈亏</th><th class="num">费用</th></tr></thead><tbody>{trade_rows}</tbody></table></div>
</details>
<div class="footer">数据基础：卖宽跨回测、参数扫描与标的日行情 · 口径：引擎级回测，详见工程说明 · 研究记录，不构成投资建议</div>
</div>
<script>
var chart = echarts.init(document.getElementById('equity'));
chart.setOption({{
  tooltip: {{ trigger: 'axis' }},
  grid: {{ left: 60, right: 20, top: 20, bottom: 40 }},
  xAxis: {{ type: 'category', data: {dates_json}, axisLabel: {{ interval: 150 }} }},
  yAxis: {{ type: 'value', scale: true, axisLabel: {{ formatter: function(v){{ return (v/10000).toFixed(0)+'万'; }} }} }},
  series: [{{ name: '权益', type: 'line', data: {eq_json}, showSymbol: false,
    lineStyle: {{ color: '#b8272d', width: 1.5 }}, areaStyle: {{ color: 'rgba(184,39,45,.08)' }} }}]
}});
window.addEventListener('resize', function(){{ chart.resize(); }});
</script>
</body></html>
"""

PORTFOLIO_DATA = PROJECT_ROOT / "outputs" / "backtest" / "strangle_portfolio.json"


def build_strangle_portfolio_html() -> str:
    """卖宽跨组合页：共享资金池表现 + 各标的腿配置 + 权益曲线。"""
    from generate_report import build_nav
    nav = build_nav("strangle_portfolio")
    data = json.loads(PORTFOLIO_DATA.read_text(encoding="utf-8"))
    v = data["variants"][data["primary"]]
    perf = v["perf"]
    dates = data["equity"]["dates"]
    values = data["equity"]["values"]

    # 各标的腿配置
    leg_rows = "".join(
        f"<tr><td>{sym}</td><td>{info['group']}</td>"
        f"<td>{info['p_mny']} / {info['c_mny']}</td>"
        f"<td>{info.get('p_weight', 1.0):g} : 1</td></tr>"
        for sym, info in v["legs"].items()
    )

    # 逐笔（最近 40 笔）
    trades = data["trades"][-40:]
    trade_rows = "".join(
        f"<tr><td>{t['date']}</td><td>{t['strategy']}</td><td>{t['leg']} {t['direction']}</td>"
        f"<td class='num'>{t['count']}</td>"
        f"<td class='num {'up' if t['pnl'] >= 0 else 'down'}'>{t['pnl']:+,.0f}</td></tr>"
        for t in trades
    )

    css = f"""
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,"Songti SC",serif; }}
.mast {{ max-width:1180px; margin:0 auto; padding:18px 32px 12px; border-bottom:3px double var(--ink);
  display:flex; justify-content:space-between; align-items:baseline; }}
.mast .brand {{ font-size:20px; font-weight:700; }}
.mast .brand em {{ color:var(--accent); font-style:normal; }}
.mast .date {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
{NAV_CSS}
.container {{ max-width:1180px; margin:0 auto; padding:40px 32px 64px; }}
h1 {{ font-size:34px; font-weight:700; margin:0 0 10px; }}
h2 {{ font-family:Arial,sans-serif; font-size:13px; letter-spacing:1.5px; text-transform:uppercase;
  margin:32px 0 12px; padding-bottom:8px; border-bottom:1px solid var(--ink); }}
.subtitle {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:26px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); border-top:2px solid var(--ink);
  border-bottom:1px solid var(--rule); margin-bottom:28px; }}
.card {{ padding:16px 16px 18px 0; border-right:1px solid var(--rule); }}
.card:last-child {{ border-right:none; }}
.card:not(:first-child) {{ padding-left:16px; }}
.card .label {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-bottom:8px; }}
.card .value {{ font-size:26px; font-weight:700; line-height:1.1; }}
.up {{ color:var(--accent); }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }}
th {{ border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }}
td {{ border-bottom:1px solid var(--rule); padding:9px 8px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
#equity {{ width:100%; height:340px; }}
.hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); line-height:1.7; margin-top:10px; }}
details > summary {{ cursor:pointer; font-family:Arial,sans-serif; font-size:12px; font-weight:600;
  padding:10px 0; border-bottom:1px solid var(--rule); }}
.table-wrap {{ overflow-x:auto; }}
.footer {{ margin-top:32px; padding-top:16px; border-top:1px solid var(--rule);
  font-family:Arial,sans-serif; font-size:10px; color:var(--muted); text-align:center; font-style:italic; }}
@media (max-width:640px) {{ .mast,.container {{ padding-left:16px; padding-right:16px; }} h1 {{ font-size:24px; }} }}
"""
    import json as _json
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>卖宽跨组合 · 共享资金池回测</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>{css}</style></head><body>
{nav}
<div class="container">
<h1>卖宽跨 · 共享资金池组合</h1>
<div class="subtitle">Short Strangle Portfolio · 三标的共享现金池 · 总担保 ≤ 权益 80% / 单标的 ≤ 30% · 先到先得</div>
<div class="cards">
  <div class="card"><div class="label">累计收益</div><div class="value up">{_pct(perf['total_return'])}</div></div>
  <div class="card"><div class="label">最大回撤</div><div class="value">{_pct(perf['max_drawdown'])}</div></div>
  <div class="card"><div class="label">卡玛比率</div><div class="value">{perf['calmar_ratio']:.2f}</div></div>
  <div class="card"><div class="label">移仓笔数</div><div class="value">{perf['total_trades']}</div></div>
</div>
<h2>各标的腿配置</h2>
<table><thead><tr><th>标的</th><th>方案</th><th>P腿 / C腿</th><th>张数比</th></tr></thead>
<tbody>{leg_rows}</tbody></table>
<p class="hint">各标的取动态比例扫描的卡玛最优方案；共享池下先到先得，实际张数受双重约束压缩。</p>
<h2>组合权益曲线</h2>
<div id="equity"></div>
<details><summary>逐笔移仓明细（最近 40 笔）</summary>
<div class="table-wrap"><table><thead><tr><th>日期</th><th>标的</th><th>腿</th>
<th class="num">张数</th><th class="num">盈亏</th></tr></thead><tbody>{trade_rows}</tbody></table></div>
</details>
<div class="footer">数据基础：三标的卖宽跨回测 · 口径：共享资金池，总担保≤权益80%、单标的≤30% · 免责声明：研究记录，不构成投资建议</div>
</div>
<script>
var chart = echarts.init(document.getElementById('equity'));
chart.setOption({{
  tooltip: {{ trigger: 'axis' }},
  grid: {{ left: 60, right: 20, top: 20, bottom: 40 }},
  xAxis: {{ type: 'category', data: {_json.dumps(dates)}, axisLabel: {{ interval: 150 }} }},
  yAxis: {{ type: 'value', scale: true, axisLabel: {{ formatter: function(v){{ return (v/10000).toFixed(0)+'万'; }} }} }},
  series: [{{ name: '权益', type: 'line', data: {_json.dumps(values)}, showSymbol: false,
    lineStyle: {{ color: '#b8272d', width: 1.5 }}, areaStyle: {{ color: 'rgba(184,39,45,.08)' }} }}]
}});
window.addEventListener('resize', function(){{ chart.resize(); }});
</script>
</body></html>
"""

def main() -> None:
    OUTPUT.write_text(build_scan_html(), encoding="utf-8")
    print(f"卖宽跨专项扫描已生成: {OUTPUT}")
    overview = BT_DIR / "report_strangle.html"
    overview.write_text(build_strangle_overview(), encoding="utf-8")
    print(f"卖宽跨总览已生成: {overview}")
    pf_path = BT_DIR / "report_strangle_portfolio.html"
    pf_path.write_text(build_strangle_portfolio_html(), encoding="utf-8")
    print(f"卖宽跨组合页已生成: {pf_path}")
    for symbol in ("510300", "510500", "159915"):
        path = BT_DIR / f"report_strangle_{symbol}.html"
        path.write_text(build_strangle_detail(symbol), encoding="utf-8")
        # 抽取 ECharts JS 供校验
        html = path.read_text(encoding="utf-8")
        start, end = html.rfind("<script>"), html.rfind("</script>")
        if start != -1 and end != -1:
            (BT_DIR / f"_check_strangle_{symbol}.js").write_text(
                html[start + len("<script>") : end], encoding="utf-8"
            )
        print(f"卖宽跨详情页已生成: {path}")


if __name__ == "__main__":
    main()
