"""生成首页 report.html（全站默认页）。

内容主线：**基于行情的开仓建议**——按当前点位给出各标的的推荐方案与建议张数，
并展示方案的具体档位规则。回测证据与策略入口下移作为依据。

风格沿用研究首页：米色纸底、红色强调、Georgia 衬线标题、四栏 KPI、边框卡片、结论条。
所有数字从 JSON 自动读取，不手写；advice.json 缺失时建议区不显示，不编造数据。
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
# 跨目录 import 前先注入所有脚本目录（不依赖其他模块的副作用）
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from generate_report import FAVICON, NAV_CSS, build_nav  # noqa: E402
from select_primary import absolute_score  # noqa: E402  选主口径的唯一真相源：g(r)×h(dd)
from universe import name as _symbol_name  # noqa: E402
from universe import registry_symbols as _registry_symbols  # noqa: E402
from universe import symbols as _universe_symbols  # noqa: E402

BT = PROJECT_ROOT / "outputs" / "backtest"
OUTPUT = BT / "report.html"
REGISTRY = PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml"

# 展示名与标的顺序统一从 universe 读（参数化，新增标的无需改脚本）

SYMBOL_NAMES = {s: _symbol_name(s) for s in _universe_symbols()}

# 仅展示行情、尚无回测结果的标的（排在最后）。
# 回测/建议数据齐备后，把它从此处移除即可——脚本会自动按正常卡片渲染。
def _local_quote(symbol: str) -> tuple[float, float, str, str] | None:
    """读标的行情（现价、涨跌幅%、日期、来源）。

    仅用于 quote_only 标的：优先读定时任务更新的 github_feed 快照，
    回退本地 Tushare 日线；来源与日期在卡内标注，口径不混淆。
    """
    import csv

    candidates = [
        (PROJECT_ROOT / "data" / "github_feed" / symbol / "etf_daily.csv", "公开源快照"),
        (PROJECT_ROOT / "data" / symbol / "etf_daily.csv", "本地日线 · Tushare"),
    ]
    for path, source in candidates:
        if not path.is_file():
            continue
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows:
            continue
        last = rows[-1]
        try:
            close = float(last["close"])
            pct = float(last["pct_chg"])
        except (KeyError, ValueError, TypeError):
            continue
        return close, pct, last.get("date") or last.get("trade_date", ""), source
    return None


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _ratio(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


def _load(name: str) -> dict:
    return json.loads((BT / name).read_text(encoding="utf-8"))


def sample_floor_curve(variant: dict, n: int = 48) -> list[tuple[float, float]]:
    """密集采样方案的仓位函数，供首页画连续曲线（非阶梯）。

    formula 模式在 0.45~1.85 倍参考价之间等距取 n 点，逐点取函数真值；
    band 模式（历史离散档位）按档位边界返回阶梯点，保持兼容。
    """
    params = variant["params"]
    if "strategy.dynamic_floor.bands" in params:
        bands = params["strategy.dynamic_floor.bands"]
        pts: list[tuple[float, float]] = [(0.0, bands[0]["ratio"])]
        for b in bands:
            pts.extend([(b["upper"], bands[0]["ratio"]), (b["upper"], b["ratio"])])
        return pts
    from optionlab.backtest.config import DynamicFloorParams
    from optionlab.backtest.contracts import resolve_floor

    kwargs = {
        "enabled": True,
        "mode": "formula",
        "formula_type": params["strategy.dynamic_floor.formula_type"],
        "formula_ref": params["strategy.dynamic_floor.formula_ref"],
    }
    for key in ("formula_c", "formula_lambda", "formula_alpha", "formula_x0", "formula_b"):
        fk = f"strategy.dynamic_floor.{key}"
        if fk in params:
            kwargs[key] = params[fk]
    cfg = DynamicFloorParams(**kwargs)
    ref = cfg.formula_ref
    return [
        (round(ref * (0.45 + 1.40 * i / (n - 1)), 4), float(resolve_floor(ref * (0.45 + 1.40 * i / (n - 1)), cfg)))
        for i in range(n)
    ]


def compact_atm_name(atm: dict) -> str:
    """合约名精简：从「50ETF沽12月2950」提取「12月2950沽」。

    原名的标的名与上方卡片重复、行权价(2.95)与合约名(2950)重复、到期日与月份重复，
    只保留月份 + 行权价 + 沽这几个增量信息。提取失败时回退原名。
    """
    import re

    name = atm.get("name", "")
    m = re.search(r"(\d{1,2}月)(\d+)$", name)
    return f"{m.group(1)}{m.group(2)}沽" if m else name


def floor_curve_sparkline(
    curve: list[tuple[float, float]], spot: float, true_ratio: float,
    symbol: str, compact: bool = False,
) -> str:
    """迷你仓位曲线（纯 SVG，不依赖 echarts/CDN）。

    横轴=标的价格，纵轴=仓位下限比例；按密集采样的函数真值画连续折线，
    如实反映连续函数方案（不再画伪阶梯）。
    当前价用红色虚线 + 圆点标注，圆点 y 用 advice 的真值 true_ratio，
    与文字标注及行情卡、方案对照表同源。
    """
    if not curve:
        return ""
    x_min, x_max = 0.0, max(p for p, _ in curve)
    y_max = max(r for _, r in curve) * 1.15 or 0.05

    W, H, L, R, T, B = 400, 132, 30, 10, 12, 22
    pw, ph = W - L - R, H - T - B

    def px(x: float) -> float:
        return L + (x - x_min) / (x_max - x_min) * pw

    def py(v: float) -> float:
        return T + ph - v / y_max * ph

    pts = " ".join(f"{px(p):.1f},{py(r):.1f}" for p, r in curve)
    parts = [
        f'<svg viewBox="0 0 {W} {H}" style="width:100%;height:auto;" '
        f'role="img" aria-label="{symbol} 仓位函数曲线">',
        f'<title>{symbol} · 仓位函数曲线</title>',
        f'<line x1="{L}" y1="{T+ph}" x2="{L+pw}" y2="{T+ph}" stroke="#c9c3b4"/>',
        f'<line x1="{L}" y1="{T}" x2="{L}" y2="{T+ph}" stroke="#c9c3b4"/>',
    ]
    for frac in (0.5, 1.0):
        val = y_max * frac
        y = py(val)
        parts.append(
            f'<line x1="{L}" y1="{y:.1f}" x2="{L+pw}" y2="{y:.1f}" '
            'stroke="#c9c3b4" stroke-dasharray="2 4" opacity=".5"/>'
        )
        if not compact:  # 五列窄卡下纵轴刻度缩后不可读，省略
            parts.append(
                f'<text x="{L-4}" y="{y+3:.1f}" text-anchor="end" font-size="14" '
                f'fill="#6b6659" font-family="Arial">{val:.0%}</text>'
            )
    parts.append(
        f'<polyline points="{pts}" fill="none" stroke="#b8272d" stroke-width="2"/>'
    )
    # 当前点位：y 用真值，落在曲线上
    cx = px(min(max(spot, x_min), x_max))
    cy = py(true_ratio)
    parts.append(
        f'<line x1="{cx:.1f}" y1="{T}" x2="{cx:.1f}" y2="{T+ph}" '
        'stroke="#b8272d" stroke-dasharray="4 3"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{6 if compact else 4.5}" fill="#b8272d" '
        'stroke="#fff" stroke-width="1.5"/>'
    )
    # 横轴标签：紧凑版只留两端且放大字号（缩后可读）
    ticks = ((0.0, "start"), (x_max, "end")) if compact else (
        (0.0, "start"), (x_max / 2, "middle"), (x_max, "end")
    )
    for x, anchor in ticks:
        parts.append(
            f'<text x="{px(x):.1f}" y="{T+ph+15}" text-anchor="{anchor}" '
            f'font-size="{14 if compact else 9}" '
            f'fill="#6b6659" font-family="Arial">{x:.2f}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def build_html() -> str:
    nav = build_nav("home")
    put = _load("report_data.json")
    # 稳健性结论按数据生成，避免调参后残留旧措辞
    ledger = _load("trial_ledger.json") if (BT / "trial_ledger.json").exists() else None
    wf = _load("walk_forward.json") if (BT / "walk_forward.json").exists() else None
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))

    advice_path = BT / "advice.json"
    advice = json.loads(advice_path.read_text(encoding="utf-8")) if advice_path.exists() else None

    symbols = list(put["symbols"])
    # 展示顺序统一按注册表（与总览页、拟合页同一真相源），只显示有回测数据的标的
    order = [s for s in _registry_symbols() if s in symbols]

    # ===== 回测证据（下移作为依据）=====
    put_perfs = {
        s: put["symbols"][s]["variants"][put["symbols"][s]["primary"]]["perf"] for s in order
    }
    best_sym = max(order, key=lambda s: absolute_score(put_perfs[s]))
    avg_ret = sum(p["total_return"] for p in put_perfs.values()) / len(order)
    avg_dd = sum(p["max_drawdown"] for p in put_perfs.values()) / len(order)

    # ===== 顶部三列：每标的行云 + 其自身决策指标 =====
    snap_date = advice["meta"]["snapshot_date"] if advice else ""
    snap_display = (f"{snap_date[:4]}-{snap_date[4:6]}-{snap_date[6:8]}"
                    if len(snap_date) == 8 else snap_date)
    # 回测权益基准区间：明确标注"权益来自固定回测"，避免误读为实时权益
    eq_window = (advice or {}).get("meta", {}).get("equity_window") or {}
    eq_start, eq_end = eq_window.get("start"), eq_window.get("end")
    eq_display = (f"回测权益基准 {eq_start} 至 {eq_end}（非实时）"
                  if eq_start and eq_end else "回测权益基准以 report_data 为准")

    # ===== 顶部三列：每标的行情 + 其自身决策指标 =====
    # ===== 下方三卡：方案区间明细（文字上移、区间表下移，保证对齐） =====
    decision_html = ""
    advice_html = ""
    if advice and advice.get("symbols"):
        decision_cells = []
        cards = []
        plan_rows = []
        for sym in order:
            a = advice["symbols"].get(sym)
            if not a:
                continue
            primary = a["primary"]
            fam = registry["symbols"][sym]["families"][0]
            variant = next(v for v in fam["variants"] if v["key"] == primary)
            curve = sample_floor_curve(variant)

            if a.get("status") != "ok":
                decision_cells.append(
                    f"<div class='dec-cell'><div class='dec-sym'>{sym}</div>"
                    f"<div class='dec-warn'>{a.get('status', '数据缺失')}</div></div>"
                )
                cards.append(
                    f"<div class='adv-card'><div class='adv-sym'>{sym}</div>"
                    f"<div class='adv-warn'>{a.get('status', '数据缺失')}</div></div>"
                )
                continue

            atm = a["atm"]
            chg = a.get("change_pct")
            chg_cls = "up" if (chg or 0) >= 0 else "down"
            chg_txt = f"{'+' if (chg or 0) >= 0 else ''}{chg:.2%}" if chg is not None else "—"

            # 顶部：该标的行情 + 其自身决策指标
            decision_cells.append(
                f"<div class='dec-cell'>"
                f"<div class='dec-head'>"
                f"<div class='dec-title'><span class='dec-sym'>{sym}</span>"
                f"<span class='dec-name'>{SYMBOL_NAMES.get(sym, '')}</span></div>"
                f"<div class='dec-quote'><span class='dec-spot'>{a['spot']:.3f}</span>"
                f"<span class='dec-chg {chg_cls}'>{chg_txt}</span></div>"
                f"</div>"
                f"<div class='dec-main'>"
                f"<div class='dec-count'><span>建议张数</span>"
                f"<b>{a['recommended_min_count']}</b><em>张</em></div>"
                f"<div class='dec-metrics'>"
                f"<div><span>仓位比例</span><b>{a['floor_ratio']:.0%}</b></div>"
                f"<div><span>综合评分</span><b>{absolute_score(put_perfs[sym]):.4f}</b></div>"
                f"</div></div></div>"
            )

            # 下方：五列紧凑卡——合约只保留增量信息（月份行权价沽 + 权利金现价）
            # 当前比例用 advice 的真值（与行情卡、方案对照表同源），
            # 不从展示档位查表——后者取上边界值，函数递减时会系统性偏低。
            cards.append(
                "<div class='adv-card'>"
                f"<div class='adv-sym'>{sym} <span>{a['primary_label'].split('（')[0]}</span></div>"
                f"<div class='adv-action'><b>{compact_atm_name(atm)}</b> · 现价 {atm['current_price']:.4f}</div>"
                f"<div class='adv-meta'>保证金/张 {a['collateral_per_contract']:,.0f}</div>"
                f"<div class='adv-thead'>仓位 {a['spot']:.3f} → <b>{a['floor_ratio']:.0%}</b></div>"
                f"{floor_curve_sparkline(curve, a['spot'], a['floor_ratio'], sym, compact=True)}"
                "</div>"
            )
            plan_rows.append(
                f"<tr><td><b>{sym}</b></td><td>{primary}</td>"
                f"<td>{variant['label']}</td>"
                f"<td class='num'>{a['floor_ratio']:.0%}</td>"
                f"<td class='num'>{a['recommended_min_count']}</td>"
                f"<td class='num'>{absolute_score(put_perfs[sym]):.4f}</td></tr>"
            )
        # 行情位：注册表里有回测方案、但公开源建议链尚未就绪的标的，排最后。
        # 不依赖 quote_only 标记——标的入网后标记会移除，此处按 advice 缺口自动判定，
        # 避免标的在"已入回测、未出建议"的窗口期凭空消失。
        advised = set(advice.get("symbols", {})) if advice else set()
        for sym in _registry_symbols():
            if sym in advised:  # 已有建议数据：上面已按正常卡片渲染
                continue
            q = _local_quote(sym)
            if not q:
                continue
            close, pct, qdate, qsource = q
            chg_cls = "up" if pct >= 0 else "down"
            chg_txt = f"{'+' if pct >= 0 else ''}{pct:.2f}%"
            decision_cells.append(
                "<div class='dec-cell'>"
                "<div class='dec-head'>"
                f"<div class='dec-title'><span class='dec-sym'>{sym}</span>"
                f"<span class='dec-name'>{SYMBOL_NAMES.get(sym, '')}</span></div>"
                f"<div class='dec-quote'><span class='dec-spot'>{close:.3f}</span>"
                f"<span class='dec-chg {chg_cls}'>{chg_txt}</span></div>"
                "</div>"
                "<div class='dec-main'>"
                "<div class='dec-count'><span>建议张数</span><b>—</b><em>待建议</em></div>"
                "<div class='dec-metrics'>"
                "<div><span>仓位比例</span><b>—</b></div>"
                "<div><span>综合评分</span><b>"
                + (
                    f"{absolute_score(put_perfs[sym]):.4f}"
                    if sym in put_perfs else "—"
                )
                + "</b></div>"
                "</div></div>"
                f"<div class='dec-warn'>行情来源：{qsource} {qdate}</div>"
                "</div>"
            )
        decision_html = (
            "<div class='decision-grid'>" + "".join(decision_cells) + "</div>"
        )
        advice_html = (
            "<div class='advice-head'><h2>标的方案 · 区间与合约明细</h2>"
            f"<span>行情基准 {snap_display} · {eq_display} · 按当前点位测算，非投资建议</span></div>"
            "<div class='advice-list'>" + "".join(cards) + "</div>"
            "<div class='plan-head'><h2>方案对照 · 区间与建议张数</h2></div>"
            "<table class='plan-table'><thead><tr><th>标的</th><th>推荐方案</th><th>方案说明</th>"
            "<th class='num'>当前比例</th><th class='num'>建议张数</th><th class='num'>综合评分</th>"
            "</tr></thead><tbody>" + "".join(plan_rows) + "</tbody></table>"
        )

    # ===== 稳健性结论（数据驱动）=====
    dsr_note = "各标的已做多重检验校正（DSR），结果见各报告页。"
    if ledger and ledger.get("symbols"):
        vals = {
            s: rec["dsr"]["dsr_empirical"]
            for s, rec in ledger["symbols"].items() if "dsr" in rec
        }
        if vals:
            n_sig = sum(1 for v in vals.values() if v > 0.95)
            n_none = sum(1 for v in vals.values() if v < 0.05)
            dsr_note = (
                f"{len(vals)} 标的已做多重检验校正（DSR）："
                f"{n_sig} 个显著、{n_none} 个不显著。"
            )
    wf_note = ""
    if wf and wf.get("symbols"):
        n_pos = sum(1 for r in wf["symbols"].values() if r.get("both_positive"))
        wf_note = f"分段检验：{n_pos}/{len(wf['symbols'])} 标的后段同为盈利，但参数由全样本调出、并非严格样本外。"

    # ===== 回测证据（原策略卡片与结论）=====
    put_rows = "".join(
        f"<tr><td>{s}</td>"
        f"<td class='num'>{_pct(put_perfs[s]['total_return'])}</td>"
        f"<td class='num'>{absolute_score(put_perfs[s]):.4f}</td></tr>"
        for s in order
    )
    sections = [
        {
            "no": "01", "name": "卖沽", "en": "Short Put · Cash-Secured",
            "desc": "现金担保卖出认沽，各标的分别函数化拟合、独立回测互证。平原检验过滤孤峰，按综合评分选定主方案。",
            "hero": f"{absolute_score(put_perfs[best_sym]):.4f}",
            "hero_label": f"最优综合评分 · {best_sym}",
            "sub": f"平均收益 {avg_ret:+.1%}",
            "href": "report_shortput.html", "cta": "查看完整回测",
            "table_head": "标的 / 收益 / 综合评分", "rows": put_rows,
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
h1 {{ font-family:Georgia,"Songti SC",serif; font-size:36px; line-height:1.2; margin:0 0 14px; font-weight:700; }}
.lede {{ font-size:18px; line-height:1.75; max-width:720px; color:#333; margin:0 0 40px; }}
.rule {{ height:2px; background:var(--ink); }}
.decision-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:12px; margin:6px 0 8px; }}
.dec-cell {{ padding:10px 14px 12px; min-width:0; }}
.dec-cell:not(:last-child) {{ border-right:1px solid var(--rule); }}
.dec-head {{ padding-bottom:10px; border-bottom:1px solid var(--rule); }}
.dec-title {{ display:flex; align-items:baseline; gap:8px; }}
.dec-sym {{ font-family:Arial,sans-serif; font-size:12px; font-weight:700; color:var(--ink); }}
.dec-name {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
.dec-quote {{ display:flex; align-items:baseline; gap:10px; margin-top:3px; }}
.dec-spot {{ font-size:24px; font-weight:700; font-variant-numeric:tabular-nums; line-height:1.1; }}
.dec-chg {{ font-family:Arial,sans-serif; font-size:12px; font-weight:700;
  font-variant-numeric:tabular-nums; }}
.dec-chg.up {{ color:var(--accent); }} .dec-chg.down {{ color:#16705a; }}
.dec-main {{ margin-top:10px; }}
.dec-count {{ display:flex; align-items:baseline; gap:5px; padding-bottom:8px;
  border-bottom:1px solid var(--rule); }}
.dec-count span, .dec-metrics span {{ font-family:Arial,sans-serif;
  font-size:9px; color:var(--muted); letter-spacing:.5px; }}
.dec-count b {{ font-size:26px; line-height:1; color:var(--accent); font-weight:700; }}
.dec-count em {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); font-style:normal; }}
.dec-metrics {{ display:grid; grid-template-columns:1fr 1fr; gap:8px 6px; margin-top:8px; }}
.dec-metrics b {{ display:block; font-size:13px; font-weight:700; margin-top:1px;
  font-variant-numeric:tabular-nums; }}
.dec-warn {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-top:12px; }}
.dec-cell .dec-warn {{ margin-top:8px; }}
@media (max-width:640px) {{ .decision-grid {{ grid-template-columns:1fr; }} }}
.asof {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); }}
.advice-head {{ display:flex; align-items:baseline; justify-content:space-between;
  margin:40px 0 14px; border-bottom:1px solid var(--ink); padding-bottom:10px; }}
.advice-head h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  text-transform:uppercase; margin:0; font-weight:700; }}
.advice-head span {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }}
.advice-list {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
  gap:10px; margin-bottom:8px; }}
.adv-card {{ min-width:0; padding-right:12px; border-right:1px solid var(--rule); }}
.adv-card:last-child {{ border-right:none; padding-right:0; }}
.adv-sym {{ font-family:Arial,sans-serif; font-size:14px; font-weight:700; color:var(--ink); }}
.adv-sym span {{ font-size:10px; font-weight:400; color:var(--muted); margin-left:5px; }}
.adv-action {{ font-family:Arial,sans-serif; font-size:11px; color:#444; margin-top:6px; line-height:1.5; }}
.adv-action b {{ color:var(--ink); }}
.adv-meta {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:4px; }}
.adv-warn {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-top:12px; }}
.adv-thead {{ font-family:Arial,sans-serif; font-size:10px; color:var(--muted);
  margin:10px 0 3px; }}
.adv-thead b {{ color:var(--accent); font-weight:700; }}
.plan-head {{ margin:34px 0 10px; border-bottom:1px solid var(--ink); padding-bottom:8px; }}
.plan-head h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  text-transform:uppercase; margin:0; font-weight:700; }}
.plan-table {{ font-family:Arial,sans-serif; font-size:12px; margin-bottom:8px; }}
.plan-table th {{ font-size:10px; }}
.plan-table td {{ padding:9px 4px; }}
@media (max-width:640px) {{ .adv-card {{ border-right:none; padding-right:0;
  border-bottom:1px solid var(--rule); padding-bottom:10px; }} }}
@media (max-width:900px) {{ .plan-table {{ font-size:11px; }} }}
.entries-head {{ display:flex; align-items:baseline; justify-content:space-between;
  margin:52px 0 0; border-bottom:1px solid var(--ink); padding-bottom:10px; }}
.entries-head h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px;
  text-transform:uppercase; margin:0; font-weight:700; }}
.verdict {{ margin-top:26px; padding:14px 18px; background:rgba(255,255,255,.4);
  border-left:3px solid var(--accent); }}
.verdict-kicker {{ font-family:Arial,sans-serif; font-size:10px; letter-spacing:2px;
  text-transform:uppercase; color:var(--accent); margin-bottom:8px; }}
.verdict p {{ font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif;
  font-size:12px; line-height:1.75; color:#444; margin:0; }}
.verdict strong {{ color:var(--ink); }}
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
@media (max-width:860px) {{ .entry-row {{ grid-template-columns:minmax(0,1fr) 120px; }}
  .entry-cta {{ grid-column:1 / -1; }} }}
@media (max-width:640px) {{ .entry-row {{ grid-template-columns:1fr; gap:12px; }}
  .entry-stat {{ text-align:left; }}
  .entries-head {{ display:block; }} .entries-head span {{ display:block; margin-top:6px; }}
  .verdict {{ padding:14px 14px; }} }}
@media (max-width:640px) {{ .mast,.wrap {{ padding-left:16px; padding-right:16px; }}
  .wrap {{ padding-top:32px; padding-bottom:48px; }}
  h1 {{ font-size:25px; line-height:1.35; letter-spacing:-.5px; word-break:break-all; }}
  .kicker {{ font-size:9px; letter-spacing:1px; line-height:1.6; overflow-wrap:anywhere; }}
  .lede {{ font-size:14px; line-height:1.7; margin-bottom:28px; }}
  .decision-grid {{ gap:0; }}
  .dec-cell {{ padding:12px 6px 14px; }}
  .dec-cell:not(:last-child) {{ border-right:none; border-bottom:1px solid var(--rule); }}
  .dec-head {{ gap:8px; }}
  .dec-spot {{ font-size:20px; }}
  .dec-count b {{ font-size:26px; }}
  .dec-metrics {{ gap:8px 6px; }}
  .dec-metrics b {{ font-size:13px; }}
  .advice-head {{ display:block; }}
  .advice-head span {{ display:block; margin-top:6px; line-height:1.5; }}
  .plan-table {{ font-size:10px; }}
  .plan-table th, .plan-table td {{ padding:7px 2px; }}
  .verdict {{ margin-top:28px; }} }}
"""



    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><link rel="icon" href="{FAVICON}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ETF Options Research · Short Put</title><style>{css}</style></head><body>
{nav}
<div class="wrap">
  <div class="kicker">ETF Options · Market-Driven Position Planning · {date.today().isoformat()}</div>
  <h1>ETF 期权卖沽：开仓方案与仓位测算</h1>
  <div class="lede">以最新行情为输入，给出各标的的推荐方案与建议张数。各标的采用回测定稿的主方案，按当前价格所处的仓位区间测算；策略依据与回测证据附后。<br><span class="asof">行情基准日 {snap_display} · 公开源快照</span></div>

  <div class="rule"></div>
{decision_html}

{advice_html}

  <div class="verdict">
    <div class="verdict-kicker">依据 · The Evidence</div>
    <p>以上建议来自各标的回测定稿的主方案：{len(order)} 标的平均收益 {_pct(avg_ret)}、平均最大回撤 {_pct(avg_dd)}，综合评分最高 {absolute_score(put_perfs[best_sym]):.4f}（{best_sym}）。<strong>各标的独立函数化拟合、参数不可跨标的套用——平原检验过滤孤峰后，按综合评分 g(r)×h(dd) 选定主方案。</strong>{"全部标的卡玛均低于 1（收益未覆盖历史最大回撤），仓位需保守。" if all(v['calmar_ratio'] < 1 for v in put_perfs.values()) else "部分标的卡玛达到或超过 1，仍需警惕尾部风险。"}</p>
  </div>

  <div class="entries-head"><h2>回测证据 · 卖沽研究入口</h2><span>点击卡片查看完整回测与参数扫描</span></div>
  <div class="entries">
{section_html}
  </div>

  <div class="note"><strong>方法边界</strong>：建议张数按当前点位对应的仓位区间与账户权益测算，是策略规定的新开仓参考，不是回测中的真实持仓——真实持仓是历史移仓累积的结果，张数可能更多。卖沽承担单边下行风险，最大回撤来自标的持续下跌。{dsr_note}{wf_note}本页仅作样本内探索，<b>不构成投资建议</b>。方法边界见各页末章。</div>
  <div class="src">行情来源：公开源日度快照（新浪 ETF 日 K + 期权链）· 方案来源：全样本回测定稿主方案 · 口径与更新机制见 docs/options/public_data_update.md · 生成于 {date.today().isoformat()}</div>
</div>
</body></html>
"""


def main() -> None:
    OUTPUT.write_text(build_html(), encoding="utf-8")
    print(f"首页已生成: {OUTPUT}")


if __name__ == "__main__":
    main()
