"""生成首页 report.html（全站默认页，当前为卖沽总览）。

研究首页风格：大标语 + 四个 KPI + 一张策略卡片（hero 数字 + 迷你表）+ 结论条。
所有数字从 JSON 自动读取，不手写。

卖宽跨暂时隐藏（口径待复核）：本页只展示卖沽；宽跨的 KPI、卡片与结论已移除。
恢复方法见 config/report_categories.yaml 中 strangle 的注释。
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

    # 实时持仓建议（可选）：无 advice.json 时不展示，不编造数据
    advice_path = BT / "advice.json"
    advice = json.loads(advice_path.read_text(encoding="utf-8")) if advice_path.exists() else None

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
    # 卖沽各项绩效（主方案口径）
    put_perfs = {
        s: put["symbols"][s]["variants"][put["symbols"][s]["primary"]]["perf"]
        for s in order
    }
    avg_put_dd = sum(p["max_drawdown"] for p in put_perfs.values()) / len(order)
    best_ret_key = max(order, key=lambda s: put_perfs[s]["total_return"])
    # 四项 KPI 均为卖沽自身画像
    kpi = [
        ("最优卡玛", _ratio(best_put[1]), f"{best_put[0]} · 主方案"),
        ("平均收益", _pct(avg_put_ret), "三标的独立回测"),
        ("平均最大回撤", _pct(avg_put_dd), "主方案口径"),
        ("最高收益", _pct(put_perfs[best_ret_key]["total_return"]),
         f"{best_ret_key} · 卡玛 {_ratio(put_perfs[best_ret_key]['calmar_ratio'])}"),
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
    # 策略条目：卖宽跨暂隐，仅保留卖沽
    sections = [
        {
            "no": "01", "name": "卖沽", "en": "Short Put · Cash-Secured",
            "desc": "现金担保卖出认沽，按价格带独立选参；参数平原复核，三标的独立回测互证。参数平原法过滤孤峰，主方案按几何平均综合分选出。",
            "hero": _ratio(best_put[1]), "hero_label": f"最优卡玛 · {best_put[0]}",
            "sub": f"平均收益 {avg_put_ret:+.1%}",
            "href": "report_shortput.html", "cta": "进入卖沽研究",
            "table_head": "标的 / 收益 / 卡玛", "rows": put_rows,
        },
    ]
    # ===== 实时持仓建议卡片 =====
    advice_html = ""
    if advice and advice.get("symbols"):
        cards = []
        for sym in order:
            a = advice["symbols"].get(sym)
            if not a:
                continue
            p = a.get("position", {})
            if a.get("status") != "ok":
                cards.append(
                    f"<div class='adv-card'><div class='adv-sym'>{sym}</div>"
                    f"<div class='adv-spot'>{a.get('spot', 0):.3f}</div>"
                    f"<div class='adv-warn'>{a.get('status', '数据缺失')}</div></div>"
                )
                continue
            pnl = a["unrealized_pnl"]
            pnl_cls = "up" if pnl >= 0 else "down"
            cards.append(
                f"<div class='adv-card'>"
                f"<div class='adv-sym'>{sym} <span>ETF {a['spot']:.3f}</span></div>"
                f"<div class='adv-plan'>推荐方案 <b>{a['primary']}</b> · {a['primary_label']}</div>"
                f"<div class='adv-pos'>当前持仓 <b>{p['name']}</b> · {p['contracts_count']} 张 · 行权 {p['strike']:.3f}</div>"
                f"<div class='adv-row'><span>开仓权利金 {p['entry_premium_per_contract']:.4f}</span>"
                f"<span>最新价 {a['current_price']:.4f}</span></div>"
                f"<div class='adv-pnl {pnl_cls}'>浮动盈亏 {pnl:+,.0f} 元"
                f" <small>(初始资金 {a['unrealized_pnl_pct_of_capital']:+.2%})</small></div>"
                f"<div class='adv-action'>距移仓 {a['days_to_roll']} 天 · {a['action']}</div>"
                f"</div>"
            )
        advice_html = (
            "<div class='advice-head'><h2>当前持仓建议 · 基于最新行情</h2>"
            f"<span>数据基准日 {advice['meta']['snapshot_date']} · 持仓来自全样本回测末笔，非投资建议</span></div>"
            "<div class='advice-grid'>" + "".join(cards) + "</div>"
        )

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
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif; }}
{NAV_CSS}
.wrap {{ max-width:1180px; margin:0 auto; padding:52px 32px 76px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent);
  text-transform:uppercase; margin-bottom:16px; }}
h1 {{ font-family:Georgia,"Songti SC",serif; font-size:50px; line-height:1.14; margin:0 0 14px; font-weight:700; letter-spacing:-1px; }}
.lede {{ font-size:18px; line-height:1.75; max-width:720px; color:#333; margin:0 0 40px; }}
.rule {{ height:2px; background:var(--ink); }}
.kpis {{ display:grid; grid-template-columns:repeat(4,1fr); border-bottom:1px solid var(--rule); }}
.kpi {{ padding:20px 18px 22px 0; border-right:1px solid var(--rule); }}
.kpi:last-child {{ border-right:none; }}
.kpi:not(:first-child) {{ padding-left:18px; }}
.klabel {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:12px; }}
.kvalue {{ font-size:clamp(18px,3.5vw,26px); font-weight:700; line-height:1.1; color:var(--accent); letter-spacing:-.5px;
  overflow-wrap:anywhere; word-break:break-word; }}
.ksub {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:8px; }}
.verdict {{ margin-top:40px; padding:22px 26px; border-left:4px solid var(--accent);
  background:rgba(184,39,45,.04); }}
.verdict-kicker {{ font-family:Arial,sans-serif; font-size:10px; font-weight:700;
  letter-spacing:2px; text-transform:uppercase; color:var(--accent); margin-bottom:10px; }}
.verdict p {{ font-size:15px; line-height:1.85; margin:0; max-width:900px; }}
.verdict strong {{ font-weight:700; }}
.advice-head {{ display:flex; align-items:baseline; justify-content:space-between;
  margin:40px 0 14px; border-bottom:1px solid var(--ink); padding-bottom:10px; }}
.advice-head h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  text-transform:uppercase; margin:0; font-weight:700; }}
.advice-head span {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
.advice-grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin-bottom:8px; }}
.adv-card {{ border:1px solid var(--rule); padding:16px 18px; background:rgba(255,255,255,.35); }}
.adv-sym {{ font-family:Arial,sans-serif; font-size:18px; font-weight:700; color:var(--ink); }}
.adv-sym span {{ font-size:11px; font-weight:400; color:var(--muted); margin-left:6px; }}
.adv-plan, .adv-pos {{ font-family:Arial,sans-serif; font-size:11px; color:#444; margin-top:10px; line-height:1.6; }}
.adv-row {{ display:flex; justify-content:space-between; font-family:Arial,sans-serif;
  font-size:10px; color:var(--muted); margin-top:10px; border-top:1px solid var(--rule); padding-top:8px; }}
.adv-pnl {{ font-family:Arial,sans-serif; font-size:16px; font-weight:700; margin-top:10px; }}
.adv-pnl.up {{ color:var(--accent); }} .adv-pnl.down {{ color:#16705a; }}
.adv-pnl small {{ font-size:10px; font-weight:400; color:var(--muted); }}
.adv-action {{ font-family:Arial,sans-serif; font-size:11px; color:#444; margin-top:8px;
  padding-top:8px; border-top:1px solid var(--rule); }}
.adv-warn {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-top:12px; }}
@media (max-width:900px) {{ .advice-grid {{ grid-template-columns:1fr; }} }}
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
<title>ETF 期权卖沽研究：回测与稳健性分析</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">Short Put Options Research · {date.today().isoformat()}</div>
  <h1>ETF 期权卖沽研究：回测与稳健性分析</h1>
  <div class="lede">三标的独立回测，参数平原法过滤孤峰、几何平均综合分选主方案。所有结论来自引擎级回测，口径统一、可复现。</div>

  <div class="rule"></div>
  <div class="kpis">{kpi_html}</div>

  <div class="verdict">
    <div class="verdict-kicker">核心结论 · The Verdict</div>
    <p>三标的卖沽主方案平均收益 {_pct(avg_put_ret)}、平均最大回撤 {_pct(avg_put_dd)}，最优卡玛 {_ratio(best_put[1])}（{best_put[0]}）。<strong>各标的独立选参、不可跨标的套用档位——参数平原法过滤孤峰后，主方案按收益与卡玛的几何平均综合分选出，卡玛偏低时自动偏向风险控制。</strong>三标的卡玛均低于 1，需警惕尾部风险。</p>
  </div>

{advice_html}

  <div class="entries-head"><h2>卖沽研究 · 入口</h2><span>点击卡片查看完整回测与参数扫描</span></div>
  <div class="entries">
{section_html}
  </div>

  <div class="note"><strong>阅读提示</strong>：卖沽承担单边下行风险，最大回撤来自标的持续下跌。卡玛比率只衡量收益与历史最大回撤之比，不替代对尾部风险与流动性的判断。三标的均已做多重检验校正（DSR）——扣除选参试验次数后夏普均<b>不显著</b>；分段检验显示前后两段均盈利，但参数由全样本调出、并非严格样本外。这些结论仅作样本内探索，不可直接外推实盘。方法边界见各页末章。</div>
  <div class="src">数据基础：三标的期权日行情与合约数据（2019-12 起）· 口径：引擎级回测与参数平原复核，详见工程说明 · 生成于 {date.today().isoformat()}</div>
</div>
</body></html>
"""


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"卖沽首页已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
