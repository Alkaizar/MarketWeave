"""生成 HTML 格式的卖沽移仓回测报告。

从 outputs/backtest/report_data.json 读取数据，生成浅底研报风 HTML，
包含绩效卡、权益曲线（ECharts）、逐月移仓明细表与中英双语术语说明。
"""

from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
OUTPUT_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report.html"


def _fmt_pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def _fmt_money(value: float) -> str:
    sign = "+" if value > 0 else ""
    return f"{sign}¥{value:,.0f}"


def _build_daily_events(trades: list[dict]) -> list[dict]:
    """把逐笔交易合并为按日期的事件流。

    第 N 笔的 exit_date 等于第 N+1 笔的 entry_date，是同一移仓日。
    合并后每个日期一行：首次开仓、移仓（平旧+开新）、末端平仓。

    Args:
        trades: report_data.json 中的逐笔记录。

    Returns:
        按日期排序的事件字典列表。
    """
    events: dict[str, dict] = {}
    cumulative = 0.0
    for idx, t in enumerate(trades):
        entry, exit_ = t["entry_date"], t["exit_date"]
        pnl = float(t.get("pnl") or 0.0)
        target = str(t.get("roll_target", ""))
        is_final = target == "FINAL CLOSE"

        # 首次开仓：仅第一笔的 entry_date 会新建"开仓"事件
        if idx == 0:
            events[entry] = {
                "date": entry,
                "action": "首次开仓 Initial Entry",
                "spot": float(t.get("spot_at_entry") or 0.0),
                "closed": "—",
                "closed_mat": "",
                "opened": str(t.get("closed_name") or t.get("closed_ts_code") or "—"),
                "opened_mat": str(t.get("closed_maturity") or ""),
                "close_cost": 0.0,
                "premium": float(t.get("entry_premium") or 0.0),
                "net_cf": float(t.get("entry_premium") or 0.0),
                "count": int(t.get("contracts_count") or 0),
                "period_pnl": 0.0,
                "cum_pnl": 0.0,
            }

        # 平仓/移仓事件：每笔的 exit_date 唯一（下一笔的 entry_date 与它同日）
        cumulative += pnl
        if is_final:
            action = "数据末端平仓 Final Close"
        elif "Net Credit" in target:
            action = "移仓 Roll (Net Credit)"
        else:
            action = "移仓 Roll"
        is_roll = not is_final
        events[exit_] = {
            "date": exit_,
            "action": action,
            "spot": float(t.get("spot_at_roll") or 0.0),
            "closed": str(t.get("closed_name") or t.get("closed_ts_code") or "—"),
            "closed_mat": str(t.get("closed_maturity") or ""),
            "opened": str(t.get("opened_name") or "—") if is_roll else "—",
            "opened_mat": str(t.get("opened_maturity") or "") if is_roll else "",
            "close_cost": float(t.get("close_cost") or 0.0),
            "premium": float(t.get("new_premium") or 0.0) if is_roll else 0.0,
            "net_cf": float(t.get("net_roll_cash_flow") or 0.0),
            "count": int(t.get("contracts_count") or 0) if is_roll else 0,
            "period_pnl": pnl,
            "cum_pnl": cumulative,
        }
    return sorted(events.values(), key=lambda e: e["date"])


def _build_trade_rows(trades: list[dict], variant: str = "20_80") -> str:
    """按日期生成移仓明细行（每个日期一行）。

    Args:
        trades: 逐笔记录
        variant: 参数组标识，用于前端切换显示
    """
    rows: list[str] = []
    for e in _build_daily_events(trades):
        net = float(e["net_cf"])
        period = float(e.get("period_pnl") or 0.0)
        cum = float(e["cum_pnl"])
        net_class = "up" if net > 0 else "down" if net < 0 else ""
        period_class = "up" if period > 0 else "down" if period < 0 else ""
        cum_class = "up" if cum > 0 else "down" if cum < 0 else ""
        closed_cell = (
            f"{e['closed']}<br><span class='sub'>到期 {e['closed_mat']}</span>"
            if e["closed"] != "—"
            else "—"
        )
        opened_cell = (
            f"{e['opened']}<br><span class='sub'>到期 {e['opened_mat']}</span>"
            if e["opened"] != "—"
            else "—"
        )
        rows.append(
            f"<tr class='detail-row' data-variant='{variant}'>"
            f"<td>{e['date']}</td>"
            f"<td class='tag'>{e['action']}</td>"
            f"<td class='num'>{e['spot']:.3f}</td>"
            f"<td class='code'>{closed_cell}</td>"
            f"<td class='code'>{opened_cell}</td>"
            f"<td class='num'>{e['count'] or '—'}</td>"
            f"<td class='num'>{e['premium']:,.0f}</td>"
            f"<td class='num'>{e['close_cost']:,.0f}</td>"
            f"<td class='num {net_class}'>{_fmt_money(net)}</td>"
            f"<td class='num {period_class}'>{_fmt_money(period)}</td>"
            f"<td class='num {cum_class}'>{_fmt_money(cum)}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def _extract_script() -> str:
    """返回内联 JS，供生成后做语法校验。"""
    return "PLACEHOLDER"


def build_html() -> str:
    """生成完整 HTML 字符串。"""
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    perf_main = data["perf_main"]
    perf_bl = data["perf_bl"]
    perf_bh = data["perf_bh"]
    trades = data["trades"]
    equity = data["equity"]

    dates_json = json.dumps(equity["dates"])
    buyhold_json = json.dumps(equity["buyhold"])
    fixed_json = json.dumps(equity["curves"]["20_80"])
    dyn_json = json.dumps(equity["curves"]["dyn_band"])
    atm_json = json.dumps(equity["baseline"])

    # 明细切换时展示的方案摘要（收益/回撤/笔数）
    variant_info = {
        "fixed": {
            "name": "固定最优 20%/80%",
            "ret": _fmt_pct(perf_main["total_return"]),
            "dd": _fmt_pct(perf_main["max_drawdown"]),
            "n": perf_main["total_trades"],
        },
        "dynamic": {
            "name": "动态最优 区间（级差 5%）",
            "ret": _fmt_pct(data["variants"]["dyn_band"]["perf"]["total_return"]),
            "dd": _fmt_pct(data["variants"]["dyn_band"]["perf"]["max_drawdown"]),
            "n": data["variants"]["dyn_band"]["perf"]["total_trades"],
        },
        "atm": {
            "name": "ATM 移仓（无净贷记）",
            "ret": _fmt_pct(perf_bl["total_return"]),
            "dd": _fmt_pct(perf_bl["max_drawdown"]),
            "n": perf_bl["total_trades"],
        },
    }
    variant_info_json = json.dumps(variant_info, ensure_ascii=False)

    # 明细表切换逻辑放最前，避免图表脚本报错时连带失效
    script = f"""
// ===== 明细表切换（独立于图表，确保始终可用）=====
const variantInfo = {variant_info_json};
function showVariant(v) {{
  document.querySelectorAll('#detailBtns .btn').forEach(function (b) {{
    b.classList.toggle('active', b.getAttribute('data-variant') === v);
  }});
  document.querySelectorAll('.detail-row').forEach(function (row) {{
    row.style.display = row.getAttribute('data-variant') === v ? '' : 'none';
  }});
  const info = variantInfo[v];
  document.getElementById('variantInfo').innerHTML =
    '<strong>当前方案：' + info.name + '</strong>' +
    '<span class="sep">|</span>累计收益 ' + info.ret +
    '<span class="sep">|</span>最大回撤 ' + info.dd +
    '<span class="sep">|</span>' + info.n + ' 笔';
}}
document.querySelectorAll('#detailBtns .btn').forEach(function (btn) {{
  btn.addEventListener('click', function () {{
    showVariant(btn.getAttribute('data-variant'));
  }});
}});
showVariant('fixed');

// ===== 权益曲线：与绩效对比口径一致 =====
const dates = {dates_json};
try {{
  if (typeof echarts === 'undefined') {{ throw new Error('ECharts 未加载'); }}
  const chart = echarts.init(document.getElementById('equityChart'));
  chart.setOption({{
    tooltip: {{ trigger: 'axis' }},
    legend: {{ data: ['固定最优 20/80', '动态最优 区间', 'ATM 移仓(无净贷记)', 'ETF 买入持有'], top: 0 }},
    grid: {{ left: 60, right: 20, top: 40, bottom: 40 }},
    xAxis: {{ type: 'category', data: dates }},
    yAxis: {{ type: 'value', scale: true }},
    series: [
      {{ name: '固定最优 20/80', type: 'line', data: {fixed_json}, showSymbol: false,
        lineStyle: {{ width: 2 }}, itemStyle: {{ color: '#c0392b' }} }},
      {{ name: '动态最优 区间', type: 'line', data: {dyn_json}, showSymbol: false,
        lineStyle: {{ width: 1.5 }}, itemStyle: {{ color: '#16855a' }} }},
      {{ name: 'ATM 移仓(无净贷记)', type: 'line', data: {atm_json}, showSymbol: false,
        lineStyle: {{ width: 1.5 }}, itemStyle: {{ color: '#2980b9' }} }},
      {{ name: 'ETF 买入持有', type: 'line', data: {buyhold_json}, showSymbol: false,
        lineStyle: {{ width: 1.5, type: 'dashed' }}, itemStyle: {{ color: '#999' }} }}
    ]
  }});
  window.addEventListener('resize', function () {{ chart.resize(); }});
}} catch (e) {{
  document.getElementById('equityChart').innerHTML =
    '<div style="padding:40px;text-align:center;color:#9ca3af;font-size:13px;">图表加载失败（需联网加载 ECharts）：' + e.message + '</div>';
}}
"""

    # 明细表三个卖沽方案（与绩效表一致）
    all_trade_rows: list[str] = []
    for key, label in (
        ("fixed", data["trades"]),
        ("dynamic", data["variants"]["dyn_band"]["trades"]),
        ("atm", data["trades_bl"]),
    ):
        all_trade_rows.append(_build_trade_rows(label, variant=key))
    trade_rows = "\n".join(all_trade_rows)

    # 三组参数对照行
    variant_rows: list[str] = []
    labels = {
        "30_80": "30% / 80%（固定）",
        "20_80": "20% / 80%（固定·主方案）",
        "30_70": "30% / 70%（固定）",
        "dyn_band": "动态区间 25%→0%（级差 5%）",
        "dyn_formula": "动态公式 K=0.5（33%→12%）",
        "dyn_step10": "动态区间 50%→0%（级差 10%）",
    }
    for key in (
        "30_80",
        "20_80",
        "30_70",
        "dyn_band",
        "dyn_step10",
        "dyn_formula",
    ):
        perf = data["variants"][key]["perf"]
        variant_rows.append(
            "<tr>"
            f"<td><strong>{labels[key]}</strong></td>"
            f"<td class='{'up' if perf['total_return'] > 0 else 'down'}'>{_fmt_pct(perf['total_return'])}</td>"
            f"<td>{_fmt_pct(perf['annualized_return'])}</td>"
            f"<td class='down'>{_fmt_pct(perf['max_drawdown'])}</td>"
            f"<td>{_fmt_pct(perf['win_rate'])}</td>"
            f"<td>{_fmt_money(perf['realized_pnl'])}</td>"
            f"<td>{_fmt_money(perf['net_roll_cash_flow'])}</td>"
            "</tr>"
        )
    variant_table = "\n".join(variant_rows)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>159915 卖沽移仓回测报告</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; padding: 0; font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; background: #f5f6f8; color: #1f2937; }}
.container {{ max-width: 1180px; margin: 0 auto; padding: 32px 24px 60px; }}
h1 {{ font-size: 26px; font-weight: 600; margin: 0 0 8px; }}
h2 {{ font-size: 18px; font-weight: 600; margin: 32px 0 14px; padding-bottom: 8px; border-bottom: 2px solid #e5e7eb; }}
.subtitle {{ color: #6b7280; font-size: 13px; margin-bottom: 24px; }}
.tldr {{ background: #fff; border-left: 4px solid #c0392b; border-radius: 6px; padding: 18px 22px; margin-bottom: 24px; box-shadow: 0 1px 3px rgba(0,0,0,.06); }}
.tldr h3 {{ margin: 0 0 10px; font-size: 15px; font-weight: 600; }}
.tldr p {{ margin: 6px 0; font-size: 14px; line-height: 1.7; }}
.cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 14px; margin-bottom: 24px; }}
.card {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 16px; box-shadow: 0 1px 2px rgba(0,0,0,.04); }}
.card .label {{ font-size: 12px; color: #6b7280; margin-bottom: 8px; }}
.card .value {{ font-size: 22px; font-weight: 600; }}
.card .value.up {{ color: #c0392b; }}
.card .value.down {{ color: #16855a; }}
.panel {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 18px; margin-bottom: 20px; }}
#equityChart {{ width: 100%; height: 380px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; background: #fff; }}
th {{ background: #f3f4f6; padding: 9px 8px; text-align: left; font-weight: 600; border-bottom: 2px solid #e5e7eb; white-space: nowrap; }}
td {{ padding: 7px 8px; border-bottom: 1px solid #f0f1f3; white-space: nowrap; }}
tr:hover td {{ background: #fafafa; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
th.num {{ text-align: right; }}
.daily th {{ vertical-align: bottom; }}
.daily td {{ vertical-align: middle; }}
.daily .code {{ white-space: normal; line-height: 1.35; min-width: 150px; }}
.up {{ color: #c0392b; }}
.down {{ color: #16855a; }}
.tag {{ font-size: 11px; color: #6b7280; }}
.en {{ font-size: 10.5px; font-weight: 400; color: #9ca3af; }}
.code {{ font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 11px; }}
.sub {{ color: #9ca3af; font-size: 10px; }}
.table-wrap {{ overflow-x: auto; border: 1px solid #e5e7eb; border-radius: 8px; }}
.compare {{ width: 100%; max-width: 820px; }}
.compare td, .compare th {{ padding: 10px 12px; }}
.note {{ font-size: 13px; color: #4b5563; line-height: 1.8; }}
.note li {{ margin-bottom: 6px; }}
.btn-group {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }}
.btn {{ padding: 6px 12px; font-size: 12px; border: 1px solid #d1d5db; border-radius: 6px; background: #fff; color: #4b5563; cursor: pointer; }}
.btn:hover {{ background: #f3f4f6; }}
.btn.active {{ background: #185FA5; color: #fff; border-color: #185FA5; }}
.variant-info {{ background: #eff6ff; border: 1px solid #dbeafe; border-radius: 6px; padding: 10px 14px; margin-bottom: 12px; font-size: 13px; color: #1e40af; }}
.variant-info strong {{ font-size: 14px; }}
.variant-info .sep {{ color: #93c5fd; margin: 0 10px; }}
.footer {{ margin-top: 30px; font-size: 12px; color: #9ca3af; text-align: center; }}
</style>
</head>
<body>
<div class="container">
<h1>159915 ETF 卖沽移仓回测报告</h1>
<div class="subtitle">Short Put Rolling Backtest · 初始资金 ¥1,000,000 · 全样本 975 个交易日 · 生成于 2026-11-28</div>

<div class="tldr">
<h3>结论先行 TL;DR</h3>
<p>六组参数对照：<strong>固定 20%/80% 收益最高</strong>（{_fmt_pct(data['variants']['20_80']['perf']['total_return'])}）；<strong>动态区间级差 5% 回撤最小</strong>（{_fmt_pct(data['variants']['dyn_band']['perf']['max_drawdown'])}，收益 {_fmt_pct(data['variants']['dyn_band']['perf']['total_return'])}）。级差加大到 10% 后反而恶化（收益 {_fmt_pct(data['variants']['dyn_step10']['perf']['total_return'])}、回撤 {_fmt_pct(data['variants']['dyn_step10']['perf']['max_drawdown'])}）——低位 50% 下限过重，抵消了高位空仓的优势。</p>
<p>核心结论：价格越高下限越低的方向有效，但级差不宜过大；5% 级差（25%→0%）在收益与回撤间取得最佳平衡。</p>
<p>与 ETF 买入持有（Buy &amp; Hold，收益 {_fmt_pct(perf_bh['total_return'])}、回撤 {_fmt_pct(perf_bh['max_drawdown'])}）相比，卖沽策略以放弃上行为代价，换取显著更小的回撤。</p>
<p>净贷记滚仓（Net Credit Roll）在 {int(sum(1 for t in trades if float(t['net_roll_cash_flow']) > 0))}/{len(trades)} 笔实现正现金流。季月兜底（下月不满足时展期至季月）已启用，大跌月份通过提高行权价（Roll Up）与区间内加张数凑净贷记，但牺牲反弹时的上行。</p>
<p><strong>净贷记是滚仓当日现金流（Net roll cash flow），不是利润（Not profit）。</strong>旧仓亏损在买回时已实现，新权利金不能追溯修复。</p>
</div>

<div class="cards">
<div class="card"><div class="label">累计收益 Total Return</div><div class="value up">{_fmt_pct(perf_main['total_return'])}</div></div>
<div class="card"><div class="label">年化收益 Annualized</div><div class="value up">{_fmt_pct(perf_main['annualized_return'])}</div></div>
<div class="card"><div class="label">最大回撤 Max Drawdown</div><div class="value down">{_fmt_pct(perf_main['max_drawdown'])}</div></div>
<div class="card"><div class="label">胜率 Win Rate</div><div class="value">{_fmt_pct(perf_main['win_rate'])}</div></div>
<div class="card"><div class="label">交易笔数 Trades</div><div class="value">{perf_main['total_trades']}</div></div>
<div class="card"><div class="label">已实现损益 Realized P&L</div><div class="value up">{_fmt_money(perf_main['realized_pnl'])}</div></div>
</div>

<h2>绩效对比 Performance Comparison</h2>
<div class="panel">
<table class="compare">
<tr><th>指标 Metric</th><th>固定最优 Net Credit (20/80)<br><span class="en">Best Fixed</span></th><th>动态最优 Net Credit (区间)<br><span class="en">Best Dynamic</span></th><th>ATM 移仓(无净贷记)<br><span class="en">ATM Roll</span></th><th>ETF 买入持有<br><span class="en">Buy &amp; Hold</span></th></tr>
<tr><td>累计收益 Total Return</td><td>{_fmt_pct(perf_main['total_return'])}</td><td>{_fmt_pct(data['variants']['dyn_band']['perf']['total_return'])}</td><td>{_fmt_pct(perf_bl['total_return'])}</td><td>{_fmt_pct(perf_bh['total_return'])}</td></tr>
<tr><td>年化收益 Annualized Return</td><td>{_fmt_pct(perf_main['annualized_return'])}</td><td>{_fmt_pct(data['variants']['dyn_band']['perf']['annualized_return'])}</td><td>{_fmt_pct(perf_bl['annualized_return'])}</td><td>{_fmt_pct(perf_bh['annualized_return'])}</td></tr>
<tr><td>最大回撤 Max Drawdown</td><td>{_fmt_pct(perf_main['max_drawdown'])}</td><td>{_fmt_pct(data['variants']['dyn_band']['perf']['max_drawdown'])}</td><td>{_fmt_pct(perf_bl['max_drawdown'])}</td><td>{_fmt_pct(perf_bh['max_drawdown'])}</td></tr>
<tr><td>胜率 Win Rate</td><td>{_fmt_pct(perf_main['win_rate'])}</td><td>{_fmt_pct(data['variants']['dyn_band']['perf']['win_rate'])}</td><td>{_fmt_pct(perf_bl['win_rate'])}</td><td>—</td></tr>
<tr><td>已实现损益 Realized P&amp;L</td><td>{_fmt_money(perf_main['realized_pnl'])}</td><td>{_fmt_money(data['variants']['dyn_band']['perf']['realized_pnl'])}</td><td>{_fmt_money(perf_bl['realized_pnl'])}</td><td>—</td></tr>
<tr><td>滚仓净现金流 Net Roll CF</td><td>{_fmt_money(perf_main['net_roll_cash_flow'])}</td><td>{_fmt_money(data['variants']['dyn_band']['perf']['net_roll_cash_flow'])}</td><td>{_fmt_money(perf_bl['net_roll_cash_flow'])}</td><td>—</td></tr>
</table>
</div>

<h2>参数对照 Parameter Sensitivity（担保下限/上限 Collateral Min/Max）</h2>
<div class="panel">
<table class="compare">
<tr><th>下限/上限 Min/Max</th><th>累计收益<br><span class="en">Total Return</span></th><th>年化收益<br><span class="en">Annualized</span></th><th>最大回撤<br><span class="en">Max Drawdown</span></th><th>胜率<br><span class="en">Win Rate</span></th><th>已实现损益<br><span class="en">Realized P&amp;L</span></th><th>滚仓净现金流<br><span class="en">Net Roll CF</span></th></tr>
{variant_table}
</table>
</div>

<h2>权益曲线 Equity Curve（与绩效对比方案一致）</h2>
<div class="panel"><div id="equityChart"></div></div>

<h2>策略规则 Strategy Rules</h2>
<div class="panel">
<ul class="note">
<li>开仓 Entry：严格平值 ATM（|K−S| 最小，等距取虚值 OTM）</li>
<li>担保 Collateral：下限 20%、上限 80%（主方案），动态下限可按标的价格调整；张数 = floor(担保额 ÷ K × Contract Multiplier)</li>
<li>移仓 Roll Out：到期前 5 个交易日 / 5 trading days before expiry</li>
<li>目标月 Target month：下月 Next month，标准合约优先 Prefer standard contracts</li>
<li>分红 Dividend：持仓期不因分红移仓 Hold through dividend</li>
<li>止损 Stop loss：无 None（纯日历 Pure calendar）</li>
<li>成本 Cost：¥2/张/边，滑点 0（结算价成交假设 Settlement price proxy）</li>
</ul>
</div>

<h2>逐日移仓明细 Daily Roll Events（与绩效对比方案一致）</h2>
<div class="btn-group" id="detailBtns">
<button class="btn active" data-variant="fixed">固定最优 20/80</button>
<button class="btn" data-variant="dynamic">动态最优 区间</button>
<button class="btn" data-variant="atm">ATM 移仓(无净贷记)</button>
</div>
<div class="variant-info" id="variantInfo"></div>
<div class="table-wrap">
<table class="daily">
<colgroup>
<col style="width:88px"><col style="width:130px"><col style="width:78px">
<col style="width:160px"><col style="width:160px"><col style="width:56px">
<col style="width:96px"><col style="width:96px"><col style="width:98px">
<col style="width:98px"><col style="width:100px">
</colgroup>
<thead><tr>
<th>日期<br><span class="en">Date</span></th>
<th>动作<br><span class="en">Action</span></th>
<th class="num">ETF 价格<br><span class="en">Spot</span></th>
<th>平仓合约<br><span class="en">Closed Contract</span></th>
<th>开仓合约<br><span class="en">Opened Contract</span></th>
<th class="num">张数<br><span class="en">Contracts</span></th>
<th class="num">开仓权利金<br><span class="en">Premium</span></th>
<th class="num">平仓成本<br><span class="en">Close Cost</span></th>
<th class="num">净现金流<br><span class="en">Net CF</span></th>
<th class="num">当期损益<br><span class="en">Period P&amp;L</span></th>
<th class="num">累计损益<br><span class="en">Cumulative P&amp;L</span></th>
</tr></thead>
<tbody>
{trade_rows}
</tbody>
</table>
</div>

<h2>方法边界 Limitations</h2>
<div class="panel">
<ul class="note">
<li>首月：数据首个交易日（2022-09-19）按严格平值开仓；末月：数据末日（2026-09-24）强制平仓（FINAL CLOSE），因持仓合约到期日在数据范围之外，非策略移仓。</li>
<li>移仓时平仓与开仓合约属不同到期月：平旧仓（Buy to Close）后，开下月新仓（Sell to Open）。明细表列名后附到期日以便核对。</li>
<li>成交价用结算价代理（Settlement price proxy），无盘口买卖价（No bid-ask quotes）。</li>
<li>权益曲线在持仓期间不反映期权浮动盈亏（Equity curve excludes mark-to-market between rolls）。</li>
<li>滑点设为 0（Slippage = 0），需按券商实际费率调整。</li>
<li>原始数据不入库（Raw data not in git），复现需 data/ 下 CSV。</li>
</ul>
</div>

<div class="footer">术语对照见 docs/glossary.md · Bilingual glossary in docs/glossary.md</div>
</div>
<script>
{script}
</script>
</body>
</html>
"""


def main() -> int:
    """生成 HTML 报告，并抽取内联 JS 供语法校验。"""
    html = build_html()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(html, encoding="utf-8")
    # 抽取内联 JS 到临时文件，供 node --check 校验
    start = html.rfind("<script>")
    end = html.rfind("</script>")
    if start != -1 and end != -1:
        js = html[start + len("<script>") : end]
        check_path = OUTPUT_PATH.parent / "_check.js"
        check_path.write_text(js, encoding="utf-8")
    print(f"HTML 报告已生成: {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
