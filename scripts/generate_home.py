"""生成跨策略总览页 report.html（全站默认页）。

从三套数据源读核心指标，生成三块概览卡片 + 快速入口：
  卖沽 / 卖宽跨 / 横向研究
数字自动读取，不手写。新增策略大类需在此加一块（或未来抽成配置驱动）。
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
    multileg = _load("multileg_data.json")

    symbols = list(put["symbols"])
    order = [s for s in ("510300", "510500", "159915") if s in symbols]

    # 卖沽：三标的 + 组合
    put_rows = []
    for s in order:
        p = put["symbols"][s]
        perf = p["variants"][p["primary"]]["perf"]
        put_rows.append(
            f"<tr><td>{s}</td><td class='num'>{_pct(perf['total_return'])}</td>"
            f"<td class='num'>{_pct(perf['max_drawdown'])}</td>"
            f"<td class='num'>{_ratio(perf.get('calmar_ratio'))}</td></tr>"
        )
    pf = put.get("portfolio")
    pf_perf = pf["variants"][pf["primary"]]["perf"] if pf else None
    pf_row = ""
    if pf_perf:
        pf_row = (
            f"<tr class='total'><td>组合（共享池）</td>"
            f"<td class='num'>{_pct(pf_perf['total_return'])}</td>"
            f"<td class='num'>{_pct(pf_perf['max_drawdown'])}</td>"
            f"<td class='num'>{_ratio(pf_perf.get('calmar_ratio'))}</td></tr>"
        )

    # 卖宽跨：取动态比例扫描的最优（每标的）
    st_rows = []
    for s in order:
        rows = dynamic["symbols"].get(s, [])
        if not rows:
            continue
        best = max(rows, key=lambda r: r["calmar"] if r["calmar"] is not None else -9)
        st_rows.append(
            f"<tr><td>{s}</td><td>{best['group']}</td>"
            f"<td class='num'>{_pct(best['ret'])}</td>"
            f"<td class='num'>{_ratio(best['calmar'])}</td></tr>"
        )

    # 横向研究：按策略族汇总三标的平均卡玛
    fam_names = list(multileg["symbols"].get(order[0], {}).keys()) if order else []
    fam_rows = []
    for fam in fam_names:
        calmars = []
        rets = []
        for s in order:
            variants = multileg["symbols"].get(s, {}).get(fam, {}).get("variants", {})
            if not variants:
                continue
            best = max(
                variants.values(),
                key=lambda v: v["perf"].get("calmar_ratio") or -9,
            )
            calmars.append(best["perf"].get("calmar_ratio") or 0)
            rets.append(best["perf"].get("total_return") or 0)
        if not calmars:
            continue
        label = multileg["symbols"][order[0]][fam].get("label", fam)
        avg_calmar = sum(calmars) / len(calmars)
        avg_ret = sum(rets) / len(rets)
        fam_rows.append([avg_calmar, label, avg_ret])
    fam_rows.sort(reverse=True, key=lambda x: x[0])
    top_calmar = fam_rows[0][0] if fam_rows else None
    fam_html = "".join(
        f"<tr><td>{label}{' ★' if calmar == top_calmar else ''}</td>"
        f"<td class='num'>{_pct(ret)}</td>"
        f"<td class='num'>{_ratio(calmar)}</td></tr>"
        for calmar, label, ret in fam_rows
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
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent);
  text-transform:uppercase; margin-bottom:18px; }}
h1 {{ font-size:46px; line-height:1.16; margin:0 0 18px; font-weight:700; }}
.lede {{ font-size:18px; line-height:1.75; max-width:760px; color:#333; margin-bottom:40px; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:0;
  border-top:2px solid var(--ink); }}
.block {{ padding:24px 28px 28px 0; border-right:1px solid var(--rule); border-bottom:1px solid var(--rule); }}
.block:last-child {{ border-right:none; }}
.block h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px; text-transform:uppercase;
  margin:0 0 4px; }}
.block .hint {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin:0 0 16px; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }}
th {{ border-bottom:1px solid var(--ink); padding:8px 6px; text-align:left; font-weight:600; }}
td {{ border-bottom:1px solid var(--rule); padding:8px 6px; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
tr.total td {{ border-top:1px solid var(--ink); font-weight:700; }}
.entry {{ display:inline-block; margin-top:16px; font-family:Arial,sans-serif; font-size:12px;
  font-weight:600; color:var(--accent); text-decoration:none; border-bottom:1px solid var(--accent); }}
.entry:hover {{ background:rgba(184,39,45,.06); }}
.note {{ border-left:3px solid var(--accent); background:rgba(184,39,45,.04);
  padding:14px 18px; margin-top:36px; font-family:Arial,sans-serif; font-size:13px; line-height:1.85; }}
.src {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); font-style:italic; margin-top:30px; }}
@media (max-width:640px) {{ .mast,.wrap {{ padding-left:16px; padding-right:16px; }}
  h1 {{ font-size:28px; }} .block {{ padding:20px 16px; border-right:none; }} }}
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>跨策略回测总览 · ETF 期权</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">Cross-Strategy Backtest Overview · Research Home</div>
  <h1>ETF 期权回测 · 跨策略总览</h1>
  <div class="lede">三个策略大类的核心结果汇总：卖沽（短期现金担保卖出认沽）、卖宽跨（双向卖权与动态比例）、横向研究（六类期权策略对比）。点击各块下方链接进入完整分析。</div>

  <div class="grid">
    <div class="block">
      <h2>卖沽 Short Put</h2>
      <p class="hint">主方案 · 参数平原法选参 · 共同区间 2022-09 起</p>
      <table><thead><tr><th>标的</th><th class="num">收益</th><th class="num">回撤</th><th class="num">卡玛</th></tr></thead>
      <tbody>{''.join(put_rows)}{pf_row}</tbody></table>
      <a class="entry" href="report_shortput.html">进入卖沽总览 →</a>
    </div>

    <div class="block">
      <h2>卖宽跨 Short Strangle</h2>
      <p class="hint">动态比例最优 · 低位多卖沽、高位收窄</p>
      <table><thead><tr><th>标的</th><th>方案</th><th class="num">收益</th><th class="num">卡玛</th></tr></thead>
      <tbody>{''.join(st_rows)}</tbody></table>
      <a class="entry" href="report_strangle.html">进入卖宽跨专项 →</a>
    </div>

    <div class="block">
      <h2>横向研究 Cross-Strategy</h2>
      <p class="hint">各策略族取三标的最优参数，按平均卡玛排序</p>
      <table><thead><tr><th>策略族</th><th class="num">平均收益</th><th class="num">平均卡玛</th></tr></thead>
      <tbody>{fam_html}</tbody></table>
      <a class="entry" href="report_multileg.html">进入横向对比 →</a>
    </div>
  </div>

  <div class="note"><strong>阅读提示</strong>：三类策略的风险结构不同——卖沽是单边下行风险，卖宽跨双向风险且理论上无限，买入类策略亏损有限但胜率低。卡玛比率只衡量收益与最大回撤之比，不替代对尾部风险与流动性的判断。各页方法边界与口径见对应报告。</div>
  <div class="src">数据来源 report_data.json / dynamic_ratio.json / multileg_data.json · 生成于 {date.today().isoformat()}</div>
</div>
</body></html>
"""


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"跨策略总览已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
