"""生成 HTML 格式的卖沽移仓回测报告。

从 outputs/backtest/report_data.json（schema: meta + symbols）读取数据，
按策略注册表分工渲染：
- 绩效对比：跨策略族（主方案 / 同策略族对照 / 基准）
- 参数对照：主方案所在族内的参数敏感性
章节按决策漏斗排列，移仓明细默认折叠。

浅底研报风，含绩效卡、ECharts 权益曲线、逐日移仓明细与中英双语术语。
生成后抽取内联 JS 供 node --check 语法校验。
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from nav import FAVICON, NAV_CSS  # noqa: E402  全站导航唯一真相源
from nav import build_nav as _build_nav  # noqa: E402

CATEGORY_CONFIG = PROJECT_ROOT / "config" / "shared" / "report_categories.yaml"
# 已做过函数化调参但无平原合格方案的标的：生成"无合格策略"说明页，不入注册表。
# 判定依据：function_tuning_{sym}.json 与 function_exploration_{sym}.json 全部 plateau=false。
NO_STRATEGY_SYMBOLS = ()  # 588000 已于 2026-11-30 找到陡峭S型平原解并入网，不再出说明页

def build_nav(active: str, symbols: list[str] | None = None) -> str:
    """包装 nav.build_nav，注入本模块配置路径（便于测试 monkeypatch）。"""
    return _build_nav(active, symbols, config_path=CATEGORY_CONFIG)
DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
LEDGER_PATH = PROJECT_ROOT / "outputs" / "backtest" / "trial_ledger.json"
WF_PATH = PROJECT_ROOT / "outputs" / "backtest" / "walk_forward.json"
OUTPUT_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report.html"

# 标签页图标：红底白字 OP（沿用历史品牌标记），内联 SVG 无需额外文件



def _fmt_pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def _fmt_money(value: float) -> str:
    sign = "+" if value > 0 else ""
    return f"{sign}¥{value:,.0f}"


def _legend_name(label: str) -> str:
    """图例短名：去括号内容、去尾部数字/箭头、去空格。

    例：'动态保证金率 20%→0%（衰减0.4）（主）' → '动态保证金率'
        '倒金字塔分档 50→0' → '倒金字塔分档'
        'ATM 移仓(无净贷记)' → 'ATM移仓'
    """
    name = re.sub(r"[（(][^）)]*[）)]", "", label)
    name = re.sub(r"[\d.%→\-\s]+$", "", name)
    return re.sub(r"\s+", "", name)


def _sign_class(value: float) -> str:
    """涨红跌绿（A 股习惯）。"""
    if value > 0:
        return "up"
    if value < 0:
        return "down"
    return ""


def _build_daily_events(trades: list[dict]) -> list[dict]:
    """把逐笔交易合并为按日期的事件流（首开 / 移仓 / 末端平仓）。"""
    events: dict[str, dict] = {}
    cumulative = 0.0
    cum_cash = 0.0
    for idx, t in enumerate(trades):
        entry, exit_ = t["entry_date"], t["exit_date"]
        pnl = float(t.get("pnl") or 0.0)
        # 真实现金流：与权益曲线同源
        #   开仓日 = 权利金 − 开仓手续费
        #   平仓/移仓日 = net_roll_cash_flow − 双边手续费
        # 恒等式：净资产 = 本金 + 累计现金流 + 持仓市值(负)
        entry_cf = float(t.get("entry_premium") or 0.0) - float(t.get("entry_fee") or 0.0)
        exit_cf = float(t.get("net_roll_cash_flow") or 0.0) - float(t.get("fee") or 0.0)
        target = str(t.get("roll_target", ""))
        is_final = target == "FINAL CLOSE"

        # 开仓事件：首笔，以及"离场后隔日重新入场"（趋势过滤等策略）。
        # 移仓时本笔 entry_date == 上笔 exit_date，已合并进平仓行，不重复建。
        if entry not in events:
            is_first = idx == 0
            events[entry] = {
                "date": entry,
                "action": "首次开仓 Initial Entry" if is_first else "重新开仓 Re-entry",
                "spot": float(t.get("spot_at_entry") or 0.0),
                "closed": "—",
                "closed_mat": "",
                "opened": str(t.get("closed_name") or t.get("closed_ts_code") or "—"),
                "opened_mat": str(t.get("closed_maturity") or ""),
                "close_cost": 0.0,
                "premium": float(t.get("entry_premium") or 0.0),
                "net_cf": entry_cf,
                "cum_cf": cum_cash,
                "count": int(t.get("contracts_count") or 0),
                "period_pnl": 0.0,
                "cum_pnl": cumulative,
            }
            cum_cash += entry_cf
            events[entry]["cum_cf"] = cum_cash

        cumulative += pnl
        cum_cash += exit_cf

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
            "net_cf": exit_cf,
            "cum_cf": cum_cash,
            "count": int(t.get("contracts_count") or 0) if is_roll else 0,
            "period_pnl": pnl,
            "cum_pnl": cumulative,
        }
    return sorted(events.values(), key=lambda e: e["date"])


def _short_option_name(name: str) -> str:
    """合约名缩写：'创业板ETF沽10月2300' → '10月2300沽'，节约表格宽度。"""
    import re

    m = re.search(r"(?:ETF)?(沽|购)(\d+月\d+)", name)
    if m:
        return f"{m.group(2)}{m.group(1)}"
    return name


def _build_trade_rows(trades: list[dict], variant: str) -> str:
    """按日期生成移仓明细行（每日期一行）。"""
    rows: list[str] = []
    for e in _build_daily_events(trades):
        net = float(e["net_cf"])
        period = float(e.get("period_pnl") or 0.0)
        cum = float(e["cum_pnl"])
        cum_cf = float(e.get("cum_cf") or 0.0)
        closed_cell = _short_option_name(e["closed"]) if e["closed"] != "—" else "—"
        opened_cell = _short_option_name(e["opened"]) if e["opened"] != "—" else "—"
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
            f"<td class='num {_sign_class(net)}'>{_fmt_money(net)}</td>"
            f"<td class='num {_sign_class(period)}'>{_fmt_money(period)}</td>"
            f"<td class='num {_sign_class(cum)}'>{_fmt_money(cum)}</td>"
            f"<td class='num {_sign_class(cum_cf)}'>{_fmt_money(cum_cf)}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def _fmt_ratio(value: float | None) -> str:
    """比率指标（Calmar），空值显示 —。"""
    return f"{value:.2f}" if value is not None else "—"


def _sign_class_ratio(value: float | None) -> str:
    if value is None:
        return ""
    return _sign_class(value)


def _num_td(value: str, cls: str = "") -> str:
    """数值单元格：统一带 num（右对齐），可叠加颜色类。"""
    classes = ("num " + cls).strip()
    return f"<td class='{classes}'>{value}</td>"


def _perf_cells(perf: dict) -> str:
    """绩效表的指标单元格（全部右对齐）。"""
    return (
        _num_td(_fmt_pct(perf["total_return"]), _sign_class(perf["total_return"]))
        + _num_td(_fmt_pct(perf["annualized_return"]))
        + _num_td(_fmt_pct(perf["max_drawdown"]), "down")
        + _num_td(_fmt_ratio(perf.get("calmar_ratio")), _sign_class_ratio(perf.get("calmar_ratio")))
        + _num_td(_fmt_pct(perf["win_rate"]))
        + _num_td(_fmt_money(perf["realized_pnl"]), _sign_class(perf["realized_pnl"]))
        + _num_td(_fmt_money(perf["net_roll_cash_flow"]), _sign_class(perf["net_roll_cash_flow"]))
    )


def build_floor_curve_section(variants: dict, symbol: str, spot: float | None = None, suffix: str = "") -> str:
    """生成「价格 → 仓位下限」独立小节（图 + 可点击图例）。

    - 所有方案都画曲线、都列图例；按拟合分降序，前 3 默认显示，其余默认隐藏但可点击
    - 图例在 SVG 下方独立 flex 条，不与曲线重叠
    - JS 事件委托绑定在 wrap 上，双区间用 suffix 隔离
    """
    from optionlab.backtest.config import DynamicFloorParams
    from optionlab.backtest.contracts import resolve_floor

    drawable = []
    for key, v in variants.items():
        p = v.get("params", {})
        ftype = p.get("strategy.dynamic_floor.formula_type")
        if not ftype or ftype == "reciprocal":
            continue
        kwargs = {
            "enabled": True, "mode": "formula", "formula_type": ftype,
            "formula_ref": p["strategy.dynamic_floor.formula_ref"],
        }
        for fk in ("c", "lambda", "alpha", "x0", "b"):
            k = f"strategy.dynamic_floor.formula_{fk}"
            if k in p:
                kwargs[f"formula_{fk}"] = p[k]
        drawable.append((key, v, DynamicFloorParams(**kwargs)))
    if not drawable:
        return ""

    # 按拟合分降序（主方案优先置顶），所有方案都保留
    def score(item):
        return item[1].get("fit", {}).get("score", 0) or 0
    drawable.sort(key=score, reverse=True)
    primary_key = next((k for k, v, _ in drawable if v.get("role") == "primary"), None)

    ref = drawable[0][2].formula_ref
    xs = [ref * (0.5 + i * 1.3 / 80) for i in range(81)]
    all_ratios = [resolve_floor(x, cfg) for _, _, cfg in drawable for x in xs]
    y_max = max([*all_ratios, 0.05]) * 1.15

    W, H, L, R, T, B = 680, 280, 52, 16, 34, 36
    pw, ph = W - L - R, H - T - B

    def px(x: float) -> float:
        return L + (x - ref * 0.5) / (ref * 1.3) * pw

    def py(v: float) -> float:
        return T + ph - v / y_max * ph

    palette = ["#7f8fa6", "#5a7d8c", "#9a7b6b", "#6b7f6b", "#8a6b8a", "#6b8a7f", "#a38b6b"]
    series_meta = []
    for i, (key, v, _cfg) in enumerate(drawable):
        is_primary = key == primary_key
        series_meta.append({
            "label": v["label"].split("（")[0][:14],
            "color": "#b8272d" if is_primary else palette[i % len(palette)],
            "dash": "" if is_primary else ' stroke-dasharray="5 3"',
            "primary": is_primary,
            "score": score((key, v, None)),
            "visible": i < 3,  # 默认前 3 显示
        })

    parts = [
        '<svg viewBox="0 0 680 280" style="width:100%;height:auto;" '
        f'role="img" aria-label="{symbol} 标的价格与仓位下限关系曲线">',
        f'<title>{symbol} · Price–Position Floor</title>',
        f'<line x1="{L}" y1="{T+ph}" x2="{L+pw}" y2="{T+ph}" stroke="#c9c3b4"/>',
        f'<line x1="{L}" y1="{T}" x2="{L}" y2="{T+ph}" stroke="#c9c3b4"/>',
    ]
    for frac in (0.0, 0.5, 1.0):
        val = y_max * frac
        y = py(val)
        parts.append(
            f'<line x1="{L}" y1="{y:.1f}" x2="{L+pw}" y2="{y:.1f}" '
            'stroke="#c9c3b4" stroke-dasharray="2 4" opacity="0.5"/>'
            f'<text x="{L-6}" y="{y+4:.1f}" text-anchor="end" font-size="10" '
            f'fill="#6b6659" font-family="Arial">{val:.0%}</text>'
        )
    for mult in (0.6, 0.8, 1.0, 1.2, 1.4, 1.6):
        x = px(ref * mult)
        parts.append(
            f'<text x="{x:.1f}" y="{T+ph+16}" text-anchor="middle" font-size="10" '
            f'fill="#6b6659" font-family="Arial">{ref*mult:.2f}</text>'
        )
    parts.append(
        f'<line x1="{px(ref):.1f}" y1="{T}" x2="{px(ref):.1f}" y2="{T+ph}" '
        'stroke="#9ca3af" stroke-dasharray="4 3"/>'
        f'<text x="{px(ref):.1f}" y="{T-8}" text-anchor="middle" font-size="10" '
        'fill="#6b6659" font-family="Arial">参考价</text>'
    )
    if spot and ref * 0.5 <= spot <= ref * 1.8:
        parts.append(
            f'<line x1="{px(spot):.1f}" y1="{T}" x2="{px(spot):.1f}" y2="{T+ph}" '
            'stroke="#b8272d" stroke-dasharray="5 3"/>'
        )
    # 曲线：默认隐藏的加 style="display:none"
    for i, ((_key, _v, cfg), meta) in enumerate(zip(drawable, series_meta, strict=False)):
        pts = " ".join(f"{px(x):.1f},{py(resolve_floor(x, cfg)):.1f}" for x in xs)
        hidden = '' if meta["visible"] else ' style="display:none"'
        parts.append(
            f'<g class="floor-series" data-series="{i}"{hidden}>'
            f'<polyline points="{pts}" fill="none" stroke="{meta["color"]}" '
            f'stroke-width="2.4"{meta["dash"]}/></g>'
        )
    if spot and ref * 0.5 <= spot <= ref * 1.8:
        primary_cfg = next((cfg for (k, _, cfg) in drawable if k == primary_key), drawable[0][2])
        cy = py(resolve_floor(spot, primary_cfg))
        parts.append(
            f'<circle cx="{px(spot):.1f}" cy="{cy:.1f}" r="5" fill="#b8272d" '
            'stroke="#fff" stroke-width="1.5"/>'
            f'<text x="{px(spot)+9:.1f}" y="{cy-8:.1f}" font-size="11" '
            f'fill="#b8272d" font-family="Arial">当前 {spot:.3f} → {resolve_floor(spot, primary_cfg):.0%}</text>'
        )
    parts.append("</svg>")

    # 图例条：前 3 高亮（on），其余默认淡显；点击切换
    legend = ['<div class="floor-legend">']
    for i, meta in enumerate(series_meta):
        tag = " · 主" if meta["primary"] else ""
        on = " on" if meta["visible"] else ""
        pressed = "true" if meta["visible"] else "false"
        legend.append(
            f'<button type="button" class="floor-leg{on}" data-target="{i}" '
            f'aria-pressed="{pressed}">'
            f'<span class="leg-line" style="border-color:{meta["color"]}'
            + (';border-top-style:dashed' if meta["dash"] else '')
            + f'"></span>{meta["label"]}{tag} <span class="leg-score">{meta["score"]:.3f}</span></button>'
        )
    legend.append("</div>")

    # JS：事件委托绑在 wrap 上；一个 handler 管所有按钮
    js = (
        '<script>'
        f'(function(){{var root=document.getElementById("floor-wrap-{suffix}");if(!root)return;'
        'root.addEventListener("click",function(e){'
        'var btn=e.target.closest(".floor-leg");if(!btn||!root.contains(btn))return;'
        'var i=btn.getAttribute("data-target");'
        'var gs=root.querySelectorAll(".floor-series");'
        'for(var j=0;j<gs.length;j++){if(gs[j].getAttribute("data-series")===i){'
        'var on=btn.classList.toggle("on");'
        'gs[j].style.display=on?"":"none";'
        'btn.setAttribute("aria-pressed",on?"true":"false");break;}}});}})();'
        '</script>'
    )
    note = (
        '<p class="hint">横轴为标的价格（元），纵轴为仓位下限比例（担保比例，非建议张数；'
        '实际张数还取决于账户权益与合约保证金）。红线实线为主方案，虚线为族内对照；'
        '虚竖线为函数参考价，红点为当前行情对应的仓位下限。'
        '默认显示拟合分最高的 3 个方案，点击图例可显示或隐藏任意曲线（数字为拟合分）。</p>'
    )
    return (
        f'<div class="floor-wrap" id="floor-wrap-{suffix}">'
        + "".join(parts) + "".join(legend) + note + js
        + '</div>'
    )

def load_categories() -> list[dict]:
    """加载三层 groups 配置（转发到 nav 模块，保持单一真相源）。"""
    from nav import load_categories as _load_categories
    return _load_categories()


def build_html(symbol: str, s_override: dict | None = None, suffix: str = "") -> str:
    """生成单个标的的完整 HTML。

    s_override/suffix 用于同一标的的双区间视图：510300 默认共同区间，
    全区间作为备选。suffix 隔离图表与按钮的 DOM id，避免两份视图串台。
    """
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if symbol not in data["symbols"]:
        raise ValueError(f"数据中无标的 {symbol}，可用: {list(data['symbols'])}")
    # 试验台账与 DSR（不存在时不展示，兼容旧数据）
    ledger = (
        json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        if LEDGER_PATH.exists() else {}
    )
    trial = ledger.get("symbols", {}).get(symbol, {})
    dsr_html = ""
    if trial:
        n = trial["trials"]["N_total"]
        sr = trial["returns"]["annualized_sharpe"]
        dsr = trial["dsr"]["dsr_empirical"]
        emax = trial["dsr"]["expected_max_sharpe_noise"]
        verdict = "不显著" if dsr < 0.05 else ("显著" if dsr > 0.95 else "边缘")
        dsr_html = (
            f"<li>多重检验校正（DSR）：本标的选主方案共试 <b>{n}</b> 次"
            f"（调参 {trial['trials']['tuning_grid_points']} 点 + 注册方案 {trial['trials']['registered_variants']} 个），"
            f"观测年化夏普 {sr:.2f}，N 次试验下噪声期望最大夏普 {emax:.2f}，"
            f"<b>DSR = {dsr:.4f}（{verdict}）</b>——扣除多重检验偏差后，"
            f"该夏普不足以认定为真实优势；结论仅作样本内探索，需样本外验证。</li>"
        )
    # 分段稳定性检验（非严格 OOS：参数来自全样本）
    wf_html = ""
    if WF_PATH.exists():
        wf = json.loads(WF_PATH.read_text(encoding="utf-8"))
        seg = wf.get("symbols", {}).get(symbol)
        if seg:
            a, b = seg["segments"]["first_half"], seg["segments"]["second_half"]
            wf_html = (
                f"<li>分段稳定性检验（{seg['split_date']} 切分，前后两段独立回测）："
                f"前段收益 {a['total_return']:+.1%} / 回撤 {a['max_drawdown']:.1%} / 卡玛 {a['calmar_ratio']:.2f}，"
                f"后段收益 {b['total_return']:+.1%} / 回撤 {b['max_drawdown']:.1%} / 卡玛 {b['calmar_ratio']:.2f}——"
                f"两段均盈利；全样本的深回撤主要来自前段。"
                "注意：参数由全样本调出，后段非真正样本外，此检验只能发现单段失效，不替代 WF。</li>"
            )
    s = s_override if s_override is not None else data["symbols"][symbol]
    nav_label = f"shortput_{symbol}"
    nav = build_nav(nav_label, list(data["symbols"]))
    variants = s["variants"]
    primary_key = s["primary"]
    primary = variants[primary_key]
    perf_main = primary["perf"]
    benchmarks = s["benchmarks"]
    equity = s["equity"]

    n_days = len(equity["dates"])
    first_day, last_day = equity["dates"][0], equity["dates"][-1]
    today = date.today().isoformat()

    # 风险收益表入选规则（2026-11-30 标准化）：
    #   注册表 report_variants 的全部函数方案（按 score 降序）+ 2 个基准。
    #   注册表是唯一真相源——新增/删除方案只改注册表，各标的表自动一致。
    #   旧的 calmar/return/族代表隐式挑选是离散时代多族并存的产物，已废弃。
    main_keys = sorted(
        variants,
        key=lambda k: variants[k].get("fit", {}).get("score", 0),
        reverse=True,
    )
    # 防御：若某变体无 score（如基准混入），按总收益兜底排序并保证主方案在内
    if primary_key not in main_keys:
        main_keys.insert(0, primary_key)

    # 曲线与明细放全部族内函数对照（与风险收益表同一批方案，规则统一）。
    # 离散时代"只放跨族对照"的限制已废弃——现在同族函数对照正是要展示的内容。
    peer_keys = [k for k in main_keys if k != primary_key]

    def perf_row(key: str, label: str, sub: str) -> str:
        v = variants[key]
        return (
            "<tr>"
            f"<td><strong>{label}</strong><br><span class='en'>{sub}</span></td>"
            + _perf_cells(v["perf"]) + "</tr>"
        )

    # 标签显示角色与拟合分：按当前视图区间的绩效重算 g(r)×h(dd)，
    # 与首页/总览口径一致，切换区间时随之变化。
    # fit.score 是全样本调参证据（固定），只在「拟合说明」节使用，不在此显示。
    from select_primary import absolute_score

    def reason(key: str) -> str:
        v = variants[key]
        role = "主方案" if key == primary_key else "族内对照"
        tag = f"{role} · 拟合分 {absolute_score(v['perf']):.4f}"
        if v.get("fit", {}).get("plateau") is False:
            tag += " · 孤峰保留"
        return tag

    perf_rows: list[str] = []
    for key in main_keys:
        v = variants[key]
        perf_rows.append(perf_row(key, v["label"], reason(key)))

    for bkey in ("atm_roll", "buy_hold"):
        b = benchmarks[bkey]
        # ATM 移仓有完整逐笔记录，用统一渲染；买入持有无逐笔交易，后三列留空
        cells = (
            _perf_cells(b["perf"])
            if bkey == "atm_roll"
            else (
                _num_td(_fmt_pct(b["perf"]["total_return"]), _sign_class(b["perf"]["total_return"]))
                + _num_td(_fmt_pct(b["perf"]["annualized_return"]))
                + _num_td(_fmt_pct(b["perf"]["max_drawdown"]), "down")
                + _num_td(_fmt_ratio(b["perf"].get("calmar_ratio")), _sign_class_ratio(b["perf"].get("calmar_ratio")))
                + _num_td("—")
                + _num_td(_fmt_money(b["perf"]["realized_pnl"]), _sign_class(b["perf"]["realized_pnl"]))
                + _num_td("—")
            )
        )
        perf_rows.append(
            "<tr>"
            f"<td><strong>{b['label']}</strong><br><span class='en'>基准 Benchmark</span></td>"
            + cells + "</tr>"
        )
    perf_table = "\n".join(perf_rows)

    # 函数对照表（2026-11-30 全面函数化后唯一分支）：
    # 行=函数方案，列=函数类型/公式/参数/角色。原离散档位区间矩阵已删除。
    FUNCTION_FORMS = {
        "constant": "c", "reciprocal": "K/x", "rational": "c/(1+λx)",
        "exponential": "c·exp(−λx)", "power": "c/(1+x)^α",
        "logistic": "c/(1+exp(λ(x−x₀)))",
        "gompertz": "c·exp(−b·exp(λ(x−x₀)))",
        "probit": "c·(1−Φ(λ(x−x₀)))",
    }
    sens_rows = []
    for key, v in variants.items():
        p = v.get("params", {})
        ftype = p.get("strategy.dynamic_floor.formula_type", "—")
        pars = ", ".join(
            f"{k.replace('formula_', '')}={val}"
            for k, val in p.items()
            if k.startswith("formula_") and k != "formula_ref_source"
        )
        marker = " ★" if key == primary_key else ""
        role = "主方案" if key == primary_key else "族内对照"
        sens_rows.append(
            "<tr>"
            f"<td><strong>{v['label']}{marker}</strong></td>"
            f"<td class='code'>{ftype}</td>"
            f"<td class='code'>{FUNCTION_FORMS.get(ftype, '—')}</td>"
            f"<td>{pars}</td><td>{role}</td></tr>"
        )
    sens_table = "\n".join(sens_rows)
    sens_header = "<th>函数类型</th><th>公式</th><th>参数</th><th>角色</th>"
    sens_hint = (
        "族内对照为不同连续函数形态，自变量 x = 现价 / 全样本中位数。"
        "★ 为主方案。函数定义与选择理由见「拟合」页。"
    )

    # 拟合说明：回答"为什么选这个函数"——从全族调参摘要中找出
    # ① 被平原检验淘汰的高分函数 ② 回撤约束下无可行解的函数。
    fit_summary = data["symbols"][symbol].get("fit_summary", {})
    primary_kind = primary.get("params", {}).get("strategy.dynamic_floor.formula_type")
    primary_fit = fit_summary.get(primary_kind, {})
    feasible = {k: v for k, v in fit_summary.items() if v["feasible"] and k != primary_kind}
    higher_spikes = sorted(
        (k for k, v in feasible.items()
         if v["score"] > primary_fit.get("score", 0) and v["plateau"] is False),
        key=lambda k: fit_summary[k]["score"], reverse=True,
    )
    no_solution = [k for k, v in fit_summary.items() if not v["feasible"]]

    fit_note_parts = [
        f"本标的以 <b>{primary_kind}</b> 函数为拟合结果："
        f"自变量 x = 现价 / 全样本中位数（参考价 {primary.get('params', {}).get('strategy.dynamic_floor.formula_ref', '—')}），"
        f"全样本调参拟合分 <b>{primary_fit.get('score', 0):.4f}</b>，"
        f"邻域 CV {primary_fit.get('neighbor_cv', 0):.3f}（平原检验通过）。"
    ]
    if higher_spikes:
        detail = "、".join(
            f"{k} {fit_summary[k]['score']:.4f}（CV {fit_summary[k]['neighbor_cv']:.3f}）"
            for k in higher_spikes
        )
        fit_note_parts.append(
            f"<b>为何不是更高分的函数</b>：{detail} 虽分数更高，"
            "但邻域不稳定被判为孤峰，按平原法淘汰。"
        )
    if no_solution:
        fit_note_parts.append(
            f"<b>无可行解的函数</b>：{'、'.join(no_solution)} —— "
            "在回撤 ≤ −50% 约束下找不到合格参数，非调参不足。"
        )
    fit_note = (
        "<div class='panel' style='margin-top:14px;'>"
        "<p class='hint' style='margin:0;'>"
        + " ".join(fit_note_parts)
        + "</p></div>"
    )

    # 权益曲线：主方案 / 跨策略对照 / 基准
    curve_specs = [
        (_legend_name(primary["label"]), "primary", "#c0392b", 2),
    ]
    peer_colors = ["#16855a", "#b8860b", "#8e44ad", "#d35400", "#2c7fb8", "#7f8c8d"]
    for idx, key in enumerate(peer_keys):
        curve_specs.append((
            _legend_name(variants[key]["label"]),
            key, peer_colors[idx % len(peer_colors)], 1.5,
        ))
    curve_specs.append((_legend_name(benchmarks["atm_roll"]["label"]), "atm", "#2980b9", 1.5))
    curve_specs.append((_legend_name(benchmarks["buy_hold"]["label"]), "bh", "#999", 1.5))

    legend = [spec[0] for spec in curve_specs]
    series_js: list[str] = []
    for name, key, color, width in curve_specs:
        if key == "primary":
            values = equity["curves"][primary_key]
        elif key == "atm":
            values = benchmarks["atm_roll"]["values"]
        elif key == "bh":
            values = benchmarks["buy_hold"]["values"]
        else:
            values = equity["curves"][key]
        series_js.append(
            f"{{ name: {json.dumps(name, ensure_ascii=False)}, type: 'line', "
            f"data: {json.dumps(values)}, showSymbol: false, "
            f"lineStyle: {{ width: {width} }}, itemStyle: {{ color: '{color}' }} }}"
        )
    series_js_text = ", ".join(series_js)

    # 明细表：主方案 + 族内函数对照 + ATM 基准
    # 2026-11-30 标准化：不再加入离散时期实验（已移除）
    short_names = {
        "primary": f"主方案 · {primary['label']}",
        "atm": "基准 · ATM 移仓",
    }
    detail_specs = [("primary", short_names["primary"], primary["trades"])]
    for key in peer_keys:
        detail_specs.append((key, variants[key]["label"], variants[key]["trades"]))
    # 基准放最后
    detail_specs.append(("atm", short_names["atm"], benchmarks["atm_roll"]["trades"]))
    detail_rows = "\n".join(
        _build_trade_rows(trades, variant=key) for key, _, trades in detail_specs
    )
    detail_buttons = "\n".join(
        f"<button class='btn {'active' if i == 0 else ''}' data-variant='{key}'>"
        f"<span class='dot'></span>{label}</button>"
        for i, (key, label, _) in enumerate(detail_specs)
    )

    net_positive = sum(
        1 for t in primary["trades"] if float(t.get("net_roll_cash_flow") or 0) > 0
    )
    bh_perf = benchmarks["buy_hold"]["perf"]
    dd_ratio = abs(perf_main["max_drawdown"] / bh_perf["max_drawdown"])
    ret_ratio = perf_main["total_return"] / bh_perf["total_return"]
    # 回撤对比统一用比值表述（比例），不用"1/2"这类分数，避免"仅"字的主观判断
    dd_sentence = (
        f"本方案最大回撤约为其 <strong>{dd_ratio:.2f} 倍</strong>"
        f"（{_fmt_pct(perf_main['max_drawdown'])} vs {_fmt_pct(bh_perf['max_drawdown'])}）"
    )
    # 主方案在报告参数组内的排名描述（避免跨标的硬编码"次高/全场最高"）
    reported = [v["perf"] for v in variants.values()]
    ret_rank = 1 + sum(1 for p in reported if p["total_return"] > perf_main["total_return"])
    calmar_rank = 1 + sum(1 for p in reported if (p.get("calmar_ratio") or 0) > (perf_main.get("calmar_ratio") or 0))
    ret_note = "（最高）" if ret_rank == 1 else "（次高）" if ret_rank == 2 else f"（第{ret_rank}高）"
    calmar_note = "（全场最高）" if calmar_rank == 1 else f"（排名第{calmar_rank}）"
    max_count = max(int(t.get("contracts_count") or 0) for t in primary["trades"])
    min_count = min(int(t.get("contracts_count") or 0) for t in primary["trades"])

    # 仓位函数曲线图：读当前行情价（advice.json）标注当前点位；缺失则不标，不编造
    advice_path = DATA_PATH.parent / "advice.json"
    spot_now = None
    if advice_path.exists():
        _advice = json.loads(advice_path.read_text(encoding="utf-8"))
        spot_now = _advice.get("symbols", {}).get(symbol, {}).get("spot")
    floor_body = build_floor_curve_section(variants, symbol, spot_now, suffix=suffix)
    floor_section = (
        '<h2 class="mobile-hide">仓位函数<span class="en">Position Floor · Price → Ratio</span></h2>'
        '<div class="panel mobile-hide">'
        + floor_body
        + '</div>'
    ) if floor_body else ""

    page_title = f'<span class="num">{symbol}</span> ETF 卖沽移仓回测报告'
    idea_text = (
        "本报告回测现金担保卖出看跌期权并滚动移仓——卖出平值沽收取权利金，"
        "临近到期买回旧仓、卖出下月新仓，循环赚取时间价值。"
    )
    # 主方案的机制描述按族动态生成——不可假设所有标的都是"动态保证金率"
    _family = primary["family"]
    _pparams = primary.get("params", {})
    if _pparams.get("strategy.dynamic_floor.mode") == "formula":
        mechanism = (
            f"以 {_pparams.get('strategy.dynamic_floor.formula_type', '连续函数')} "
            "函数按标的价格连续设定担保比例，价格越高仓位越轻"
        )
    elif _family == "dynamic_floor":
        mechanism = "按标的价格分档设定担保比例，价格越低仓位越重（越跌越加）"
    elif _family == "count_by_price":
        mechanism = "按标的价格分档设定保底张数，价格越低张数越多（越跌越加）"
    else:
        mechanism = "固定担保比例，不随标的价格变化"
    risk_text = (
        "尾部敞口高于张数封顶方案" if _family == "dynamic_floor"
        else "尾部敞口由张数档位直接控制"
    )
    optimal_text = (
        f"主方案「{primary['label']}」{mechanism}。经平原检验与函数优先原则选定，累计收益 "
        f"<strong>{_fmt_pct(perf_main['total_return'])}</strong>{ret_note}、"
        f"最大回撤 {_fmt_pct(perf_main['max_drawdown'])}、卡玛比率 "
        f"<strong>{_fmt_ratio(perf_main.get('calmar_ratio'))}</strong>{calmar_note}。"
    )
    script = f"""
function showVariant(v) {{
  document.querySelectorAll('#detailBtns{suffix} .btn').forEach(function (b) {{
    b.classList.toggle('active', b.getAttribute('data-variant') === v);
  }});
  document.querySelectorAll('#detailBtns{suffix} + .table-wrap .detail-row').forEach(function (row) {{
    row.style.display = row.getAttribute('data-variant') === v ? '' : 'none';
  }});
}}
document.querySelectorAll('#detailBtns{suffix} .btn').forEach(function (btn) {{
  btn.addEventListener('click', function () {{ showVariant(btn.getAttribute('data-variant')); }});
}});
showVariant('primary');

try {{
  if (typeof echarts === 'undefined') {{ throw new Error('ECharts 未加载'); }}
  const chart = echarts.init(document.getElementById('equityChart{suffix}'));
  window.__chart{'Full' if suffix else 'Common'} = chart;
  chart.setOption({{
    tooltip: {{ trigger: 'axis' }},
    legend: {{ data: {json.dumps(legend, ensure_ascii=False)}, top: 0,
      type: 'scroll', itemWidth: 14, itemHeight: 8,
      textStyle: {{ fontSize: window.innerWidth < 640 ? 9 : 12 }},
      pageTextStyle: {{ fontSize: 9 }} }},
    grid: {{ left: 60, right: 20, top: 40, bottom: 40 }},
    xAxis: {{ type: 'category', data: {json.dumps(equity["dates"])} }},
    yAxis: {{ type: 'value', scale: true }},
    series: [{series_js_text}]
  }});
  window.addEventListener('resize', function () {{ chart.resize(); }});
}} catch (e) {{
  document.getElementById('equityChart{suffix}').innerHTML =
    '<div style="padding:40px;text-align:center;color:#9ca3af;font-size:13px;">图表加载失败（需联网加载 ECharts）：' + e.message + '</div>';
}}
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><link rel="icon" href="{FAVICON}">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{symbol} · Short Put Backtest</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; padding:0; font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif;
  background:var(--paper); color:var(--ink); }}
{NAV_CSS}
.container {{ max-width:1180px; margin:0 auto; padding:40px 32px 64px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px;
  color:var(--accent); text-transform:uppercase; margin-bottom:12px; }}
h1 {{ font-family:Georgia,"Songti SC","Times New Roman",serif;
  font-size:36px; line-height:1.2; font-weight:700; margin:0 0 10px; }}
/* 标题里的标的数字用无衬线，与正文/表格数字统一 */
h1 .num {{ font-family:Arial,sans-serif; }}
h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px; text-transform:uppercase;
  font-weight:600; margin:34px 0 12px; padding-bottom:8px; border-bottom:1px solid var(--ink); }}
h2 .en {{ font-size:11px; font-weight:400; color:var(--muted); margin-left:8px; letter-spacing:.5px; }}
.subtitle {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:28px; }}
.tldr {{ border-left:3px solid var(--accent); padding:4px 0 4px 18px; margin-bottom:28px; }}
.tldr p {{ margin:8px 0; font-size:14px; line-height:1.85; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:0;
  border-top:2px solid var(--ink); border-bottom:1px solid var(--rule); margin-bottom:28px; }}
.card {{ padding:16px 16px 18px 0; border-right:1px solid var(--rule); }}
.card:last-child {{ border-right:none; }}
.card:not(:first-child) {{ padding-left:16px; }}
.card {{ text-align:center; }}
.card .label {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:8px; }}
.card .value {{ font-size:26px; font-weight:700; line-height:1.1; }}
.card .value.up {{ color:var(--accent); }}
.card .value.down {{ color:#16705a; }}
.panel {{ margin-bottom:24px; }}
.hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:10px 0 0; line-height:1.7; }}
.risk {{ border-left:3px solid var(--accent); background:rgba(184,39,45,.04);
  padding:10px 14px; font-family:Arial,sans-serif; font-size:12px; line-height:1.7; margin-top:12px; }}
#equityChart{suffix} {{ width:100%; height:380px; }}
table {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12.5px; }}
th {{ padding:9px 8px; text-align:left; font-weight:600; border-bottom:1px solid var(--ink); white-space:nowrap; box-sizing:border-box; }}
th.num {{ text-align:right; }}
td {{ padding:8px; border-bottom:1px solid var(--rule); white-space:nowrap; box-sizing:border-box; }}
tr:hover td {{ background:rgba(184,39,45,.03); }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.daily th {{ vertical-align:bottom; }}
.daily td {{ vertical-align:middle; }}
.daily .code {{ white-space:nowrap; line-height:1.35; font-size:11px; }}
.up {{ color:var(--accent); }} .down,.neg {{ color:#16705a; }} .pos {{ color:var(--accent); }}
.tag {{ font-size:11px; color:var(--muted); }}
.code {{ font-family:ui-monospace,Menlo,Consolas,monospace; font-size:11px; }}
.sub {{ color:var(--muted); font-size:10px; }}
.table-wrap {{ overflow-x:auto; border-top:1px solid var(--rule); }}
.btn-group {{ display:inline-flex; flex-wrap:wrap; gap:4px; margin-bottom:14px; }}
.btn {{ display:inline-flex; align-items:center; gap:6px; padding:7px 14px; font-family:Arial,sans-serif;
  font-size:12px; font-weight:600; border:1px solid var(--rule); border-radius:2px;
  background:transparent; color:var(--muted); cursor:pointer; }}
.btn:hover {{ border-color:var(--ink); color:var(--ink); }}
.btn.active {{ background:var(--accent); color:#fff; border-color:var(--accent); }}
.btn .dot {{ width:7px; height:7px; border-radius:50%; background:var(--rule); }}
.btn.active .dot {{ background:#fff; }}
details > summary {{ cursor:pointer; font-family:Arial,sans-serif; font-size:13px;
  font-weight:600; letter-spacing:1px; padding:10px 0; border-bottom:1px solid var(--rule); }}
.note {{ font-family:Arial,sans-serif; font-size:13px; color:#444; line-height:1.85; }}
.note li {{ margin-bottom:6px; }}
.footer {{ margin-top:36px; padding-top:16px; border-top:1px solid var(--rule);
  font-family:Arial,sans-serif; font-size:10px; color:var(--muted); text-align:center; font-style:italic; }}
/* 平板：导航横向滚动，正文略收紧 */
@media (max-width:900px) {{
  h1 {{ font-size:28px; }}
  .container {{ padding:28px 20px; }}
}}
/* 手机：只保留核心内容，宽表与次要章节隐藏 */
@media (max-width:640px) {{
  body {{ font-size:14px; }}
  .container {{ padding:22px 16px 40px; }}
  h1 {{ font-size:24px; line-height:1.3; overflow-wrap:break-word; }}
  h2 {{ font-size:12px; margin:24px 0 10px; }}
  .subtitle {{ font-size:10px; line-height:1.6; overflow-wrap:anywhere; }}
  .tldr p {{ font-size:13px; overflow-wrap:anywhere; }}
  .note, .hint {{ overflow-wrap:anywhere; }}
  .cards {{ grid-template-columns:repeat(2,1fr); }}
  .card {{ padding:12px 10px 14px 0; }}
  .card:not(:first-child) {{ padding-left:10px; }}
  .card .value {{ font-size:21px; }}
  #equityChart {{ height:280px; }}
  .table-wrap {{ overflow-x:auto; }}
  .mobile-hide {{ display:none !important; }}
  .note {{ font-size:12px; }}
.floor-legend {{ display:flex; flex-wrap:wrap; gap:6px; margin:12px 0 6px;
  padding-top:10px; border-top:1px solid var(--rule); }}
.floor-leg {{ display:inline-flex; align-items:center; gap:7px; padding:5px 10px;
  font-family:Arial,sans-serif; font-size:11px; line-height:1;
  background:transparent; border:1px solid var(--rule); border-radius:14px;
  cursor:pointer; transition:background .15s,border-color .15s,color .15s; }}
.floor-leg:hover {{ border-color:var(--ink); }}
.floor-leg.on {{ background:#f5f0e6; border-color:var(--ink); color:var(--ink); font-weight:700; }}
.floor-leg:not(.on) {{ color:var(--muted); opacity:.6; }}
.leg-line {{ display:inline-block; width:16px; border-top:2px solid; }}
.leg-score {{ font-family:Arial,sans-serif; font-size:9px; }}
.floor-wrap .hint {{ font-size:11px; line-height:1.6; }}
}}
</style>
</head>
<body>
{nav}
<div class="container">
<div class="kicker">Short Put Rolling Backtest · Symbol Report</div>
<h1>{page_title}</h1>
<div class="subtitle">初始资金 ¥1,000,000 · {first_day} ~ {last_day}（{n_days} 个交易日）· 生成于 {today}</div>

<h2>回测结论<span class="en">Backtest Conclusion</span></h2>
<div class="tldr">
<p><strong>整体思路</strong>：{idea_text}</p>
<p>{optimal_text}</p>
<p>ETF 买入持有收益 {_fmt_pct(bh_perf['total_return'])}、最大回撤 {_fmt_pct(bh_perf['max_drawdown'])}；{dd_sentence}，收益约为其 {ret_ratio:.1f} 倍。</p>
<p><strong>净贷记</strong>滚仓 {net_positive}/{len(primary['trades'])} 笔为正现金流，但现金流不等于利润——旧仓亏损在买回时已实现。</p>
<p><strong>风险</strong>：低价档可能开 {min_count}~{max_count} 张，{risk_text}。</p>
</div>

<div class="cards">
<div class="card"><div class="label">累计收益 Total Return</div><div class="value {_sign_class(perf_main['total_return'])}">{_fmt_pct(perf_main['total_return'])}</div></div>
<div class="card"><div class="label">年化收益 Annualized</div><div class="value {_sign_class(perf_main['annualized_return'])}">{_fmt_pct(perf_main['annualized_return'])}</div></div>
<div class="card"><div class="label">最大回撤 Max Drawdown</div><div class="value down">{_fmt_pct(perf_main['max_drawdown'])}</div></div>
<div class="card"><div class="label">卡玛比率 Calmar Ratio</div><div class="value {_sign_class_ratio(perf_main.get('calmar_ratio'))}">{_fmt_ratio(perf_main.get('calmar_ratio'))}</div></div>
</div>

<h2>风险收益<span class="en">Risk–Return Profile · 跨策略族</span></h2>
<div class="panel">
<div class="table-wrap">
<table class="compare">
<tr><th>策略 Strategy</th><th class="num">累计收益<br><span class="en">Total Return</span></th><th class="num">年化收益<br><span class="en">Annualized</span></th><th class="num">最大回撤<br><span class="en">Max Drawdown</span></th><th class="num">卡玛比率<br><span class="en">Calmar Ratio</span></th><th class="num">胜率<br><span class="en">Win Rate</span></th><th class="num">已实现损益<br><span class="en">Realized P&amp;L</span></th><th class="num">滚仓净现金流<br><span class="en">Net Roll CF</span></th></tr>
{perf_table}
</table>
</div>
<p class="hint">卡玛比率 = 年化收益 ÷ |最大回撤|（简化口径，Rf=0）；大于 1 表示一年收益可填平历史最大回撤。此表回答"做哪种策略"，下表回答"用什么函数"。买入持有为一次性投资，无逐笔交易与滚仓，故胜率/滚仓现金流不适用（—）；其已实现损益按期末市值相对初始资金计算。</p>
<div class="risk">⚠ 风险提示：主方案在低价档可能开出 {min_count}~{max_count} 张，{risk_text}。</div>
</div>

{floor_section}
<h2 class="mobile-hide">函数对照<span class="en">Function Comparison · 族内方案</span></h2>
<div class="panel mobile-hide">
<div class="table-wrap">
<table class="compare">
<tr><th>方案 Variant</th>{sens_header}</tr>
{sens_table}
</table>
</div>
<p class="hint">{sens_hint}</p>
{fit_note}
</div>

<h2>权益曲线<span class="en">Equity Curve</span></h2>
<div class="panel"><div id="equityChart{suffix}"></div>
<p class="hint">净资产 = 本金 + 累计现金流 + 持仓市值（卖方为负，按当日结算价重估）。首月仅扣手续费，起点约等于初始资金；持仓期间随结算价波动，真实反映浮盈浮亏。</p></div>

<h2 class="mobile-hide">策略规则<span class="en">Strategy Rules</span></h2>
<div class="panel mobile-hide">
<ul class="note">
<li>开仓 Entry：严格平值 ATM（|K−S| 最小，等距取虚值 OTM）</li>
<li>担保 Collateral：券商上浮 20% 的交易所保证金；张数下限按比例/价格查表，80% 保证金为硬顶</li>
<li>移仓 Roll Out：到期前 5 个交易日；目标月下月，标准合约优先</li>
<li>分红 Dividend：持仓期不因分红移仓</li>
<li>止损 Stop loss：无（纯日历 Pure calendar）</li>
<li>成本 Cost：¥2/张/边，滑点 0（结算价成交假设）</li>
</ul>
</div>

<details class="mobile-hide">
<summary>逐日移仓明细 Daily Roll Events（点击展开）</summary>
<div class="btn-group" id="detailBtns{suffix}">{detail_buttons}</div>
<div class="table-wrap">
<table class="daily">
<colgroup>
<col style="width:88px"><col style="width:130px"><col style="width:72px">
<col style="width:92px"><col style="width:92px"><col style="width:52px">
<col style="width:88px"><col style="width:88px"><col style="width:88px">
<col style="width:88px"><col style="width:92px"><col style="width:100px">
</colgroup>
<thead><tr>
<th>日期<br><span class="en">Date</span></th>
<th>动作<br><span class="en">Action</span></th>
<th class="num">ETF 价格<br><span class="en">Spot</span></th>
<th>平仓<br><span class="en">Closed</span></th>
<th>开仓<br><span class="en">Opened</span></th>
<th class="num">张数<br><span class="en">Contracts</span></th>
<th class="num">开仓权利金<br><span class="en">Premium</span></th>
<th class="num">平仓成本<br><span class="en">Close Cost</span></th>
<th class="num">净现金流<br><span class="en">Net CF</span></th>
<th class="num">当期损益<br><span class="en">Period P&amp;L</span></th>
<th class="num">累计损益<br><span class="en">Cumulative P&amp;L</span></th>
<th class="num">累计现金流<br><span class="en">Cumulative CF</span></th>
</tr></thead>
<tbody>{detail_rows}</tbody>
</table>
<p class="hint">对账口径：净资产 = 本金 + 累计现金流 + 持仓市值（卖方为负，按当日结算价重估）。上方权益曲线即用此口径，持仓期间随结算价波动；累计损益为已落袋的会计损益，与累计现金流的时点归属不同。</p>
</div>
</details>

<h2 class="mobile-hide">方法边界<span class="en">Limitations</span></h2>
<div class="panel mobile-hide">
<ul class="note">
<li>首日（{first_day}）按严格平值开仓；末日（{last_day}）强制平仓（非策略移仓）。</li>
<li>成交价用结算价代理，无盘口买卖价；滑点设为 0，需按券商实际费率调整。</li>
<li>权益曲线为市值口径：持仓市值按当日结算价重估（卖方为负），逐日反映浮盈浮亏。</li>
{dsr_html}
{wf_html}
<li>原始数据不入库，复现需本地行情文件；方案与参数见策略方案登记。</li>
</ul>
</div>

<div class="footer">术语对照见术语表 · 数据基础：各标的期权日行情与合约数据 · 方案来自策略登记</div>
</div>
<script>
{script}
</script>
</body>
</html>
"""


def build_no_strategy_html(symbol: str) -> str:
    """为"调参过但无平原合格方案"的标的生成说明页（不硬凑策略）。

    内容来自三轮调参证据：默认网格 / 扩大网格 / 放宽回撤+特殊评分，逐族展示分数/CV/最差邻居，
    明确给出"无满足平原检验要求的策略"结论与原因。
    """
    def load(fn: str) -> dict | None:
        path = DATA_PATH.parent / fn
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    tuning = load(f"function_tuning_{symbol}.json")
    explore = load(f"function_exploration_{symbol}.json")
    annual = load(f"function_exploration_{symbol}_annual.json")
    if not tuning and not explore:
        return ""

    # 数据范围（从本地 ETF 日线读，不编造）
    etf_path = PROJECT_ROOT / "data" / symbol / "etf_daily.csv"
    data_start = data_end = "—"
    if etf_path.exists():
        import pandas as pd
        col = pd.read_csv(etf_path, usecols=["date"])["date"]
        data_start, data_end = str(col.min()), str(col.max())

    def evidence_table(d: dict | None, label: str) -> str:
        if not d:
            return ""
        rows = []
        for kind, v in d.get("results", {}).items():
            if not v.get("feasible"):
                rows.append(
                    f"<tr><td>{kind}</td><td colspan='6' class='muted'>无可行解（回撤约束下）</td></tr>"
                )
                continue
            perf = v.get("perf") or {}
            cv = v.get("neighbor_cv")
            worst = v.get("neighbor_worst_score")
            cv_cell = f"{cv:.3f} <span class='fail'>✗</span>" if cv is not None else "—"
            worst_cell = f"{worst:.3f}" if worst is not None else "—"
            rows.append(
                f"<tr><td>{kind}</td>"
                f"<td class='num'>{v.get('score', 0):.4f}</td>"
                f"<td class='num'>{perf.get('annualized_return', 0):+.2%}</td>"
                f"<td class='num'>{perf.get('max_drawdown', 0):.2%}</td>"
                f"<td class='num'>{cv_cell}</td>"
                f"<td class='num'>{worst_cell}</td>"
                "<td class='fail'>未通过</td></tr>"
            )
        return (
            f"<h2>{label}</h2><div class='panel'><div class='table-wrap'>"
            "<table class='compare'><tr><th>函数族</th><th class='num'>拟合分</th>"
            "<th class='num'>年化</th><th class='num'>最大回撤</th>"
            "<th class='num'>邻域CV</th><th class='num'>最差邻居分</th><th>平原检验</th></tr>"
            + "".join(rows) + "</table></div></div>"
        )

    nav = build_nav(f"shortput_{symbol}")
    today = date.today().isoformat()
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><link rel="icon" href="{FAVICON}">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{symbol} · 卖沽策略评估</title>
<style>
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:0; font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif;
  background:var(--paper); color:var(--ink); }}
{NAV_CSS}
.container {{ max-width:1180px; margin:0 auto; padding:40px 32px 64px; }}
.kicker {{ font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px;
  color:var(--accent); text-transform:uppercase; margin-bottom:12px; }}
h1 {{ font-family:Georgia,"Songti SC","Times New Roman",serif; font-size:36px;
  line-height:1.2; font-weight:700; margin:0 0 10px; }}
h1 .num {{ font-family:Arial,sans-serif; }}
h2 {{ font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px; text-transform:uppercase;
  font-weight:600; margin:34px 0 12px; padding-bottom:8px; border-bottom:1px solid var(--ink); }}
h2 .en {{ font-size:11px; font-weight:400; color:var(--muted); margin-left:8px; letter-spacing:.5px; }}
.subtitle {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:28px; }}
.verdict {{ border-left:4px solid var(--accent); background:rgba(184,39,45,.05);
  padding:18px 22px; margin-bottom:28px; }}
.verdict .tag {{ font-family:Arial,sans-serif; font-size:11px; font-weight:700;
  letter-spacing:2px; color:var(--accent); }}
.verdict .big {{ font-family:Georgia,"Songti SC",serif; font-size:24px; font-weight:700;
  margin:8px 0; line-height:1.4; }}
.verdict p {{ margin:6px 0; font-size:13px; line-height:1.75; }}
.panel {{ margin-bottom:24px; }}
.table-wrap {{ overflow-x:auto; }}
table.compare {{ width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:12px; }}
table.compare th {{ text-align:left; padding:8px 10px; border-bottom:2px solid var(--ink);
  font-weight:600; white-space:nowrap; }}
table.compare td {{ padding:8px 10px; border-bottom:1px solid var(--rule); }}
table.compare td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.muted {{ color:var(--muted); }}
.fail {{ color:var(--accent); font-weight:700; }}
.note {{ font-size:12px; line-height:1.8; }}
.note li {{ margin-bottom:8px; }}
.hint {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:10px 0 0; line-height:1.7; }}
.risk {{ border-left:3px solid var(--accent); background:rgba(184,39,45,.04);
  padding:10px 14px; font-family:Arial,sans-serif; font-size:12px; line-height:1.7; margin-top:12px; }}
.footer {{ font-family:Arial,sans-serif; font-size:11px; color:var(--muted);
  border-top:1px solid var(--rule); padding-top:14px; margin-top:32px; }}
</style>
</head>
<body>
{nav}
<div class="container">
<div class="kicker">Short Put · Specification Assessment</div>
<h1><span class="num">{symbol}</span> 卖沽策略评估</h1>
<div class="subtitle">数据区间 {data_start} ~ {data_end} · 生成于 {today}</div>

<div class="verdict">
<div class="tag">ASSESSMENT RESULT</div>
<div class="big">无满足平原检验要求的策略</div>
<p>该标的已完成三轮调参探索（默认网格 / 扩大网格 / 放宽回撤并改用纯收益评分），
7 个函数族均能拟合出方案，但<b>三轮均无一方案通过参数平原检验</b>——
最优参数点是孤峰，参数稍作变动即失效，因此不设主方案、不纳入策略分析报告。</p>
</div>

<h2>判定标准<span class="en">Plateau Test · 三条同时满足</span></h2>
<div class="panel"><ul class="note">
<li>邻域 CV &lt; 0.15（参数邻域内的分数波动足够小）</li>
<li>邻域最差分数 ≥ 最优分数的 75%（邻居不能断崖式下跌）</li>
<li>无邻居触发回撤约束（−50% 缓冲带）</li>
</ul>
<p class="hint">这是防过拟合的硬性门槛：只有在参数邻域内稳定成立的策略才允许入网。</p></div>
{evidence_table(tuning, "第一轮 · 默认参数网格")}
{evidence_table(explore, "第二轮 · 扩大参数网格")}
{evidence_table(annual, "第三轮 · 放宽回撤 + 纯收益评分（口径不可比）")}

<h2>根因分析<span class="en">Why It Failed</span></h2>
<div class="panel"><ul class="note">
<li><b>不是"函数无效"</b>：扩大网格后 7 族全部有可行解，拟合分 0.356~0.391、回撤 −20%~−24%，
函数形态本身能拟合出策略。</li>
<li><b>是参数不稳健</b>：每个族的最差邻居分数都是 0.000——最优参数周围一挪动，
最大回撤就从约 −20% 跳到 −50%，触发回撤约束成为无可行解。</li>
<li><b>放宽回撤 + 纯收益评分也无效</b>：第三轮去掉回撤硬门槛、评分仅取收益项后，最优方案回撤反而达 −47%~−70%，平原检验仍全部失败（CV 1.0~1.73）。且该轮口径与全站 g(r)×h(dd) 不可比，分数不可横向对照。</li>
<li><b>扩大网格无法修复</b>：问题不在"找不到好参数"，而在"好参数周围没有平坦区域"。
这是科创50ETF 的波动特性与样本期（2023-06 起，含 2024 年极端行情）共同决定的。</li>
</ul>
<div class="risk">⚠ 若强行采用这些孤峰方案，样本外表现极可能大幅偏离回测结果。
按方法论约定，宁可留空也不编造稳健性不达标的策略。</div>
</div>

<h2>处理决定<span class="en">Decision</span></h2>
<div class="panel"><ul class="note">
<li><b>不写注册表、不设 primary、不生成策略回测页</b>——避免误导决策。</li>
<li>两份调参证据保留在仓库（<code>function_tuning_{symbol}.json</code>、
<code>function_exploration_{symbol}.json</code>），供复现与追溯，避免重复尝试。</li>
<li>该标的继续作为取数标的保留在 <code>etf_universe.yaml</code>；
首页保留行情展示位，但不显示开仓建议与回测结论。</li>
</ul></div>

<div class="footer">口径：平原检验阈值 CV&lt;0.15 / 最差邻居≥75% / 无回撤超限 ·
数据来源：本地 Tushare 行情（不入库）与三轮函数化调参证据（入库，第三轮为特殊口径） ·
仅供研究，非投资建议。</div>
</div>
</body>
</html>"""


def build_overview_html(kind: str) -> str:
    """生成 Economist 数据新闻风格的封面汇总页（研报语言：暖纸面/衬线/砖红/hairline）。"""
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    symbols = list(data["symbols"])
    primaries = {
        sym: data["symbols"][sym]["variants"][data["symbols"][sym]["primary"]]
        for sym in symbols
    }
    today = str(date.today())
    best_sym = max(symbols, key=lambda s: primaries[s]["perf"]["total_return"])
    # 整体最优方案：绝对综合分（与 select_primary 同一公式），无归一化
    from select_primary import absolute_score  # 同目录，main 时已在 sys.path

    best_overall_sym = max(symbols, key=lambda s: absolute_score(primaries[s]["perf"]))
    top = primaries[best_overall_sym]["perf"]
    # 全站统一报头导航（与详情页/多策略页共用 build_nav）
    nav_html = build_nav("shortput_overview")

    # 标的概览表：每标的一行，与宽跨总览共用表头与样式
    symbol_rows = ""
    for rank, sym in enumerate(symbols, 1):
        p = primaries[sym]["perf"]
        symbol_rows += (
            f"<tr><td class='rank'>#{rank}</td>"
            f"<td class='code'>{sym}</td>"
            f"<td class='plan'>{primaries[sym]['label']}</td>"
            f"<td class='num'>{absolute_score(p):.4f}</td>"
            f"<td class='num up'>{_fmt_pct(p['total_return'])}</td>"
            f"<td class='num'>{_fmt_pct(p['max_drawdown'])}</td>"
            f"<td class='go'><a href='report_{sym}.html'>详情 →</a></td></tr>"
        )

    # 函数横向矩阵：同一函数在各标的上的收益（检验"哪个函数普适"）。
    # 变体 key 带标的后缀（如 logistic_510300），按函数类型归一化后横向对比；
    # 某标的未拟合该函数则留「—」，不编造数字。
    by_kind: dict[str, dict[str, str | None]] = {}
    for s in symbols:
        for v in data["symbols"][s]["variants"].values():
            kind = v.get("params", {}).get("strategy.dynamic_floor.formula_type", "—")
            by_kind.setdefault(kind, {})[s] = _fmt_pct(v["perf"]["total_return"])
    matrix_rows = []
    for kind in sorted(by_kind):
        cells = "".join(
            f"<td class='num'>{by_kind[kind].get(s) or '—'}</td>" for s in symbols
        )
        marker = " ★" if all(
            data["symbols"][s]["primary"].startswith(f"{kind}_") for s in symbols
        ) else ""
        matrix_rows.append(f"<tr><td>{kind}{marker}</td>{cells}</tr>")
    matrix_head = "".join(f"<th class='num'>{s}</th>" for s in symbols)

    # 关键发现：按「结论 → 证据 → 边界」三层组织。
    # 落选函数的逐条收益不再是"发现"，移到下方函数横向矩阵统一呈现。
    findings = []
    worst_dd = max(symbols, key=lambda s: abs(primaries[s]["perf"]["max_drawdown"]))
    all_positive = all(primaries[s]["perf"]["total_return"] > 0 for s in symbols)
    findings.append(
        f"<span class='flayer'>结论</span>主方案在 <strong>{'全部' if all_positive else '部分'}标的</strong>"
        f"取得正收益；收益最高 <strong>{best_sym} {_fmt_pct(primaries[best_sym]['perf']['total_return'])}</strong>。"
    )
    # 逐标的与买入持有比回撤，按实际结果措辞——不能硬编码"均显著低于"
    dd_better = [
        s for s in symbols
        if abs(primaries[s]["perf"]["max_drawdown"])
        < abs(data["symbols"][s]["benchmarks"]["buy_hold"]["perf"]["max_drawdown"])
    ]
    if len(dd_better) == len(symbols):
        dd_text = "各标的回撤均低于同期买入持有。"
    elif dd_better:
        dd_text = (f"仅 {'、'.join(dd_better)} 回撤低于同期买入持有，"
                   f"{'、'.join(s for s in symbols if s not in dd_better)} 反而更深。")
    else:
        dd_text = "各标的回撤均未低于同期买入持有。"
    findings.append(
        f"<span class='flayer'>结论</span>回撤最深：{worst_dd} "
        f"{_fmt_pct(primaries[worst_dd]['perf']['max_drawdown'])}；{dd_text}"
    )
    # 证据层：各标的选出不同函数 + 同一函数跨标的收益差——参数不可套用
    kinds = [
        data["symbols"][s]["variants"][data["symbols"][s]["primary"]]
        .get("params", {}).get("strategy.dynamic_floor.formula_type", "—")
        for s in symbols
    ]
    unique_kinds = sorted(set(kinds))
    findings.append(
        f"<span class='flayer'>证据</span>各标的分别拟合出 "
        f"<strong>{'、'.join(unique_kinds)}</strong> 等不同函数（见拟合页），"
        "印证<strong>函数与参数不可跨标的套用</strong>；下方横向矩阵给出逐函数对比。"
    )
    # 边界层：口径说明，避免读者把样本内结果当显著优势
    findings.append(
        "<span class='flayer'>边界</span>权益按结算价逐日重估持仓市值（卖方为负），"
        "滑点 0、结算价成交；所有参数由全样本拟合，属样本内探索，"
        "DSR 与分段检验见详情页「方法边界」。"
    )
    findings_html = "".join(
        f'<div class="finding"><span class="fnum">{i:02d}</span><span>{t}</span></div>'
        for i, t in enumerate(findings, 1)
    )

    css = NAV_CSS + """
:root { --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }
* { box-sizing:border-box; }
body { margin:0; background:var(--paper); color:var(--ink); font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif; }
.wrap { max-width:1180px; margin:0 auto; padding:48px 32px 72px; }
.kicker { font-family:Arial,sans-serif; font-size:11px; letter-spacing:2px; color:var(--accent);
  text-transform:uppercase; margin-bottom:18px; }
h1 { font-family:Georgia,"Songti SC","Times New Roman",serif; font-size:36px; line-height:1.2; margin:0 0 20px; font-weight:700; }
.deck { font-size:18px; line-height:1.75; max-width:730px; color:#333; margin:0 0 18px; }
.meta { font-family:Arial,sans-serif; font-size:11px; color:var(--muted); letter-spacing:.5px; margin-bottom:36px; }
.kpis { display:grid; grid-template-columns:repeat(4,1fr); border-top:2px solid var(--ink);
  border-bottom:1px solid var(--rule); margin-bottom:44px; }
.kpis .k { padding:18px 18px 20px 0; border-right:1px solid var(--rule); display:flex; flex-direction:column; }
.kpis .k:last-child { border-right:none; padding-right:0; }
.kpis .k:not(:first-child) { padding-left:18px; }
.kl { font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-bottom:10px; }
.kv { font-size:26px; font-weight:700; line-height:1.1; }
.ks { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:8px; }
.up,.pos { color:var(--accent); } .neg { color:#16705a; }
.section { margin-top:40px; scroll-margin-top:20px; }
.section h2 { font-family:Arial,sans-serif; font-size:14px; letter-spacing:1.5px; text-transform:uppercase;
  border-bottom:1px solid var(--ink); padding-bottom:8px; margin:0 0 6px; }
.section .hint { font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin:0 0 18px; }
.symbol-table { width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:13px; }
.symbol-table th { border-bottom:1px solid var(--ink); padding:9px 10px; text-align:left; font-weight:600; font-size:11px; }
.symbol-table th.num { text-align:right; }
.symbol-table td { border-bottom:1px solid var(--rule); padding:11px 10px; }
.symbol-table tr:hover td { background:rgba(184,39,45,.04); }
.symbol-table .rank { font-size:10px; font-weight:700; color:var(--accent); }
.symbol-table .code { font-family:Arial,sans-serif; font-size:16px; font-weight:700; font-variant-numeric:tabular-nums; }
.symbol-table .plan { font-size:11px; color:var(--muted); }
.symbol-table .go { text-align:right; font-size:11px; }
.symbol-table .go a { color:var(--accent); text-decoration:none; white-space:nowrap; }
.symbol-table .go a:hover { text-decoration:underline; }
table { width:100%; border-collapse:collapse; font-family:Arial,sans-serif; font-size:13px; }
th { border-bottom:1px solid var(--ink); padding:9px 8px; text-align:left; font-weight:600; }
td { border-bottom:1px solid var(--rule); padding:10px 8px; }
.num { text-align:right; font-variant-numeric:tabular-nums; }
.finding { display:flex; gap:14px; align-items:flex-start; padding:11px 0; border-bottom:1px solid var(--rule);
  font-size:13px; line-height:1.85; }
.finding:last-child { border-bottom:none; }
.fnum { font-family:Arial,sans-serif; font-size:11px; font-weight:700; color:var(--accent);
  min-width:26px; padding-top:2px; flex-shrink:0; }
.flayer { display:inline-block; font-family:Arial,sans-serif; font-size:10px; font-weight:700;
  color:var(--paper); background:var(--muted); border-radius:2px; padding:1px 5px;
  margin-right:7px; vertical-align:1px; letter-spacing:.5px; }
.toc { font-family:Arial,sans-serif; font-size:11px; color:var(--muted); margin-top:34px;
  border-top:1px solid var(--rule); padding-top:14px; }
.toc a { color:var(--ink); text-decoration:none; margin-right:16px; }
.toc a:hover { color:var(--accent); }
.src { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); margin-top:34px; font-style:italic; }
@media (max-width:900px) {
  .kpis,.combo { grid-template-columns:repeat(2,1fr); }
  h1 { font-size:36px; }
}
@media (max-width:640px) {
  .wrap { padding:28px 16px 48px; }
  h1 { font-size:26px; line-height:1.3; overflow-wrap:break-word; }
  .kicker, .meta { font-size:9px; letter-spacing:1px; overflow-wrap:anywhere; }
  .deck { font-size:15px; }
  .kpis { grid-template-columns:repeat(2,1fr); }
  .kpis .k:nth-child(2) { border-right:none; }
  .kpis .k:nth-child(-n+2) { border-bottom:1px solid var(--rule); }
  .kv { font-size:27px; }
  .symbol-table { font-size:11px; }
  .symbol-table th, .symbol-table td { padding:8px 5px; }
  .mobile-hide { display:none !important; }
  .toc { line-height:2.2; }
  .finding { font-size:12px; }
}
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><link rel="icon" href="{FAVICON}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Short Put · Multi-Symbol Overview</title>
<style>{css}</style></head><body>
{nav_html}
<div class="wrap">
  <div class="kicker">Short Put Rolling Backtest · Research Summary</div>
  <h1>ETF 期权卖沽移仓 · 多标的回测</h1>
  <div class="deck">现金担保卖出平值认沽，临近到期滚动移仓赚取时间价值。各标的分别做连续函数拟合，平原检验复核稳健性。</div>
  <div class="meta">{len(symbols)} 个标的 · 共同区间 2022-09 起 · 生成于 {today}</div>

  <div class="kpis">
    <div class="k"><span class="kl">最优方案 · 标的</span><span class="kv">{best_overall_sym}</span><span class="ks">拟合分 {absolute_score(top):.4f} · g(r)×h(dd)</span></div>
    <div class="k"><span class="kl">该方案收益率</span><span class="kv up">{_fmt_pct(top['total_return'])}</span><span class="ks">累计收益</span></div>
    <div class="k"><span class="kl">该方案拟合分</span><span class="kv">{absolute_score(top):.4f}</span><span class="ks">收益与回撤各一次</span></div>
    <div class="k"><span class="kl">该方案最大回撤</span><span class="kv">{_fmt_pct(top['max_drawdown'])}</span><span class="ks">历史最深回撤</span></div>
  </div>

  <section class="section" id="findings">
    <h2>核心发现</h2>
    <p class="hint">从回测数据中自动提炼的结论——先看结论，再看标的细节与参数证据</p>
    {findings_html}
  </section>

  <section class="section" id="overview">
    <h2>标的概览</h2>
    <p class="hint">各标的独立回测的主方案对比，点击行尾进入完整详情页</p>
    <table class="symbol-table">
      <thead><tr><th>#</th><th>标的</th><th>主方案</th><th class="num">拟合分</th><th class="num">累计收益</th><th class="num">最大回撤</th><th class="go">详情</th></tr></thead>
      <tbody>{symbol_rows}</tbody>
    </table>
  </section>

  <section class="section mobile-hide" id="matrix">
    <h2>函数横向矩阵</h2>
    <p class="hint">同一函数在各标的上的收益——检验"哪个函数形态普适"。★ 表示有标的选它为主方案；「—」表示该标的未拟合此函数（回撤约束下无可行解或平原检验淘汰），不编造数字。</p>
    <table>
      <thead><tr><th>函数</th>{matrix_head}</tr></thead>
      <tbody>{''.join(matrix_rows)}</tbody>
    </table>
  </section>

  <div class="toc"><a href="#findings">核心发现</a><a href="#overview">标的概览</a><a href="#matrix">函数横向矩阵</a>
    <a href="report_fit.html">拟合 · 函数定义与选择 →</a></div>
  <div class="src">数据基础：各标的期权日行情与合约数据 · 口径：现金担保卖沽，详见工程说明 · 生成于 {today}</div>
</div>
</body></html>
"""

def build_dual_html(symbol: str) -> str:
    """510300 专用：共同区间(默认) + 全区间(备选) 两套正文，页面底部切换。

    做法：分别渲染两份完整 HTML，取第二份的 container 正文与 script，
    包进各自的 .win-view；第一份的 head/style 作为整页唯一 head。
    图表与按钮 DOM id 用 suffix 隔离，避免串台。
    """
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    s = data["symbols"][symbol]
    alt = s.get("alt_window")
    if not alt:
        return build_html(symbol)

    html_common = build_html(symbol, s_override=s, suffix="")
    html_full = build_html(symbol, s_override=alt, suffix="_full")

    def extract(html: str) -> tuple[str, str]:
        body_start = html.index('<div class="container">')
        body_end = html.index("\n<script>\n", body_start)
        body = html[body_start:body_end]
        script_start = body_end + len("\n<script>\n")
        script_end = html.index("\n</script>", script_start)
        return body, html[script_start:script_end]

    body_common, js_common = extract(html_common)
    body_full, js_full = extract(html_full)

    # 页头副标题标注当前区间；两份的日期本就不同，这里只加视图标记
    switcher = f"""
<div class="win-switch" style="max-width:1180px;margin:0 auto;padding:0 32px 40px;">
  <details>
    <summary style="font-family:Arial,sans-serif;font-size:10px;color:#6b6659;cursor:pointer;
      border-top:1px solid #c9c3b4;padding-top:10px;">回测区间 · 切换（默认共同区间，与其他标的对齐）</summary>
    <div style="font-family:Arial,sans-serif;font-size:11px;color:#6b6659;line-height:1.8;margin-top:8px;">
      <label style="margin-right:16px;"><input type="radio" name="win" value="common" checked
        onclick="switchWindow('common')"> 共同区间 2022-09 起（{len(s['equity']['dates'])} 天，默认）</label>
      <label><input type="radio" name="win" value="full"
        onclick="switchWindow('full')"> 全区间 {alt['equity']['dates'][0][:7]} 起（{len(alt['equity']['dates'])} 天）</label>
      <div style="margin-top:6px;">
        参数按共同区间（2022-09 起）调参，与其他标的口径一致；全区间视图是把同一套参数在该区间复跑，
        非为该区间单独优化——故其回撤可能超出调参时的 −50% 约束，属正常的区间外表现。<br>
        统计证据（DSR / 分段检验 / 拟合说明）随默认区间的调参证据固定，不随视图切换；
        累计收益因区间长度不同不可直接横向比较，年化已按各自区间折算。
      </div>
    </div>
  </details>
</div>
"""
    toggle_js = """
function switchWindow(w) {
  document.querySelectorAll('.win-view').forEach(function (v) {
    v.style.display = v.getAttribute('data-window') === w ? '' : 'none';
  });
  // 隐藏容器内 ECharts 初始化时宽度为 0，切回可见后 resize 重绘
  if (w === 'full' && window.__chartFull) { window.__chartFull.resize(); }
  if (w === 'common' && window.__chartCommon) { window.__chartCommon.resize(); }
}
"""

    head_end = html_common.index('<div class="container">')
    head = html_common[:head_end]
    combined = (
        head
        + '<div class="win-view" data-window="common">\n' + body_common + '\n</div>\n'
        + '<div class="win-view" data-window="full" style="display:none;">\n' + body_full + '\n</div>\n'
        + switcher
        + "<script>\n" + js_common + "\n" + js_full + "\n" + toggle_js + "\n</script>\n"
        + "</body>\n</html>\n"
    )
    return combined


def main(argv: list[str] | None = None) -> int:
    """生成所有标的的 HTML 报告，并抽取内联 JS 供语法校验。"""
    import argparse

    parser = argparse.ArgumentParser(description="生成回测 HTML 报告")
    parser.add_argument("--symbols", nargs="+", default=None, help="标的列表，默认读数据文件")
    args = parser.parse_args(argv)

    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    symbols = args.symbols or list(data["symbols"])

    for symbol in symbols:
        html = build_dual_html(symbol) if "alt_window" in data["symbols"][symbol] else build_html(symbol)
        out = OUTPUT_PATH.with_name(f"report_{symbol}.html")
        out.write_text(html, encoding="utf-8")
        # 抽取内联 JS 供 node --check 校验
        start, end = html.rfind("<script>"), html.rfind("</script>")
        if start != -1 and end != -1:
            check_path = out.parent / f"_check_{symbol}.js"
            check_path.write_text(html[start + len("<script>") : end], encoding="utf-8")
        print(f"HTML 报告已生成: {out}")

    # 无平原合格方案的标的：生成说明页（不硬凑策略入网）
    for symbol in NO_STRATEGY_SYMBOLS:
        if args.symbols and symbol not in args.symbols:
            continue
        html = build_no_strategy_html(symbol)
        if not html:
            continue
        out = OUTPUT_PATH.with_name(f"report_{symbol}.html")
        out.write_text(html, encoding="utf-8")
        print(f"HTML 报告已生成: {out}（无合格方案说明页）")

    # 卖沽总览页（无内联 JS）；跨策略总览由 generate_home.py 产出 report.html
    overview_path = OUTPUT_PATH.with_name("report_shortput.html")
    overview_path.write_text(build_overview_html("summary"), encoding="utf-8")
    print(f"HTML 报告已生成: {overview_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
