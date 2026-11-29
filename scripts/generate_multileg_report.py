"""生成多腿策略回测报告（独立页面 report_multileg.html）。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from generate_report import build_nav  # 全站统一报头

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA = PROJECT_ROOT / "outputs" / "backtest" / "multileg_data.json"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "report_multileg.html"


def _pct(v: float) -> str:
    return f"{v * 100:.2f}%"


def _ratio(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


def build_html() -> str:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    symbols = list(data["symbols"])
    strategies = list(data["symbols"][symbols[0]].keys())
    today = str(date.today())

    # 每个策略：选各标的收益最高参数组，计算三标的平均收益/回撤
    overview_rows = []
    for st in strategies:
        label = data["symbols"][symbols[0]][st]["label"]
        desc = data["symbols"][symbols[0]][st]["description"]
        best_by_sym = {}
        for sym in symbols:
            variants = data["symbols"][sym][st]["variants"]
            best_key = max(variants, key=lambda k: variants[k]["perf"]["total_return"])
            best_by_sym[sym] = (best_key, variants[best_key]["perf"])
        avg_ret = sum(p["total_return"] for _, p in best_by_sym.values()) / len(symbols)
        avg_dd = sum(p["max_drawdown"] for _, p in best_by_sym.values()) / len(symbols)
        cells = "".join(
            f"<td class='num {'pos' if best_by_sym[s][1]['total_return'] >= 0 else 'neg'}'>"
            f"{_pct(best_by_sym[s][1]['total_return'])}<br><span class='tag'>{_ratio(best_by_sym[s][1].get('calmar_ratio'))}</span></td>"
            for s in symbols
        )
        overview_rows.append(
            f"<tr><td><strong>{label}</strong><br><span class='tag'>{desc[:60]}</span></td>"
            f"<td class='num'>{_pct(avg_ret)}</td><td class='num'>{_pct(avg_dd)}</td>"
            f"{cells}</tr>"
        )

    # 每策略详情表：全部参数组 × 标的
    detail_sections = []
    for st in strategies:
        label = data["symbols"][symbols[0]][st]["label"]
        src = data["symbols"][symbols[0]][st]["source"]
        rows = []
        variant_keys = list(data["symbols"][symbols[0]][st]["variants"])
        for vk in variant_keys:
            cells = []
            for sym in symbols:
                v = data["symbols"][sym][st]["variants"][vk]
                p = v["perf"]
                mark = " ★" if p["total_return"] == max(
                    x["perf"]["total_return"]
                    for x in data["symbols"][sym][st]["variants"].values()
                ) else ""
                cells.append(
                    f"<td class='num {'pos' if p['total_return'] >= 0 else 'neg'}'>"
                    f"{_pct(p['total_return'])}{mark}<br>"
                    f"<span class='tag'>回撤{_pct(p['max_drawdown'])} · 卡玛{_ratio(p.get('calmar_ratio'))}</span></td>"
                )
            rows.append(
                f"<tr><td>{data['symbols'][symbols[0]][st]['variants'][vk]['label']}</td>"
                + "".join(cells) + "</tr>"
            )
        head = "".join(f"<th class='num'>{s}</th>" for s in symbols)
        detail_sections.append(f"""
<div class="section mobile-hide">
  <h2>{label}</h2>
  <p class="hint">来源：{src}</p>
  <div class="panel"><table>
    <thead><tr><th>参数组</th>{head}</tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table></div>
</div>""")

    css = """
:root { --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }
* { box-sizing:border-box; }
body { margin:0; padding:0; font-family:Georgia,"Songti SC","Times New Roman",serif; background:var(--paper); color:var(--ink); }
.mast { max-width:1180px; margin:0 auto; padding:18px 32px 12px; border-bottom:3px double var(--ink); display:flex; justify-content:space-between; align-items:baseline; }
.mast .brand { font-size:20px; font-weight:700; }
.mast .brand em { color:var(--accent); font-style:normal; }
.mast .date { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); letter-spacing:.5px; }
.tabbar { position:sticky; top:0; z-index:100; background:rgba(244,241,232,.97); backdrop-filter:blur(8px); border-bottom:1px solid var(--rule); }
.tabbar-inner { max-width:1180px; margin:0 auto; padding:0 32px; display:flex; gap:0; }
.tab { display:inline-block; min-width:104px; padding:11px 16px; text-align:center; font-family:Arial,sans-serif; font-size:12px; font-weight:600; color:var(--muted); text-decoration:none; border-right:1px solid var(--rule); border-bottom:3px solid transparent; margin-bottom:-1px; }
.tab:first-child { border-left:1px solid var(--rule); }
.tab:hover { color:var(--accent); background:rgba(184,39,45,.04); }
.tab.active { color:var(--accent); border-bottom-color:var(--accent); background:var(--paper); }
.wrap { max-width:1180px; margin:0 auto; padding:48px 32px 60px; }
.kicker { font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent); margin-bottom:18px; }
h1 { font-size:44px; line-height:1.16; margin:0 0 20px; font-weight:700; }
.lede { font-size:18px; color:#333; line-height:1.75; max-width:740px; }
.section { margin-bottom:40px; scroll-margin-top:20px; }
.section h2 { font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px; text-transform:uppercase; border-bottom:1px solid var(--ink); padding-bottom:8px; margin:0 0 6px; }
.section .hint { font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:0 0 16px; }
.panel { border-top:1px solid var(--rule); padding:16px 0 0; }
table { width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:13px; }
th { border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }
td { border-bottom:1px solid var(--rule); padding:10px 8px; }
td.num,th.num { text-align:right; font-variant-numeric:tabular-nums; }
.pos { color:var(--accent); } .neg { color:#16705a; }
.tag { font-size:10px; color:var(--muted); }
.note { font-family:Arial,sans-serif; font-size:13px; color:#444; line-height:1.9; }
.footer { margin-top:32px; border-top:1px solid var(--rule); padding-top:16px; font-family:Arial,sans-serif; font-size:10px; color:var(--muted); text-align:center; font-style:italic; }
@media (max-width:900px) {
  .tabbar-inner { padding:0 20px; overflow-x:auto; -webkit-overflow-scrolling:touch; scrollbar-width:none; }
  .tabbar-inner::-webkit-scrollbar { display:none; }
  .tab { min-width:88px; padding:10px 12px; font-size:11px; }
  h1 { font-size:34px; }
}
@media (max-width:640px) {
  .mast { padding:12px 16px 10px; }
  .mast .brand { font-size:16px; }
  .mast .date { font-size:9px; }
  .tabbar-inner { padding:0 12px; }
  .tab { min-width:76px; padding:10px 12px; font-size:11px; }
  .wrap { padding:28px 16px 48px; }
  h1 { font-size:26px; }
  .lede { font-size:15px; }
  .mobile-hide { display:none !important; }
  .note { font-size:12px; }
}
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>多策略期权回测 · 对比报告</title>
<style>{css}</style></head><body>
{build_nav("多策略", symbols)}
<div class="wrap">
  <div class="kicker">Multi-Strategy Options Backtest · Research Note</div>
  <h1>ETF 期权多策略回测 · 横向对比</h1>
  <div class="lede">按卖沽回测的同一逻辑（机械滚动、每月移仓、多参数组、三标的、共同区间）逐个回测主流期权策略，检验"卖沽是不是最优"。</div>
  <div class="section" style="margin-top:44px">
    <h2>策略族总览</h2>
    <p class="hint">每策略取各标的收益最高参数组；数字为累计收益，下行为卡玛比率。★ 见各策略详情。</p>
    <div class="panel"><table>
      <thead><tr><th>策略</th><th class="num">平均收益</th><th class="num">平均回撤</th>{''.join(f'<th class="num">{s}</th>' for s in symbols)}</tr></thead>
      <tbody>{''.join(overview_rows)}</tbody>
    </table></div>
  </div>
  {''.join(detail_sections)}
  <div class="section">
    <h2>方法与来源</h2>
    <div class="panel"><ul class="note">
      <li>共同区间 {data['meta']['start']} 起，三标的各用自己档位对应的期权合约；每个移仓日平旧组合、开新组合。</li>
      <li>成交价用结算价代理；手续费 ¥2/张/边，滑点 0；空腿按上交所保证金公式 + 20% 上浮冻结担保。</li>
      <li>权益 = 现金 + 空腿担保 + 现货市值；逐笔 pnl 之和与权益变动一致（已验证）。</li>
      <li>方法论来源：富途期权组合简介、瑞达期货《期权市场策略回顾与效果评估》（一手）；实测参考：雪球社区（非一手，仅作方法启示，结论以本回测数据为准）。</li>
      <li>买入跨式为对照组——买方长期付出 Theta，预期表现弱于卖方策略。</li>
      <li>风险提示：回测不构成投资建议；裸卖策略风险无限，实盘须严格风控。</li>
    </ul></div>
  </div>
  <div class="footer">生成于 {today} · 数据 outputs/backtest/multileg_data.json · 配置 config/multileg_registry.yaml</div>
</div>
</body></html>
"""


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"多策略报告已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
