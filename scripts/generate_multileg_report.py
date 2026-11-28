"""生成多腿策略回测报告（独立页面 report_multileg.html）。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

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
<div class="section">
  <h2>{label}</h2>
  <p class="hint">来源：{src}</p>
  <div class="panel"><table>
    <thead><tr><th>参数组</th>{head}</tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table></div>
</div>""")

    css = """
* { box-sizing:border-box; }
body { margin:0; padding:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif; background:#eef0f3; color:#1f2937; }
.hero { background:linear-gradient(135deg,#16243a 0%,#243b57 55%,#2f4f6f 100%); color:#fff; padding:52px 24px 70px; }
.hero-inner { max-width:1180px; margin:0 auto; }
.eyebrow { font-size:12px; letter-spacing:3px; color:#93b4d4; margin-bottom:14px; }
h1 { font-size:36px; font-weight:600; margin:0 0 12px; }
.lede { font-size:15px; color:#c9d8e8; line-height:1.8; max-width:760px; }
.wrap { max-width:1180px; margin:0 auto; padding:32px 24px 60px; }
.section { margin-bottom:36px; }
.section h2 { font-size:19px; color:#16243a; margin:0 0 6px; }
.section .hint { font-size:12px; color:#8b95a3; margin:0 0 16px; }
.panel { background:#fff; border:1px solid #e3e7ec; border-radius:12px; padding:20px; }
table { width:100%; border-collapse:collapse; font-size:13px; }
th,td { border:1px solid #e8ebef; padding:10px 12px; text-align:left; }
th { background:#f6f8fa; font-weight:600; }
td.num,th.num { text-align:right; }
.pos { color:#c0392b; } .neg { color:#16855a; }
.tag { font-size:10px; color:#9ca3af; }
.note { font-size:13px; color:#4b5563; line-height:1.9; }
.nav { display:flex; gap:8px; margin-top:24px; }
.nav a { padding:7px 15px; border-radius:8px; background:rgba(255,255,255,.1); border:1px solid rgba(255,255,255,.22); color:#dce8f4; text-decoration:none; font-size:12px; }
.nav a.active { background:#fff; color:#16243a; }
.footer { margin-top:32px; text-align:center; font-size:11px; color:#9ca3af; }
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>多策略期权回测 · 对比报告</title>
<style>{css}</style></head><body>
<div class="hero"><div class="hero-inner">
  <div class="eyebrow">Multi-Strategy Options Backtest</div>
  <h1>ETF 期权多策略回测 · 横向对比</h1>
  <div class="lede">按卖沽回测的同一逻辑（机械滚动、每月移仓、多参数组、三标的、共同区间）逐个回测主流期权策略，检验"卖沽是不是最优"。</div>
  <div class="nav"><a href="report.html">汇总封面</a><a class="active" href="report_multileg.html">多策略对比</a></div>
</div></div>
<div class="wrap">
  <div class="section">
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
