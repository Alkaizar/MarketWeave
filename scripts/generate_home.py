"""生成跨策略总览页 report.html（全站默认页）。

研究首页风格：大标语 + 四个 KPI + 三张策略卡片（hero 数字 + 迷你表）+ 结论条。
所有数字从 JSON 自动读取，不手写。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from generate_report import NAV_CSS, build_nav

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BT = PROJECT_ROOT / "outputs" / "backtest"
OUTPUT = BT / "report.html"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _ratio(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


def _load(name: str) -> dict:
    return json.loads((BT / name).read_text(encoding="utf-8"))


def build_html() -> str:
    nav = build_nav("home")
    put = _load("report_data.json")
    dynamic = _load("dynamic_ratio.json")

    symbols = list(put["symbols"])
    order = [s for s in ("510300", "510500", "159915") if s in symbols]

    # ===== KPI =====
    put_calmars = [
        put["symbols"][s]["variants"][put["symbols"][s]["primary"]]["perf"]["calmar_ratio"]
        for s in order
    ]
    best_put = max(zip(order, put_calmars, strict=True), key=lambda x: x[1])
    avg_put_ret = sum(
        put["symbols"][sym]["variants"][put["symbols"][sym]["primary"]]["perf"]["total_return"]
        for sym in order
    ) / len(order)
    st_bests = {}
    for s in order:
        rows = dynamic["symbols"].get(s, [])
        if rows:
            st_bests[s] = max(rows, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
    # 卖宽跨平均收益（各标的动态比例卡玛最优方案的收益）
    avg_st_ret = (
        sum(r["ret"] for r in st_bests.values()) / len(st_bests) if st_bests else 0.0
    )
    # 卖宽跨最高收益（用于与卖沽对比"收益换风险"）
    top_st_key = max(st_bests, key=lambda s: st_bests[s]["ret"]) if st_bests else None
    top_st = st_bests[top_st_key] if top_st_key else None
    # 两策略平均回撤——核心结论的量化依据
    avg_put_dd = sum(
        put["symbols"][s]["variants"][put["symbols"][s]["primary"]]["perf"]["max_drawdown"]
        for s in order
    ) / len(order)
    avg_st_dd = (
        sum(r["dd"] for r in st_bests.values()) / len(st_bests) if st_bests else 0.0
    )
    # 两策略各占两项 KPI，避免偏重单一策略
    kpi = [
        ("卖沽最优卡玛", _ratio(best_put[1]), f"{best_put[0]} · 主方案"),
        ("卖沽平均收益", _pct(avg_put_ret), "三标的独立回测"),
        ("卖宽跨最高收益", _pct(top_st["ret"]) if top_st else "—",
         f"{top_st['group']} · {_ratio(top_st['calmar'])} 卡玛" if top_st else ""),
        ("卖宽跨平均收益", _pct(avg_st_ret), "动态比例最优"),
    ]
    kpi_html = "".join(
        f"<div class='kpi'><div class='klabel'>{label}</div>"
        f"<div class='kvalue{' kvalue-long' if len(value) > 7 else ''}'>{value}</div>"
        f"<div class='ksub'>{sub}</div></div>"
        for label, value, sub in kpi
    )

    # ===== 卖沽卡片 =====
    put_rows = "".join(
        f"<tr><td>{s}</td>"
        f"<td class='num'>{_pct(put['symbols'][s]['variants'][put['symbols'][s]['primary']]['perf']['total_return'])}</td>"
        f"<td class='num'>{_ratio(put['symbols'][s]['variants'][put['symbols'][s]['primary']]['perf']['calmar_ratio'])}</td></tr>"
        for s in order
    )
    # ===== 卖宽跨卡片 =====
    st_rows = "".join(
        f"<tr><td>{s}</td><td>{r['group']}</td>"
        f"<td class='num'>{_pct(r['ret'])}</td><td class='num'>{_ratio(r['calmar'])}</td></tr>"
        for s, r in st_bests.items()
    )

    # 策略条目：新增策略只需在此追加一项
    sections = [
        {
            "no": "01", "name": "卖沽", "en": "Short Put · Cash-Secured",
            "desc": "现金担保卖出认沽，按价格带独立选参；参数平原复核，三标的独立回测互证。相对卖宽跨回撤更浅，但卡玛也更低——代价与收益需并看。",
            "hero": _ratio(best_put[1]), "hero_label": f"最优卡玛 · {best_put[0]}",
            "sub": f"平均收益 {avg_put_ret:+.1%}",
            "href": "report_shortput.html", "cta": "进入卖沽研究",
            "table_head": "标的 / 收益 / 卡玛", "rows": put_rows,
        },
        {
            "no": "02", "name": "卖宽跨", "en": "Short Strangle · Dynamic Ratio",
            "desc": "双向卖出虚值期权，低位多卖沽、高位收窄；跨度与比例经正交扫描验证。收益显著更高，但回撤与尾部风险同步放大。",
            "hero": _pct(top_st["ret"]) if top_st else "—",
            "hero_label": f"最高收益 · {top_st_key}" if top_st else "",
            "sub": f"卡玛仅 {_ratio(top_st['calmar'])}" if top_st else "",
            "href": "report_strangle.html", "cta": "进入卖宽跨研究",
            "table_head": "标的 / 方案 / 收益 / 卡玛", "rows": st_rows,
        },
    ]
    section_html = "".join(f"""
<div class="entry-row">
  <div class="entry-main">
    <div class="entry-no">{x['no']}</div>
    <div><h3>{x['name']}<span class="entry-en">{x['en']}</span></h3>
      <p class="entry-desc">{x['desc']}</p>
      <div class="entry-table"><div class="entry-thead">{x['table_head']}</div><table>{x['rows']}</table></div>
    </div>
  </div>
  <div class="entry-stat"><div class="entry-hero">{x['hero']}</div>
    <div class="entry-hero-label">{x['hero_label']}</div><div class="entry-sub">{x['sub']}</div></div>
  <a class="entry-cta" href="{x['href']}">{x['cta']} →</a>
</div>""" for x in sections)

    css = f"""
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,"Songti SC",serif; }}
{NAV_CSS}
.wrap {{ max-width:1180px; margin:0 auto; padding:52px 32px 76px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent);
  text-transform:uppercase; margin-bottom:16px; }}
h1 {{ font-size:50px; line-height:1.14; margin:0 0 14px; font-weight:700; letter-spacing:-1px; }}
.lede {{ font-size:18px; line-height:1.75; max-width:720px; color:#333; margin:0 0 40px; }}
.rule {{ height:2px; background:var(--ink); }}
.kpis {{ display:grid; grid-template-columns:repeat(4,1fr); border-bottom:1px solid var(--rule); }}
.kpi {{ padding:20px 18px 22px 0; border-right:1px solid var(--rule); }}
.kpi:last-child {{ border-right:none; }}
.kpi:not(:first-child) {{ padding-left:18px; }}
.klabel {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:12px; }}
.kvalue {{ font-size:clamp(18px,4.5vw,32px); font-weight:700; line-height:1.05; color:var(--accent); letter-spacing:-.5px;
  overflow-wrap:anywhere; word-break:break-word; }}
.ksub {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:8px; }}
.verdict {{ margin-top:40px; padding:22px 26px; border-left:4px solid var(--accent);
  background:rgba(184,39,45,.04); }}
.verdict-kicker {{ font-family:Arial,sans-serif; font-size:10px; font-weight:700;
  letter-spacing:2px; text-transform:uppercase; color:var(--accent); margin-bottom:10px; }}
.verdict p {{ font-size:15px; line-height:1.85; margin:0; max-width:900px; }}
.verdict strong {{ font-weight:700; }}
.entries-head {{ display:flex; align-items:baseline; justify-content:space-between;
  margin:52px 0 0; border-bottom:1px solid var(--ink); padding-bottom:10px; }}
.entries-head h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  text-transform:uppercase; margin:0; font-weight:700; }}
.entries-head span {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
.entries {{ border-top:none; }}
.entry-row {{ display:grid; grid-template-columns:minmax(0,1fr) 160px 130px; gap:20px;
  align-items:center; padding:22px 0; border-bottom:1px solid var(--rule); }}
.entry-main {{ display:grid; grid-template-columns:44px minmax(0,1fr); gap:14px; }}
.entry-no {{ font-family:Arial,sans-serif; font-size:11px; font-weight:700; color:var(--accent);
  letter-spacing:2px; padding-top:3px; }}
.entry-main h3 {{ font-size:22px; margin:0 0 2px; font-weight:700; }}
.entry-en {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); letter-spacing:1px;
  text-transform:uppercase; margin-left:10px; font-weight:400; }}
.entry-desc {{ font-family:Arial,sans-serif; font-size:11px; line-height:1.6; color:#555; margin:0 0 10px; }}
.entry-table {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); }}
.entry-thead {{ font-size:9px; letter-spacing:1px; text-transform:uppercase;
  color:var(--muted); margin-bottom:4px; }}
.entry-table table {{ font-size:11px; width:100%; border-collapse:collapse; }}
.entry-table th, .entry-table td {{ padding:4px 10px 4px 0; text-align:left; white-space:nowrap; }}
.entry-table td.num {{ text-align:right; }}
.entry-stat {{ text-align:right; }}
.entry-hero {{ font-size:32px; font-weight:700; color:var(--accent); line-height:1; }}
.entry-hero-label {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:6px; }}
.entry-sub {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:4px; }}
.entry-cta {{ font-family:Arial,sans-serif; font-size:11px; font-weight:700; color:var(--accent);
  text-decoration:none; border:1px solid var(--accent); padding:10px 12px; text-align:center;
  white-space:nowrap; }}
.entry-cta:hover {{ background:var(--accent); color:var(--paper); }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }}
th {{ border-bottom:1px solid var(--ink); padding:7px 4px; text-align:left; font-weight:600; font-size:11px; }}
td {{ border-bottom:1px solid var(--rule); padding:8px 4px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
tr.total td {{ border-top:1px solid var(--ink); font-weight:700; }}
.entry {{ display:inline-flex; align-items:center; gap:8px; margin-top:20px;
  font-family:Arial,sans-serif; font-size:12px; font-weight:700; color:var(--accent);
  text-decoration:none; border-bottom:2px solid var(--accent); padding-bottom:3px; }}
.entry:hover {{ background:rgba(184,39,45,.06); }}
.note {{ border-left:4px solid var(--accent); background:rgba(184,39,45,.04);
  padding:16px 20px; margin-top:40px; font-family:Arial,sans-serif; font-size:13px; line-height:1.85; }}
.src {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); font-style:italic; margin-top:28px; }}
@media (max-width:1000px) {{ .kpis {{ grid-template-columns:repeat(2,1fr); }} }}
@media (max-width:860px) {{ .entry-row {{ grid-template-columns:minmax(0,1fr) 120px; }}
  .entry-cta {{ grid-column:1 / -1; }} }}
@media (max-width:640px) {{ .entry-row {{ grid-template-columns:1fr; gap:12px; }}
  .entry-stat {{ text-align:left; }}
  .entries-head {{ display:block; }} .entries-head span {{ display:block; margin-top:6px; }}
  .verdict {{ padding:16px 18px; }} .verdict p {{ font-size:13px; }} }}
@media (max-width:640px) {{ .mast,.wrap {{ padding-left:16px; padding-right:16px; }}
  h1 {{ font-size:30px; }} .kvalue {{ font-size:25px; }}
  .kvalue-long {{ font-size:15px; letter-spacing:-1px; }}
  .kpi {{ padding:14px 12px 16px 0; }} .kpi:not(:first-child) {{ padding-left:12px; }} }}
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ETF 期权策略研究：回测与稳健性分析</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">Cross-Strategy Options Research · {date.today().isoformat()}</div>
  <h1>ETF 期权策略研究：回测与稳健性分析</h1>
  <div class="lede">三标的、两类卖权策略，覆盖独立回测与参数平原复核。所有结论来自引擎级回测，口径统一、可复现。</div>

  <div class="rule"></div>
  <div class="kpis">{kpi_html}</div>

  <div class="verdict">
    <div class="verdict-kicker">核心结论 · The Verdict</div>
    <p>两类策略是<strong>收益与风险的两种取舍</strong>，不是同一维度的高低之分：卖沽平均收益 {_pct(avg_put_ret)}、平均回撤 {_pct(avg_put_dd)}，最优卡玛 {_ratio(best_put[1])}；卖宽跨平均收益 {_pct(avg_st_ret)} 高出 {avg_st_ret - avg_put_ret:.0%}，但平均回撤深达 {_pct(avg_st_dd)}。<strong>卖沽以更浅的回撤换较低收益，卖宽跨以深回撤博取高收益——两类策略的卡玛都在 1 以下，均需警惕尾部风险。</strong></p>
  </div>

  <div class="entries-head"><h2>两类策略 · 研究入口</h2><span>点击卡片查看完整回测与参数扫描</span></div>
  <div class="entries">
{section_html}
  </div>

  <div class="note"><strong>阅读提示</strong>：两类策略的风险结构不同——卖沽是单边下行风险，卖宽跨双向且理论上无限。卡玛比率只衡量收益与历史最大回撤之比，不替代对尾部风险与流动性的判断。方法边界见各页末章。</div>
  <div class="src">数据基础：三标的期权日行情与合约数据（2019-12 起）· 口径：引擎级回测与参数平原复核，详见工程说明 · 生成于 {date.today().isoformat()}</div>
</div>
</body></html>
"""


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"跨策略总览已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
