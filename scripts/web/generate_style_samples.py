"""生成 4 种金融报告风格的封面样例（只读真实数据，不改现有报告）。

风格来源：Economist 数据新闻 / McKinsey 投行研报 / Bloomberg 亮版 / 杂志编辑风。
输出 outputs/backtest/style_samples/*.html，供用户选择后再落地到 generate_report.py。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
DATA = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
OUTPUT_DIR = PROJECT_ROOT / "outputs" / "backtest" / "style_samples"


def _pct(v: float) -> str:
    return f"{v * 100:.2f}%"


def _ratio(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


def load_data() -> tuple[list[str], dict]:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    symbols = list(data["symbols"])
    primaries = {
        s: data["symbols"][s]["variants"][data["symbols"][s]["primary"]]
        for s in symbols
    }
    return symbols, primaries


def kpi_block(css_class: str, symbols: list[str], primaries: dict) -> str:
    avg = sum(primaries[s]["perf"]["total_return"] for s in symbols) / len(symbols)
    best = max(symbols, key=lambda s: primaries[s]["perf"]["total_return"])
    best_c = max(symbols, key=lambda s: primaries[s]["perf"].get("calmar_ratio") or -9)
    return f"""
<div class="{css_class}">
  <div class="k"><span class="kl">覆盖标的</span><span class="kv">{len(symbols)}</span><span class="ks">独立档位</span></div>
  <div class="k"><span class="kl">主方案平均收益</span><span class="kv up">{_pct(avg)}</span><span class="ks">平原法+综合分</span></div>
  <div class="k"><span class="kl">收益最优</span><span class="kv">{best}</span><span class="ks">{_pct(primaries[best]['perf']['total_return'])}</span></div>
  <div class="k"><span class="kl">最优卡玛</span><span class="kv">{_ratio(primaries[best_c]['perf'].get('calmar_ratio'))}</span><span class="ks">{best_c}</span></div>
</div>"""


def symbol_table(symbols: list[str], primaries: dict) -> str:
    rows = "".join(
        f"<tr><td>{s}</td><td class='num'>{_pct(primaries[s]['perf']['total_return'])}</td>"
        f"<td class='num'>{_pct(primaries[s]['perf']['max_drawdown'])}</td>"
        f"<td class='num'>{_ratio(primaries[s]['perf'].get('calmar_ratio'))}</td></tr>"
        for s in symbols
    )
    return f"""<table><thead><tr><th>标的</th><th class="num">累计收益</th>
<th class="num">最大回撤</th><th class="num">卡玛</th></tr></thead><tbody>{rows}</tbody></table>"""


SAMPLES: dict[str, dict[str, str]] = {
    "economist": {
        "name": "Economist 数据新闻风",
        "css": """
:root { --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }
* { box-sizing:border-box; }
body { margin:0; background:var(--paper); color:var(--ink);
  font-family:Georgia,"Songti SC","Times New Roman",serif; }
.mast { border-bottom:3px double var(--ink); padding:16px 32px 12px; display:flex;
  justify-content:space-between; align-items:baseline; }
.mast .brand { font-size:20px; font-weight:700; letter-spacing:.5px; }
.mast .brand em { color:var(--accent); font-style:normal; }
.mast .date { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); letter-spacing:1px; }
.page { max-width:1100px; margin:0 auto; padding:48px 32px 64px; }
.kicker { font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px;
  color:var(--accent); text-transform:uppercase; margin-bottom:18px; }
h1 { font-size:52px; line-height:1.15; margin:0 0 20px; font-weight:700; }
.deck { font-size:19px; line-height:1.7; max-width:720px; color:#333; margin:0 0 40px; }
.rule { border-top:1px solid var(--rule); margin:36px 0; }
.kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:0; border-top:2px solid var(--ink); border-bottom:1px solid var(--rule); }
.kpis .k { padding:18px 18px 20px 0; border-right:1px solid var(--rule); display:flex; flex-direction:column; }
.kpis .k:last-child { border-right:none; padding-right:0; }
.kpis .k:not(:first-child) { padding-left:18px; }
.kl { font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:10px; }
.kv { font-size:36px; font-weight:700; line-height:1; }
.ks { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:8px; }
.up { color:var(--accent); }
h2 { font-size:15px; font-family:Arial,sans-serif; letter-spacing:1px; text-transform:uppercase;
  border-bottom:1px solid var(--ink); padding-bottom:8px; margin:0 0 18px; }
table { width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:13px; }
th { border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }
td { border-bottom:1px solid var(--rule); padding:10px 8px; }
.num { text-align:right; font-variant-numeric:tabular-nums; }
.src { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:32px; font-style:italic; }
""",
    },
    "mckinsey": {
        "name": "McKinsey 投行研报风",
        "css": """
:root { --ink:#111; --accent:#0b3d66; --line:#d8dde3; --muted:#5f6b7a; --bg:#fff; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font-family:Arial,"Microsoft YaHei",sans-serif; }
.top { height:6px; background:var(--accent); }
.mast { max-width:1100px; margin:0 auto; padding:24px 32px; display:flex; justify-content:space-between;
  border-bottom:1px solid var(--line); font-size:12px; letter-spacing:.5px; }
.mast .brand { font-weight:700; color:var(--accent); }
.page { max-width:1100px; margin:0 auto; padding:56px 32px 72px; }
.kicker { font-size:11px; color:var(--accent); font-weight:700; letter-spacing:1.5px; margin-bottom:20px; }
h1 { font-size:46px; line-height:1.15; margin:0 0 16px; font-weight:700; letter-spacing:-1px; }
.deck { font-size:17px; line-height:1.75; color:#374151; max-width:760px; margin:0 0 44px; }
.takeaway { border-left:4px solid var(--accent); background:#f5f8fb; padding:16px 20px;
  font-size:15px; line-height:1.7; margin:0 0 44px; }
.kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:16px; margin-bottom:48px; }
.k { border:1px solid var(--line); padding:20px; }
.kl { font-size:11px; color:var(--muted); margin-bottom:12px; }
.kv { font-size:32px; font-weight:700; line-height:1; color:var(--accent); }
.ks { font-size:10px; color:var(--muted); margin-top:8px; }
.up { color:#b8272d; }
h2 { font-size:13px; letter-spacing:1.5px; color:var(--accent); text-transform:uppercase;
  margin:0 0 16px; }
table { width:100%; border-collapse:collapse; font-size:13px; }
th { border-top:2px solid var(--ink); border-bottom:1px solid var(--ink); padding:10px 8px; text-align:left; }
td { border-bottom:1px solid var(--line); padding:11px 8px; }
.num { text-align:right; font-variant-numeric:tabular-nums; }
.src { font-size:10px; color:var(--muted); margin-top:32px; }
""",
    },
    "bloomberg": {
        "name": "Bloomberg 亮版",
        "css": """
:root { --ink:#000; --blue:#0063ff; --line:#d0d5dc; --muted:#5a6472; --bg:#eef1f5; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font-family:Arial,"Microsoft YaHei",sans-serif; }
.top { background:var(--ink); color:#fff; padding:14px 28px; display:flex; justify-content:space-between; }
.top .brand { font-size:20px; font-weight:800; letter-spacing:-.5px; }
.top .tag { background:var(--blue); color:#fff; font-size:11px; padding:4px 10px; font-weight:700; }
.page { max-width:1100px; margin:0 auto; padding:40px 28px 64px; }
.kicker { font-size:11px; font-weight:700; color:var(--blue); letter-spacing:1px; margin-bottom:14px; }
h1 { font-size:56px; line-height:1.05; margin:0 0 16px; font-weight:800; letter-spacing:-2px; }
.deck { font-size:16px; line-height:1.6; max-width:760px; margin:0 0 36px; }
.kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:2px; background:var(--ink); margin-bottom:40px; }
.k { background:#fff; padding:16px; display:flex; flex-direction:column; }
.kl { font-size:10px; color:var(--muted); text-transform:uppercase; letter-spacing:.5px; margin-bottom:8px; }
.kv { font-size:34px; font-weight:800; letter-spacing:-1px; font-variant-numeric:tabular-nums; }
.ks { font-size:9px; color:var(--muted); margin-top:6px; }
.up { color:#c8102e; }
h2 { font-size:12px; font-weight:800; letter-spacing:1px; border-bottom:2px solid var(--ink);
  padding-bottom:8px; margin:0 0 14px; }
table { width:100%; border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; }
th { background:var(--ink); color:#fff; padding:8px; text-align:left; font-size:11px; }
td { border-bottom:1px solid var(--line); padding:9px 8px; }
.num { text-align:right; }
.src { font-size:9px; color:var(--muted); margin-top:28px; text-transform:uppercase; letter-spacing:.5px; }
""",
    },
    "editorial": {
        "name": "杂志编辑风",
        "css": """
:root { --paper:#fbf9f5; --ink:#22201d; --green:#1e4d3b; --brick:#a63d2f; --rule:#e2ddd2; }
* { box-sizing:border-box; }
body { margin:0; background:var(--paper); color:var(--ink);
  font-family:Georgia,"Songti SC",serif; }
.mast { padding:30px 40px 20px; border-bottom:1px solid var(--ink); max-width:1100px; margin:0 auto;
  display:flex; justify-content:space-between; align-items:baseline; }
.mast .brand { font-size:15px; font-style:italic; letter-spacing:.5px; }
.mast .issue { font-size:10px; color:#888; font-family:Arial,sans-serif; letter-spacing:2px; }
.page { max-width:1100px; margin:0 auto; padding:64px 40px 80px; }
.kicker { font-family:Arial,sans-serif; font-size:10px; letter-spacing:3px; color:var(--brick);
  text-transform:uppercase; margin-bottom:24px; }
h1 { font-size:58px; line-height:1.12; margin:0 0 24px; font-weight:400; letter-spacing:-1px; }
h1 em { font-style:italic; color:var(--green); }
.deck { font-size:18px; line-height:1.85; max-width:680px; color:#4a463f; margin:0 0 52px; }
.flourish { width:60px; height:2px; background:var(--brick); margin:0 0 52px; }
.kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:24px; margin-bottom:56px; }
.k { border-top:1px solid var(--ink); padding-top:14px; display:flex; flex-direction:column; }
.kl { font-family:Arial,sans-serif; font-size:10px; letter-spacing:1px; color:#888; margin-bottom:12px; }
.kv { font-size:38px; font-weight:400; line-height:1; }
.ks { font-family:Arial,sans-serif; font-size:10px; color:#999; margin-top:10px; }
.up { color:var(--brick); }
h2 { font-size:13px; font-family:Arial,sans-serif; letter-spacing:2px; text-transform:uppercase;
  color:var(--green); margin:0 0 20px; }
table { width:100%; border-collapse:collapse; font-size:13px; }
th { border-bottom:1px solid var(--ink); padding:10px 8px; text-align:left;
  font-family:Arial,sans-serif; font-size:11px; letter-spacing:1px; }
td { border-bottom:1px solid var(--rule); padding:12px 8px; }
.num { text-align:right; font-variant-numeric:tabular-nums; }
.src { font-size:11px; color:#999; font-style:italic; margin-top:36px; }
""",
    },
}


def build_sample(style_key: str, css: str, name: str,
                 symbols: list[str], primaries: dict) -> str:
    nav = "　".join(symbols) + "　|　多策略　|　汇总"
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>Style Samples · {name}</title><style>{css}</style></head><body>
<div class="top mast" style="padding:14px 28px">
  <span class="brand">ETF OPTIONS RESEARCH</span>
  <span class="date" style="font-family:Arial,sans-serif;font-size:10px">{nav}</span>
</div>
<div class="page">
  <div class="kicker">Short Put Rolling Backtest · Style Sample</div>
  <h1>{'ETF 期权卖沽移仓<br>多标的回测' if style_key != 'bloomberg' else 'ETF 期权卖沽移仓 多标的回测'}</h1>
  <div class="deck">现金担保卖出平值认沽，临近到期滚动移仓赚取时间价值。三个标的按各自价格带独立设计档位，参数平原法复核稳健性。</div>
  {'<div class="flourish"></div>' if style_key == 'editorial' else ''}
  {'<div class="takeaway">核心结论：主方案在三标的上均为正收益，且各标的回撤均显著低于买入持有。</div>' if style_key == 'mckinsey' else ''}
  <div class="rule" style="display:none"></div>
  {kpi_block('kpis', symbols, primaries)}
  <h2>主方案横向对比</h2>
  {symbol_table(symbols, primaries)}
  <div class="src">数据基础：真实期权回测结果 · 仅作视觉风格样例</div>
</div>
</body></html>
"""


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    symbols, primaries = load_data()
    for key, spec in SAMPLES.items():
        path = OUTPUT_DIR / f"sample_{key}.html"
        path.write_text(
            build_sample(key, spec["css"], spec["name"], symbols, primaries),
            encoding="utf-8",
        )
        print(f"样例已生成: {path}")


if __name__ == "__main__":
    main()
