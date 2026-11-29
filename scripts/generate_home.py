"""生成首页 report.html（全站默认页）。

内容主线：**基于行情的开仓建议**——按当前点位给出三标的的推荐方案与建议张数，
并展示方案的具体档位规则。回测证据与策略入口下移作为依据。

风格沿用研究首页：米色纸底、红色强调、Georgia 衬线标题、四栏 KPI、边框卡片、结论条。
所有数字从 JSON 自动读取，不手写；advice.json 缺失时建议区不显示，不编造数据。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import yaml

from generate_report import NAV_CSS, build_nav

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BT = PROJECT_ROOT / "outputs" / "backtest"
OUTPUT = BT / "report.html"
REGISTRY = PROJECT_ROOT / "config" / "strategy_registry.yaml"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _ratio(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


def _load(name: str) -> dict:
    return json.loads((BT / name).read_text(encoding="utf-8"))


def band_table(bands: list[dict], spot: float) -> str:
    """渲染方案的价格区间→比例表，当前点位所在档高亮。"""
    rows = []
    prev = 0.0
    current_marked = False
    for b in bands:
        upper, ratio = b["upper"], b["ratio"]
        rng = f"≥ {prev:g}" if upper >= 999 else f"{prev:g} ~ {upper:g}"
        hit = (not current_marked) and spot < upper
        cls = ' class="hit"' if hit else ""
        marker = '<td class="nowrap">← 当前</td>' if hit else '<td></td>'
        if hit:
            current_marked = True
        rows.append(f"<tr{cls}><td>{rng}</td><td class='num'>{ratio * 100:.0f}%</td>"
                    f"{marker}</tr>")
        prev = upper
    return "".join(rows)


def build_html() -> str:
    nav = build_nav("home")
    put = _load("report_data.json")
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))

    advice_path = BT / "advice.json"
    advice = json.loads(advice_path.read_text(encoding="utf-8")) if advice_path.exists() else None

    symbols = list(put["symbols"])
    order = [s for s in ("510300", "510500", "159915") if s in symbols]

    # ===== 回测证据（下移作为依据）=====
    put_perfs = {
        s: put["symbols"][s]["variants"][put["symbols"][s]["primary"]]["perf"] for s in order
    }
    best_sym = max(order, key=lambda s: put_perfs[s]["calmar_ratio"])
    avg_ret = sum(p["total_return"] for p in put_perfs.values()) / len(order)
    avg_dd = sum(p["max_drawdown"] for p in put_perfs.values()) / len(order)

    # ===== 顶部 KPI：以建议为主线 =====
    snap_date = advice["meta"]["snapshot_date"] if advice else ""
    snap_display = (f"{snap_date[:4]}-{snap_date[4:6]}-{snap_date[6:8]}"
                    if len(snap_date) == 8 else snap_date)
    def kpi_row(valid: list[dict]) -> list[tuple[str, str, str]]:
        if not valid:
            return [
                ("预计权利金", "—", "无行情数据"),
                ("保证金占用", "—", "无行情数据"),
                ("平均仓位比例", "—", "无行情数据"),
                ("最优历史卡玛", _ratio(put_perfs[best_sym]["calmar_ratio"]),
                 f"{best_sym} · 主方案"),
            ]
        premium = sum(a["premium_total"] for a in valid)
        equity = sum(a["equity"] for a in valid)
        margin = sum(a["recommended_min_count"] * a["collateral_per_contract"] for a in valid)
        avg_ratio = sum(a["floor_ratio"] for a in valid) / len(valid)
        return [
            ("预计权利金", f"¥{premium:,.0f}", "按建议张数测算"),
            ("保证金占用", f"{margin / equity:.1%}", f"{margin / 10000:,.1f}万 / 权益{equity / 10000:,.0f}万"),
            ("平均仓位比例", f"{avg_ratio:.1%}", f"{len(valid)} 标的均值"),
            ("最优历史卡玛", _ratio(put_perfs[best_sym]["calmar_ratio"]),
             f"{best_sym} · 主方案"),
        ]

    valid_advice = (
        [a for a in advice["symbols"].values() if a.get("status") == "ok"]
        if advice and advice.get("symbols") else []
    )
    kpi = kpi_row(valid_advice)
    kpi_html = "".join(
        f"<div class='kpi'><div class='klabel'>{label}</div>"
        f"<div class='kvalue{' kvalue-long' if len(value) > 10 else ''}'>{value}</div>"
        f"<div class='ksub'>{sub}</div></div>"
        for label, value, sub in kpi
    )

    # ===== 行情行 + 三标的开仓建议卡 =====
    quote_html = ""
    advice_html = ""
    if advice and advice.get("symbols"):
        # 涨红跌绿（A 股惯例）
        quotes = []
        for sym in order:
            a = advice["symbols"].get(sym)
            if not a or a.get("status") != "ok" or a.get("change_pct") is None:
                continue
            chg = a["change_pct"]
            cls = "up" if chg >= 0 else "down"
            sign = "+" if chg >= 0 else ""
            quotes.append(
                f"<div class='quote-cell'><span class='quote-sym'>{sym}</span>"
                f"<span class='quote-num'>{a['spot']:.3f}</span>"
                f"<span class='quote-chg {cls}'>{sign}{chg:.2%}</span></div>"
            )
        if quotes:
            quote_html = (
                "<div class='quote-strip'><div class='quote-label'>当日行情</div>"
                "<div class='quote-cells'>" + "".join(quotes) + "</div></div>"
            )
        cards = []
        plan_rows = []
        for sym in order:
            a = advice["symbols"].get(sym)
            if not a:
                continue
            primary = a["primary"]
            fam = registry["symbols"][sym]["families"][0]
            variant = next(v for v in fam["variants"] if v["key"] == primary)
            bands = variant["params"]["strategy.dynamic_floor.bands"]
            if a.get("status") != "ok":
                cards.append(
                    f"<div class='adv-card'><div class='adv-sym'>{sym}</div>"
                    f"<div class='adv-spot'>{a.get('spot', 0):.3f}</div>"
                    f"<div class='adv-warn'>{a.get('status', '数据缺失')}</div></div>"
                )
                continue
            atm = a["atm"]
            cards.append(
                f"<div class='adv-card'>"
                f"<div class='adv-sym'>{sym} <span>ETF {a['spot']:.3f}</span></div>"
                f"<div class='adv-plan'>推荐方案 <b>{primary}</b> · {a['primary_label']}</div>"
                f"<div class='adv-bands'><div class='adv-thead'>方案区间 → 仓位比例</div>"
                f"<table>{band_table(bands, a['spot'])}</table></div>"
                f"<div class='adv-row'><span>保证金/张 {a['collateral_per_contract']:,.0f}</span>"
                f"<span>当前仓位比例 {a['floor_ratio']:.0%}</span></div>"
                f"<div class='adv-pnl'>建议 <b>{a['recommended_min_count']} 张</b></div>"
                f"<div class='adv-action'>平值认沽 <b>{atm['name']}</b> · 行权 {atm['strike']:.2f} · "
                f"现价 {atm['current_price']:.4f} · 到期 {atm['maturity']}</div>"
                f"<div class='adv-action'>权利金约 {a['premium_total']:,.0f} 元 · "
                f"账户权益 {a['equity']:,.0f} 元</div>"
                f"</div>"
            )
            plan_rows.append(
                f"<tr><td><b>{sym}</b></td><td>{primary}</td>"
                f"<td>{variant['label']}</td>"
                f"<td class='num'>{a['floor_ratio']:.0%}</td>"
                f"<td class='num'>{a['recommended_min_count']}</td>"
                f"<td class='num'>{_ratio(put_perfs[sym]['calmar_ratio'])}</td></tr>"
            )
        advice_html = (
            "<div class='advice-head'><h2>开仓方案 · 三标的测算</h2>"
            f"<span>数据基准日 {snap_display} · 按当前点位与策略参数测算，非投资建议</span></div>"
            "<div class='advice-grid'>" + "".join(cards) + "</div>"
            "<div class='plan-head'><h2>方案对照 · 区间与建议张数</h2></div>"
            "<table class='plan-table'><thead><tr><th>标的</th><th>推荐方案</th><th>方案说明</th>"
            "<th class='num'>当前比例</th><th class='num'>建议张数</th><th class='num'>历史卡玛</th>"
            "</tr></thead><tbody>" + "".join(plan_rows) + "</tbody></table>"
        )

    # ===== 回测证据（原策略卡片与结论）=====
    put_rows = "".join(
        f"<tr><td>{s}</td>"
        f"<td class='num'>{_pct(put_perfs[s]['total_return'])}</td>"
        f"<td class='num'>{_ratio(put_perfs[s]['calmar_ratio'])}</td></tr>"
        for s in order
    )
    sections = [
        {
            "no": "01", "name": "卖沽", "en": "Short Put · Cash-Secured",
            "desc": "现金担保卖出认沽，按价格带独立选参；参数平原法过滤孤峰，三标的独立回测互证。主方案按几何平均综合分选出。",
            "hero": _ratio(put_perfs[best_sym]["calmar_ratio"]),
            "hero_label": f"最优卡玛 · {best_sym}",
            "sub": f"平均收益 {avg_ret:+.1%}",
            "href": "report_shortput.html", "cta": "查看完整回测",
            "table_head": "标的 / 收益 / 卡玛", "rows": put_rows,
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
.asof {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); }}
.quote-strip {{ display:flex; align-items:stretch; border:1px solid var(--rule); margin:4px 0 30px; }}
.quote-label {{ font-family:Arial,sans-serif; font-size:10px; font-weight:700; letter-spacing:2px;
  text-transform:uppercase; color:var(--muted); padding:14px 18px; border-right:1px solid var(--rule);
  display:flex; align-items:center; white-space:nowrap; }}
.quote-cells {{ display:grid; grid-template-columns:repeat(3,1fr); flex:1; }}
.quote-cell {{ display:flex; align-items:baseline; gap:10px; padding:14px 18px;
  border-right:1px solid var(--rule); }}
.quote-cell:last-child {{ border-right:none; }}
.quote-sym {{ font-family:Arial,sans-serif; font-size:11px; font-weight:700; color:var(--muted); }}
.quote-num {{ font-size:20px; font-weight:700; font-variant-numeric:tabular-nums; }}
.quote-chg {{ font-family:Arial,sans-serif; font-size:12px; font-weight:700; font-variant-numeric:tabular-nums; }}
.quote-chg.up {{ color:var(--accent); }} .quote-chg.down {{ color:#16705a; }}
@media (max-width:640px) {{ .quote-strip {{ display:block; }}
  .quote-label {{ border-right:none; border-bottom:1px solid var(--rule); }}
  .quote-cells {{ grid-template-columns:1fr; }}
  .quote-cell {{ border-right:none; border-bottom:1px solid var(--rule); }}
  .quote-cell:last-child {{ border-bottom:none; }} }}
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
.adv-bands {{ margin-top:12px; }}
.adv-thead {{ font-family:Arial,sans-serif; font-size:9px; letter-spacing:1px; text-transform:uppercase;
  color:var(--muted); margin-bottom:3px; }}
.adv-bands table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:10px; }}
.adv-bands th, .adv-bands td {{ padding:3px 6px 3px 0; border-bottom:1px solid var(--rule); }}
.adv-bands tr.hit td {{ background:rgba(184,39,45,.10); color:var(--accent); font-weight:700; }}
.adv-bands .nowrap {{ white-space:nowrap; text-align:right; }}
.plan-head {{ margin:34px 0 10px; border-bottom:1px solid var(--ink); padding-bottom:8px; }}
.plan-head h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  text-transform:uppercase; margin:0; font-weight:700; }}
.plan-table {{ font-family:Arial,sans-serif; font-size:12px; margin-bottom:8px; }}
.plan-table th {{ font-size:10px; }}
.plan-table td {{ padding:9px 4px; }}
@media (max-width:900px) {{ .advice-grid {{ grid-template-columns:1fr; }}
  .plan-table {{ font-size:11px; }} }}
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
<title>ETF 期权卖沽：基于行情的开仓建议</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">ETF Options · Market-Driven Position Planning · {date.today().isoformat()}</div>
  <h1>ETF 期权卖沽：开仓方案与仓位测算</h1>
  <div class="lede">以最新行情为输入，给出三标的的推荐方案与建议张数。各标的采用回测定稿的主方案，按当前价格所处的仓位区间测算；策略依据与回测证据附后。<br><span class="asof">行情基准日 {snap_display} · 公开源快照</span></div>

  <div class="rule"></div>
{quote_html}
  <div class="kpis">{kpi_html}</div>

{advice_html}

  <div class="verdict">
    <div class="verdict-kicker">依据 · The Evidence</div>
    <p>以上建议来自各标的回测定稿的主方案：三标的平均收益 {_pct(avg_ret)}、平均最大回撤 {_pct(avg_dd)}，最优卡玛 {_ratio(put_perfs[best_sym]['calmar_ratio'])}（{best_sym}）。<strong>各标的独立选参、不可跨标的套用区间——参数平原法过滤孤峰后，主方案按收益与卡玛的几何平均综合分选出。</strong>三标的卡玛均低于 1，仓位需保守。</p>
  </div>

  <div class="entries-head"><h2>回测证据 · 卖沽研究入口</h2><span>点击卡片查看完整回测与参数扫描</span></div>
  <div class="entries">
{section_html}
  </div>

  <div class="note"><strong>方法边界</strong>：建议张数按当前点位对应的仓位区间与账户权益测算，是策略规定的新开仓参考，不是回测中的真实持仓——真实持仓是历史移仓累积的结果，张数可能更多。卖沽承担单边下行风险，最大回撤来自标的持续下跌。三标的均已做多重检验校正（DSR）——扣除选参试验次数后夏普均<b>不显著</b>；分段检验显示前后两段均盈利，但参数由全样本调出、并非严格样本外。本页仅作样本内探索，<b>不构成投资建议</b>。方法边界见各页末章。</div>
  <div class="src">行情来源：公开源日度快照（新浪 ETF 日 K + 期权链）· 方案来源：全样本回测定稿主方案 · 口径与更新机制见 docs/public_data_update.md · 生成于 {date.today().isoformat()}</div>
</div>
</body></html>
"""


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"首页已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
