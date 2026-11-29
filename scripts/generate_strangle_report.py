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
  <div class="src">数据来源 outputs/backtest/strangle_scan.json · 生成于 {date.today().isoformat()} · 口径见 docs/engineering_notes.md</div>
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
    """卖宽跨总览：三标的绩效 + 扫描结论 + 入口。"""
    from generate_report import build_nav
    nav = build_nav("strangle_overview")
    ml = json.loads(MULTILEG_DATA.read_text(encoding="utf-8"))
    dyn = json.loads(DYNAMIC_DATA.read_text(encoding="utf-8"))
    symbols = [s for s in ("510300", "510500", "159915") if s in ml["symbols"]]

    rows = []
    for s in symbols:
        variants = ml["symbols"][s]["short_strangle"]["variants"]
        best = max(variants.values(), key=lambda v: v["perf"].get("calmar_ratio") or -9)
        p = best["perf"]
        d_best = max(dyn["symbols"].get(s, []), key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
        rows.append(
            f"<tr><td>{s}</td><td class='num'>{_pct(p['total_return'])}</td>"
            f"<td class='num'>{_pct(p['max_drawdown'])}</td>"
            f"<td class='num'>{p['calmar_ratio']:.2f}</td>"
            f"<td class='num'>{_pct(d_best['ret'])}</td>"
            f"<td class='num'>{d_best['calmar']:.2f}</td>"
            f"<td><a href='report_strangle_{s}.html'>详情 →</a></td></tr>"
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
.wrap {{ max-width:1180px; margin:0 auto; padding:48px 32px 72px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent); margin-bottom:18px; }}
h1 {{ font-size:44px; line-height:1.16; margin:0 0 18px; font-weight:700; }}
.lede {{ font-size:17px; line-height:1.8; max-width:760px; color:#333; margin-bottom:36px; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:13px; }}
th {{ border-bottom:1px solid var(--ink); padding:10px 8px; text-align:left; font-weight:600; }}
td {{ border-bottom:1px solid var(--rule); padding:11px 8px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
a {{ color:var(--accent); }}
.takeaway {{ border-left:3px solid var(--accent); background:rgba(184,39,45,.04);
  padding:14px 18px; margin:28px 0; font-family:Arial,sans-serif; font-size:13px; line-height:1.85; }}
.entry {{ display:inline-block; margin-top:20px; font-family:Arial,sans-serif; font-size:12px;
  font-weight:600; color:var(--accent); text-decoration:none; border-bottom:1px solid var(--accent); }}
.src {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); font-style:italic; margin-top:30px; }}
@media (max-width:640px) {{ .mast,.wrap {{ padding-left:16px; padding-right:16px; }} h1 {{ font-size:28px; }} }}
"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>卖宽跨总览 · ETF 期权回测</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">Short Strangle Overview · Strategy Family</div>
  <h1>卖出宽跨式 · 策略总览</h1>
  <div class="lede">同时卖出虚值认沽与认购，赚取时间价值。三个标的按各自价格带独立设计档位；专项扫描覆盖跨度、P:C 比例与按价格动态调整。风险双向且理论上无限，须严格风控。</div>
  <div class="takeaway"><strong>核心结论</strong>：静态双卖在 510300/510500 有正卡玛，159915 适用性弱。动态比例（低位多卖沽、高位收窄）在三标的均优于静态 1:1，反向方案最差。加卖沽张数提升收益但卡玛改善有限，担保预算约束下不再是虚假杠杆。</div>
  <table><thead><tr><th>标的</th><th class="num">最优收益</th><th class="num">最大回撤</th>
    <th class="num">卡玛</th><th class="num">动态收益</th><th class="num">动态卡玛</th><th>详情</th></tr></thead>
    <tbody>{''.join(rows)}</tbody></table>
  <a class="entry" href="report_strangle_portfolio.html">查看共享资金池组合 →</a>
  <a class="entry" href="report_strangle_scan.html" style="margin-left:24px">查看参数专项扫描 →</a>
  <div class="src">数据来源 multileg_data.json / dynamic_ratio.json · 口径见 docs/engineering_notes.md</div>
</div></body></html>
"""


def build_strangle_detail(symbol: str) -> str:
    """卖宽跨单标的详情页：绩效、参数对照、权益曲线、逐笔明细。"""
    from generate_report import build_nav
    nav = build_nav(f"strangle_{symbol}")
    ml = json.loads(MULTILEG_DATA.read_text(encoding="utf-8"))
    variants = ml["symbols"][symbol]["short_strangle"]["variants"]
    primary_key = max(variants, key=lambda k: variants[k]["perf"].get("calmar_ratio") or -9)
    primary = variants[primary_key]
    perf = primary["perf"]
    dates = _dates_for(symbol, len(primary["equity"]))

    # 绩效表
    perf_rows = "".join(
        f"<tr{' class=best' if k == primary_key else ''}><td>{v['label']}</td>"
        f"<td class='num'>{_pct(v['perf']['total_return'])}</td>"
        f"<td class='num'>{_pct(v['perf']['max_drawdown'])}</td>"
        f"<td class='num'>{v['perf']['calmar_ratio']:.2f}</td>"
        f"<td class='num'>{v['perf']['win_rate']:.1%}</td>"
        f"<td class='num'>{v['n_rolls']}</td></tr>"
        for k, v in variants.items()
    )

    # 逐笔明细（最近 40 笔）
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
.subtitle {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:26px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); border-top:2px solid var(--ink);
  border-bottom:1px solid var(--rule); margin-bottom:28px; }}
.card {{ padding:16px 16px 18px 0; border-right:1px solid var(--rule); }}
.card:last-child {{ border-right:none; }}
.card:not(:first-child) {{ padding-left:16px; }}
.card .label {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-bottom:8px; }}
.card .value {{ font-size:26px; font-weight:700; line-height:1.1; }}
.up {{ color:var(--accent); }} .down {{ color:#16705a; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }}
th {{ border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }}
td {{ border-bottom:1px solid var(--rule); padding:9px 8px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
tr.best td {{ background:rgba(184,39,45,.05); font-weight:600; }}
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
<div class="subtitle">Short Strangle · 共同区间 2022-09-19 起 · 初始资金 ¥1,000,000 · 主方案 {primary['label']}</div>
<div class="cards">
  <div class="card"><div class="label">累计收益</div><div class="value up">{_pct(perf['total_return'])}</div></div>
  <div class="card"><div class="label">最大回撤</div><div class="value">{_pct(perf['max_drawdown'])}</div></div>
  <div class="card"><div class="label">卡玛比率</div><div class="value">{perf['calmar_ratio']:.2f}</div></div>
  <div class="card"><div class="label">胜率</div><div class="value">{perf['win_rate']:.1%}</div></div>
  <div class="card"><div class="label">移仓次数</div><div class="value">{primary['n_rolls']}</div></div>
</div>
<h2>参数对照</h2>
<table><thead><tr><th>方案</th><th class="num">收益</th><th class="num">回撤</th>
<th class="num">卡玛</th><th class="num">胜率</th><th class="num">移仓次数</th></tr></thead>
<tbody>{perf_rows}</tbody></table>
<p class="hint">主方案按卡玛最高选取。双卖的风险在极端行情下双向暴露，卡玛不替代对尾部的判断。</p>
<h2>权益曲线</h2>
<div id="equity"></div>
<details><summary>逐笔移仓明细（最近 40 笔）</summary>
<div class="table-wrap"><table><thead><tr><th>日期</th><th>腿</th><th class="num">张数</th>
<th class="num">盈亏</th><th class="num">费用</th></tr></thead><tbody>{trade_rows}</tbody></table></div>
</details>
<div class="footer">数据来源 multileg_data.json · 口径见 docs/engineering_notes.md · 免责声明：研究记录，不构成投资建议</div>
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
<div class="footer">数据来源 strangle_portfolio.json · 口径见 docs/engineering_notes.md · 免责声明：研究记录，不构成投资建议</div>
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
