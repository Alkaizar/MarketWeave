"""生成卖宽跨专项报告页 report_strangle.html。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA = PROJECT_ROOT / "outputs" / "backtest" / "strangle_scan.json"
DYNAMIC_DATA = PROJECT_ROOT / "outputs" / "backtest" / "dynamic_ratio.json"
OUTPUT = PROJECT_ROOT / "outputs" / "backtest" / "report_strangle.html"

GROUPS = {
    "A_卖购跨度": "A · 卖购跨度（P 腿固定 OTM1）",
    "B_卖沽跨度": "B · 卖沽跨度（C 腿取 A 组最优）",
    "C_比例": "C · P:C 张数比例",
    "D_按价格调整": "D · 按标的价格动态调整 C 腿档位",
}


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def build_html() -> str:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    symbols = list(data["symbols"])
    from generate_report import build_nav
    nav = build_nav("卖宽跨", symbols)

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

    css = """
:root { --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }
* { box-sizing:border-box; }
body { margin:0; background:var(--paper); color:var(--ink); font-family:Georgia,"Songti SC",serif; }
.mast { max-width:1180px; margin:0 auto; padding:18px 32px 12px; border-bottom:3px double var(--ink); display:flex; justify-content:space-between; align-items:baseline; }
.mast .brand { font-size:20px; font-weight:700; }
.mast .brand em { color:var(--accent); font-style:normal; }
.mast .date { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }
.tabbar { position:sticky; top:0; z-index:100; background:rgba(244,241,232,.97); backdrop-filter:blur(8px); border-bottom:1px solid var(--rule); }
.tabbar-inner { max-width:1180px; margin:0 auto; padding:0 32px; display:flex; gap:0; overflow-x:auto; scrollbar-width:none; }
.tabbar-inner::-webkit-scrollbar { display:none; }
.tab { display:inline-block; min-width:104px; padding:11px 16px; text-align:center; font-family:Arial,sans-serif; font-size:12px; font-weight:600; color:var(--muted); text-decoration:none; border-right:1px solid var(--rule); border-bottom:3px solid transparent; margin-bottom:-1px; white-space:nowrap; }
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
@media (max-width:640px) { .mast,.wrap { padding-left:16px; padding-right:16px; } h1 { font-size:26px; } .tab { min-width:76px; padding:10px 12px; font-size:11px; } table { font-size:11px; } }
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


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"卖宽跨报告已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
