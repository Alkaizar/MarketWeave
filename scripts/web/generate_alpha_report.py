"""生成卖沽「Alpha（同归）」页 report_alpha.html。

一次性实验：在期权数据共同区间内，选四标的 ETF 价格首尾差 ≤±2% 的最长区间
（2023-02-01 ~ 2026-10-29，907 交易日），各标的用同一流程重新调参
（v2 平原优先、参考价按区间中位数重算），排除标的净涨跌后比较策略表现。

证据：function_tuning_{symbol}_alpha_p2.json（独立文件，不覆盖正式证据）。
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from generate_report import FAVICON, NAV_CSS, build_nav  # noqa: E402
from universe import FUNCTION_NAMES  # noqa: E402

BT = PROJECT_ROOT / "outputs" / "backtest"
OUTPUT = BT / "report_alpha.html"
SYMBOLS = ("510050", "510300", "510500", "159915")
TAG = "alpha_p2"
WINDOW = "2023-02-01 ~ 2026-10-29"
DAYS = 907
TOL = "±2%"


def _pct(v: float) -> str:
    return f"{v:+.2%}"


def build_html(nav: str) -> str:
    sharpe_data = json.loads((BT / "alpha_sharpe.json").read_text(encoding="utf-8"))["symbols"]
    # ETF 前复权年化：区间首尾价 + 907 交易日 / 244 每年
    import pandas as pd
    years = 907 / 244
    rows = []
    summary = {}
    for sym in SYMBOLS:
        path = BT / f"function_tuning_{sym}_{TAG}.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        w = d["winner"]
        v = d["results"][w]
        p = v["perf"]
        en, zh, _ = FUNCTION_NAMES.get(w, (w.capitalize(), "", ""))
        plateau_fams = [k for k, r in d["results"].items()
                        if r.get("feasible") and r.get("plateau")]
        etf = pd.read_csv(PROJECT_ROOT / "data" / sym / "etf_daily.csv", usecols=["date", "close"])
        etf["date"] = pd.to_datetime(etf["date"])
        p0 = float(etf.loc[etf.date == "2023-02-01", "close"].iloc[0])
        p1 = float(etf.loc[etf.date == "2026-10-29", "close"].iloc[0])
        etf_ann = (p1 / p0) ** (1 / years) - 1
        summary[sym] = v["score"]
        rows.append(
            "<tr>"
            f"<td><b>{sym}</b></td>"
            f"<td>{en}（{zh}）</td>"
            f"<td class='num'><b>{v['score']:.4f}</b></td>"
            f"<td class='num up'>{_pct(p['annualized_return'])}</td>"
            f"<td class='num'>{_pct(p['max_drawdown'])}</td>"
            f"<td class='num'>{p['calmar_ratio']:.2f}</td>"
            f"<td class='num'>{v['neighbor_cv']:.3f}</td>"
            f"<td class='num'>{len(plateau_fams)}/7</td>"
            f"<td class='num'>{_pct(etf_ann)}</td>"
            f"<td class='num up'>{_pct(p['annualized_return'] - etf_ann)}</td>"
            f"<td class='num'>{sharpe_data[sym]['sharpe']:.2f}</td>"
            "</tr>"
        )
    ranked = " > ".join(
        f"{sym}（{score:.3f}）" for sym, score in
        sorted(summary.items(), key=lambda kv: -kv[1])
    )

    # 各标的全部函数的分数矩阵（观察跨平台形态差异）
    matrix_rows = []
    kinds = list(FUNCTION_NAMES.keys())
    for sym in SYMBOLS:
        d = json.loads((BT / f"function_tuning_{sym}_{TAG}.json").read_text(encoding="utf-8"))
        cells = []
        for k in kinds:
            r = d["results"].get(k, {})
            if r.get("feasible"):
                mark = " ✓" if r.get("plateau") else " ✗"
                cells.append(
                    f"<td class='num'>{r['score']:.3f}"
                    f"<span class='muted'>{mark}</span></td>"
                )
            else:
                cells.append("<td class='num muted'>—</td>")
        matrix_rows.append(f"<tr><td><b>{sym}</b></td>{''.join(cells)}</tr>")
    matrix_head = "".join(
        f"<th class='num'>{FUNCTION_NAMES[k][0]}<br>"
        f"<span class='muted'>{FUNCTION_NAMES[k][2]}</span></th>"
        for k in kinds
    )

    css = f"""
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink);
  font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif; }}
{NAV_CSS}
.wrap {{ max-width:1180px; margin:0 auto; padding:48px 32px 64px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px;
  color:var(--accent); margin-bottom:18px; }}
h1 {{ font-family:Georgia,"Songti SC",serif; font-size:36px; line-height:1.2;
  margin:0 0 18px; font-weight:700; }}
.lede {{ font-size:17px; line-height:1.8; max-width:820px; color:#333; }}
.section {{ margin-top:40px; }}
.section h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  border-bottom:1px solid var(--ink); padding-bottom:8px; margin:0 0 6px; }}
.section .hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted);
  margin:0 0 18px; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif;
  font-size:12px; background:rgba(255,255,255,.35); }}
th,td {{ padding:9px 10px; border-bottom:0.5px solid var(--rule); text-align:left; }}
th {{ font-size:11px; letter-spacing:.5px; color:var(--muted); font-weight:500; }}
td.num,th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
b {{ font-weight:700; }}
.up {{ color:var(--accent); }}
.muted {{ color:var(--muted); font-size:10px; }}
.card {{ background:rgba(255,255,255,.45); border-left:3px solid var(--accent);
  padding:14px 18px; margin:14px 0; font-family:Arial,sans-serif;
  font-size:13px; line-height:1.85; }}
.card.neutral {{ border-left-color:var(--muted); }}
@media (max-width:720px) {{ .wrap {{ padding:28px 16px 48px; }} h1 {{ font-size:28px; }}
  .lede {{ font-size:15px; }} table {{ font-size:10px; }} th,td {{ padding:6px 5px; }} }}
"""

    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
{FAVICON}
<title>Short Put · Alpha</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
<div class="kicker">Short Put · Controlled Comparison</div>
<h1>Alpha · 超额</h1>
<p class="lede">把四个标的放到同一起跑线：在区间内让各标的 ETF 价格首尾差不超过 {TOL}，
从而剔除标的净涨跌（beta）的干扰。在同一区间、同一流程下各自调参，
比较的不再是"谁涨得多"，而是策略本身在不同标的上的表现。</p>

<div class="section"><h2>实验设计</h2>
<p class="hint">一次性实验 · 生成于 {date.today().isoformat()} · 不随常规报告流程更新</p>
<div class="card">
<b>区间选择</b>：{WINDOW}，{DAYS} 个交易日（约 3.6 年）。<br>
以期权数据的共同交易日（2022-09-19 起）为基准，取 ETF 收盘价首尾差 ≤{TOL} 的最长区间。
各标的首尾差分别为：510050 +1.45%、510300 −1.89%、510500 +1.80%、159915 −0.08%。<br>
<b>为什么这样选</b>：这段区间内各标的都经历完整涨跌（最大回撤 −44% ~ −57%），
但最终几乎回到原点——净 beta 被抵消，路径波动保留，正好适合检验卖沽策略的收益能力。
</div>
<div class="card neutral">
<b>调参口径</b>：四标的均用 v2 平原优先逻辑在该区间内重新调参；
参考价取该区间 ETF 收盘价中位数（无前视）；不沿用现有主方案参数。<br>
<b>不做什么</b>：这不是 Jensen 回归 alpha（未做收益对市场的回归），
而是通过区间设计控制 beta。区间内路径波动差异仍然保留——那是卖沽策略的收益来源，不是要剔除的噪声。
</div>
</div>

<div class="section"><h2>结果 · 四标的对比</h2>
<p class="hint">各标的自身的平原最优方案 · 综合分 = g(r)×h(dd) · 分数越高越好</p>
<table><thead><tr><th>标的</th><th>胜出函数</th><th class="num">综合分</th>
<th class="num">年化收益</th><th class="num">最大回撤</th><th class="num">卡玛</th>
<th class="num">邻域 CV</th><th class="num">平原族数</th>
<th class="num">ETF 年化</th><th class="num">超额</th><th class="num">夏普</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<div class="card"><b>综合分排序</b>：{ranked}<br>
排序与全样本口径一致——即便剔除标的净涨跌，510050 仍然领先。</div>
</div>

<div class="section"><h2>各函数族表现</h2>
<p class="hint">单元格为综合分 · ✓ 平原合格 / ✗ 孤峰 · — 无可行解</p>
<table><thead><tr><th>标的</th>{matrix_head}</tr></thead>
<tbody>{''.join(matrix_rows)}</tbody></table>
<p class="hint" style="margin-top:12px">510050 的 7 个函数族全部平原合格且分数接近（0.71~0.72）——
这段区间的形态对函数选择不敏感；159915 只有 2 个族平原合格，形态适配度明显更低。</p>
</div>

<div class="section"><h2>结论与局限</h2>
<div class="card">
<b>结论</b>：排除标的净涨跌后，510050 仍是最佳标的——年化 +16.62%、回撤 −18.63%、
卡玛 0.89、夏普 2.02、7 族全部平原；159915 最弱（分数 0.350、回撤 −39.33%、仅 2 族平原）。
这说明标的本身的价格特性（波动幅度与路径）对策略上限有实质影响，
并非"参数调得好不好"的差别。
</div>
<div class="card neutral">
<b>局限</b>：① 仅一个区间，未做区间稳健性对照；② 首尾价格相同不等于路径相同，
高波动标的依然经历深回撤，策略差异部分来自波动本身；③ 策略权益曲线峰度极高（64~515），
正态假设失效——夏普 2.02 会高估风险调整表现，
DSR 校正后各标的不显著，不要把夏普当作显著性证据；④ 样本内调参，本页结果不构成样本外验证；
⑤ 结果既不改变注册表也不改变主方案，仅供方法学参考。
</div>
</div>
</div></body></html>"""


if __name__ == "__main__":
    nav = build_nav("alpha")
    OUTPUT.write_text(build_html(nav), encoding="utf-8")
    print(f"Alpha 页已生成: {OUTPUT}")
