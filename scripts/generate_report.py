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

import itertools
import json
import re
from datetime import date
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
LEDGER_PATH = PROJECT_ROOT / "outputs" / "backtest" / "trial_ledger.json"
WF_PATH = PROJECT_ROOT / "outputs" / "backtest" / "walk_forward.json"
OUTPUT_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report.html"

# 标签页图标：红底白字 OP（沿用历史品牌标记），内联 SVG 无需额外文件
FAVICON = "data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2064%2064%22%3E%3Crect%20width%3D%2264%22%20height%3D%2264%22%20rx%3D%2212%22%20fill%3D%22%23b8272d%22%2F%3E%3Ctext%20x%3D%2232%22%20y%3D%2242%22%20font-family%3D%22Arial%2Csans-serif%22%20font-size%3D%2228%22%20font-weight%3D%22700%22%20fill%3D%22%23fff%22%20text-anchor%3D%22middle%22%3EOP%3C%2Ftext%3E%3C%2Fsvg%3E"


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


def _param_cells(variant: dict, edges: list[tuple[float, float]]) -> tuple[list[str], str]:
    """把一个参数组展开成各价格区间的单元格值，返回 (cells, unit)。

    edges 是 (lower, upper) 区间列表；按 variant.family 决定读哪组参数。
    """
    family = variant["family"]
    bands = variant.get("params", {}).get(f"strategy.{family}.bands")
    if not bands:
        # 固定比例族：无价格区间，返回空占位
        return (["—"] * len(edges), "static")
    unit = "张" if family == "count_by_price" else "%"
    value_key = "count" if family == "count_by_price" else "ratio"
    cells: list[str] = []
    for low, _high in edges:
        # 找该区间对应的 band：bands 按 upper 升序，取第一个 upper > low 的档
        matched = None
        for b in bands:
            if b["upper"] > low:
                matched = b
                break
        if matched is None:
            matched = bands[-1]
        val = matched[value_key]
        if unit == "%":
            val = round(val * 100, 4)
            cells.append(f"{val:g}%")
        else:
            cells.append(f"{val:g}张")
    return (cells, unit)



NAV_CSS = """
/* 全站移动端防溢出兜底：任何子元素不得撑破视口 */
html, body { max-width:100%; overflow-x:hidden; }
img, table, svg, canvas { max-width:100%; }
/* 全站统一报头：所有页面共享，避免切换时字体字号漂移 */
.mast { max-width:1180px; margin:0 auto; padding:18px 32px 12px;
  border-bottom:3px double var(--ink); display:flex; justify-content:space-between; align-items:center; }
.mast .brand { font-size:20px; font-weight:700; display:flex; align-items:center; gap:10px; }
.mast .brand-mark { display:inline-flex; align-items:center; justify-content:center;
  width:26px; height:26px; background:var(--accent); color:var(--paper);
  border-radius:6px; font-family:Arial,sans-serif; font-size:11px; font-weight:700; letter-spacing:.5px; }
.mast .brand em { color:var(--accent); font-style:normal; }
.mast .date { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }
@media (max-width:900px) { .mast { padding:14px 20px; } }
@media (max-width:640px) { .mast { padding:12px 16px 10px; }
  .mast .brand { font-size:16px; } .mast .date { font-size:9px; } }
.tabbar { position:sticky; top:0; z-index:100; background:rgba(244,241,232,.97);
  backdrop-filter:blur(8px); border-bottom:2px solid var(--ink); }
.tabbar-inner { max-width:1180px; margin:0 auto; padding:0 32px; display:flex; align-items:stretch; gap:0;
  flex-wrap:wrap; overflow:visible; }
.nav-home { font-family:Arial,sans-serif; font-size:13px; font-weight:700; color:var(--muted);
  text-decoration:none; padding:11px 20px 11px 0; margin-right:12px; border-bottom:3px solid transparent;
  margin-bottom:-2px; white-space:nowrap; }
.nav-home:hover { color:var(--accent); }
.nav-home.active { color:var(--accent); border-bottom-color:var(--accent); }
.nav-item { position:relative; display:flex; align-items:stretch; }
.nav-top { font-family:Arial,sans-serif; font-size:13px; font-weight:700; color:var(--muted);
  text-decoration:none; padding:11px 18px; border-bottom:3px solid transparent; margin-bottom:-2px;
  white-space:nowrap; display:flex; align-items:center; gap:5px; }
.nav-item.current .nav-top { color:var(--accent); border-bottom-color:var(--accent); }
.nav-top.active { color:var(--accent); }
.caret { font-size:9px; opacity:.7; transition:transform .15s; }
/* hover 展开只在真正支持悬停的设备生效，避免触屏上 hover 状态粘滞关不掉 */
@media (hover:hover) and (pointer:fine) {
  .nav-item:hover .nav-top { color:var(--accent); }
  .nav-item:hover .caret { transform:rotate(180deg); }
  .nav-item:hover .nav-dropdown { display:block; }
}
.nav-item.open .caret { transform:rotate(180deg); }
.nav-dropdown { display:none; position:absolute; top:100%; left:0; min-width:150px;
  background:var(--paper); border:1px solid var(--rule); border-top:none;
  box-shadow:0 8px 24px rgba(0,0,0,.10); z-index:200; }
.nav-item.open .nav-dropdown { display:block; }
.nav-sub { display:block; font-family:Arial,sans-serif; font-size:12px; font-weight:500;
  color:var(--muted); text-decoration:none; padding:10px 16px; border-bottom:1px solid var(--rule); }
.nav-sub:last-child { border-bottom:none; }
.nav-sub:hover { color:var(--accent); background:rgba(184,39,45,.05); }
.nav-sub.active { color:var(--accent); font-weight:700; border-left:3px solid var(--accent); padding-left:13px; }
@media (max-width:900px) { .tabbar-inner { padding:0 20px; } .nav-home { padding-right:14px; margin-right:6px; }
  .nav-top { padding:10px 12px; font-size:12px; } }
@media (max-width:640px) { .tabbar-inner { padding:0 12px; flex-wrap:nowrap;
    overflow-x:auto; -webkit-overflow-scrolling:touch; scrollbar-width:none; }
  .tabbar-inner::-webkit-scrollbar { display:none; }
  .tabbar { backdrop-filter:none; } /* backdrop-filter 会裁剪 sticky 容器内的绝对定位下拉 */
  .nav-home { padding:10px 8px 10px 0; font-size:12px; margin-right:4px; flex-shrink:0; }
  .nav-top { padding:10px 8px; font-size:12px; }
  .nav-item { flex-shrink:0; }
  .nav-dropdown { min-width:130px; } }
"""

CATEGORY_CONFIG = PROJECT_ROOT / "config" / "report_categories.yaml"


def load_categories() -> list[dict]:
    """加载报告分类配置，校验页面 key 唯一。"""
    cfg = yaml.safe_load(CATEGORY_CONFIG.read_text(encoding="utf-8")) or {}
    categories = sorted(cfg["categories"], key=lambda c: c.get("order", 999))
    keys = [p["key"] for c in categories for p in c["pages"]]
    if len(keys) != len(set(keys)):
        raise ValueError(f"报告页面 key 重复: {[k for k in keys if keys.count(k) > 1]}")
    return categories


def build_nav(active: str, symbols: list[str] | None = None) -> str:
    """生成配置驱动的导航：总览入口 + 策略大类（多页自动带 hover/点击下拉）。"""
    cfg = yaml.safe_load(CATEGORY_CONFIG.read_text(encoding="utf-8")) or {}
    home = cfg["home"]
    categories = sorted(cfg["categories"], key=lambda c: c.get("order", 999))

    # 校验 key 唯一（含 home）
    keys = [home["key"]] + [p["key"] for c in categories for p in c["pages"]]
    if len(keys) != len(set(keys)):
        raise ValueError(f"导航页面 key 重复: {[k for k in keys if keys.count(k) > 1]}")

    # 定位当前页
    active_cat = None
    if active in (home["key"], home["label"]):
        active_cat = home["key"]
    for cat in categories:
        if any(p["key"] == active or p["label"] == active for p in cat["pages"]):
            active_cat = cat["key"]
            break
    if active_cat is None:
        raise ValueError(f"导航 active 未匹配任何页面: {active}")

    # 总览入口
    home_html = (
        f'<a class="nav-home{" active" if active_cat == home["key"] else ""}" '
        f'href="{home["file"]}">{home["label"]}</a>'
    )

    # 策略大类：只有一个大类时平铺全部页面，省去"点大类→再点子项"两步；
    # 恢复多策略大类后自动回到下拉模式，配置项无需改动。
    cats_html = []
    flat = len(categories) == 1
    for cat in categories:
        if flat:
            for p in cat["pages"]:
                is_active = p["key"] == active or p["label"] == active
                cats_html.append(
                    f'<div class="nav-item{" current" if is_active else ""}">'
                    f'<a class="nav-top{" active" if is_active else ""}" '
                    f'href="{p["file"]}">{p["label"]}</a></div>'
                )
            continue
        multi = len(cat["pages"]) >= 2
        is_current = cat["key"] == active_cat
        if multi:
            first = cat["pages"][0]
            subs = "".join(
                f'<a class="nav-sub{" active" if (p["key"] == active or p["label"] == active) else ""}" '
                f'href="{p["file"]}">{p["label"]}</a>'
                for p in cat["pages"]
            )
            cats_html.append(
                f'<div class="nav-item has-sub{" current" if is_current else ""}">'
                f'<a class="nav-top" href="{first["file"]}">{cat["label"]}<span class="caret">▾</span></a>'
                f'<div class="nav-dropdown">{subs}</div>'
                f'</div>'
            )
        else:
            page = cat["pages"][0]
            cats_html.append(
                f'<div class="nav-item{" current" if is_current else ""}">'
                f'<a class="nav-top{" active" if is_current else ""}" href="{page["file"]}">'
                f'{cat["label"]}</a></div>'
            )
    nav_items = "".join(cats_html)
    return (
        '<div class="mast">'
        '<div class="brand"><span class="brand-mark">OP</span>ETF OPTIONS <em>RESEARCH</em></div>'
        f'<div class="date">{date.today().isoformat()} · Research Note</div>'
        '</div>'
        f'<nav class="tabbar"><div class="tabbar-inner">{home_html}{nav_items}</div></nav>'
        '<script>'
        'document.querySelectorAll(".has-sub > .nav-top").forEach(function(a){'
        'a.addEventListener("click",function(e){'
        'if(window.matchMedia("(hover: none)").matches){'
        'e.preventDefault();var p=a.parentElement;'
        'var wasOpen=p.classList.contains("open");'
        'document.querySelectorAll(".nav-item.open").forEach(function(x){x.classList.remove("open")});'
        'if(!wasOpen)p.classList.add("open");}});});'
        'document.addEventListener("click",function(e){'
        'if(!e.target.closest(".nav-item"))'
        'document.querySelectorAll(".nav-item.open").forEach(function(x){x.classList.remove("open")});});'
        '</script>'
    )

def build_html(symbol: str) -> str:
    """生成单个标的的完整 HTML。"""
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
    s = data["symbols"][symbol]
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

    # 主表入选规则（可沿用到其他标的/策略）：
    #   1. 主方案  2. Calmar 最高  3. 收益最高  4. 每个策略族的代表  5. 两个基准
    others = [k for k in variants if k != primary_key]
    calmar_key = max(
        others,
        key=lambda k: variants[k]["perf"].get("calmar_ratio") or -9,
        default=None,
    )
    return_key = max(
        (k for k in others if k != calmar_key),
        key=lambda k: variants[k]["perf"]["total_return"],
        default=None,
    )
    main_keys = [primary_key]
    for k in (calmar_key, return_key):
        if k and k not in main_keys:
            main_keys.append(k)
    seen_families = {variants[k]["family"] for k in main_keys}
    for k in others:
        # 族代表只补 role=peer 的跨策略对照；sensitivity（如固定比例基线）进折叠区
        if variants[k]["role"] == "peer" and variants[k]["family"] not in seen_families:
            main_keys.append(k)
            seen_families.add(variants[k]["family"])
    collapsed_keys = [k for k in variants if k not in main_keys]

    # 曲线与明细只放跨族对照，避免线条和按钮过多
    peer_keys = [
        k for k, v in variants.items()
        if v["role"] == "peer" and v["family"] != primary["family"]
    ]

    def perf_row(key: str, label: str, sub: str) -> str:
        v = variants[key]
        return (
            "<tr>"
            f"<td><strong>{label}</strong><br><span class='en'>{sub}</span></td>"
            + _perf_cells(v["perf"]) + "</tr>"
        )

    # 全部标签按实际绩效排名生成，不硬编码"Calmar 最高"——
    # 调参或口径修正后主方案未必仍是最优，标签必须跟着数据走。
    ranked_calmar = sorted(
        variants, key=lambda k: variants[k]["perf"].get("calmar_ratio") or -9, reverse=True
    )
    ranked_return = sorted(
        variants, key=lambda k: variants[k]["perf"]["total_return"], reverse=True
    )
    top_calmar, top_return = ranked_calmar[0], ranked_return[0]

    def reason(key: str) -> str:
        tags = []
        if key == primary_key:
            tags.append("主方案")
        if key == top_calmar:
            tags.append("Calmar 最高")
        if key == top_return:
            tags.append("收益最高")
        return " · ".join(tags) or "同类代表"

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

    # 折叠区：未入选主表的方案，补参数说明
    def param_summary(v: dict) -> str:
        family = v["family"]
        bands = v.get("params", {}).get(f"strategy.{family}.bands", [])
        if not bands:
            params = v.get("params", {})
            return (
                f"下限 {params.get('strategy.collateral_ratio', 0):.0%} / "
                f"上限 {params.get('strategy.max_collateral_ratio', 0):.0%}，静态不分档"
            )
        unit = "张" if family == "count_by_price" else "%"
        key = "count" if family == "count_by_price" else "ratio"
        vals = []
        for b in bands:
            if b["upper"] >= 999:
                continue
            val = b[key] * 100 if unit == "%" else b[key]
            vals.append(f"{val:g}{unit}")
        return " / ".join(vals) + (" → 0" if unit == "%" else " → 0张")

    collapsed_rows: list[str] = []
    for key in collapsed_keys:
        v = variants[key]
        collapsed_rows.append(
            "<tr>"
            f"<td><strong>{v['label']}</strong></td>"
            f"<td>{param_summary(v)}</td>"
            + _perf_cells(v["perf"]) + "</tr>"
        )
    # 策略实验行：复用同一表头，第二列只放简短标识，详细机制写在表下文字
    experiment_details: list[str] = []
    # 实验基于 159915 运行，未在其他标的上重跑——避免张冠李戴
    experiments_for_page = data.get("experiments", []) if symbol == "159915" else []
    for exp in experiments_for_page:
        collapsed_rows.append(
            "<tr>"
            f"<td><strong>实验 · {exp['label']}</strong></td>"
            f"<td>{exp['param']}</td>"
            + _perf_cells(exp["perf"]) + "</tr>"
        )
        detail = exp.get("group_detail", exp["detail"])
        if detail not in experiment_details:
            experiment_details.append(detail)
    collapsed_table = "\n".join(collapsed_rows)
    # 表下机制说明按实验组去重（A/D 各一条，不逐参数重复）
    # 无实验时整段不渲染：2026-11-30 全面函数化后，旧实验以离散方案为基准已移除
    experiment_section = ""
    if experiment_details:
        experiment_section = (
            "<p class='hint' style='margin-top:14px;'><strong>实验机制说明</strong></p>"
            "<ul class='note'>" + "".join(f"<li>{d}</li>" for d in experiment_details) + "</ul>"
        )

    # 参数敏感 / 函数对照：
    # 全部函数化后没有 band 区间，改出"函数对照表"（公式+参数+分数）；
    # 若仍有离散方案（历史回溯）则保留原区间矩阵。
    uppers: set[float] = set()
    for v in variants.values():
        for b in v.get("params", {}).get(f"strategy.{v['family']}.bands", []):
            if b["upper"] < 999:
                uppers.add(b["upper"])
    upper_list = sorted(uppers)

    if not upper_list:
        # 纯函数化：行=函数方案，列=函数类型/公式/参数/角色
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
    else:
        edges: list[tuple[float, float]] = [(0.0, upper_list[0])]
        for lo, hi in itertools.pairwise(upper_list):
            edges.append((lo, hi))
        edges.append((upper_list[-1], 999.0))

        sens_rows = []
        for key, v in variants.items():
            cells, unit = _param_cells(v, edges)
            if unit == "static":
                continue
            marker = " ★" if key == primary_key else ""
            sens_rows.append(
                "<tr>"
                f"<td><strong>{v['label']}{marker}</strong></td>"
                + "".join(f"<td class='num'>{c}</td>" for c in cells)
                + "</tr>"
            )
        sens_table = "\n".join(sens_rows)
        sens_header = "".join(
            (f"<th class='num'>&lt;{hi:g}</th>" if lo == 0 else f"<th class='num'>{lo:g}–{hi:g}</th>")
            if hi < 999 else f"<th class='num'>≥{lo:g}</th>"
            for lo, hi in edges
        )
        sens_hint = (
            "单元格为该价格区间内的参数值（动态保证金率为占用比例 %，"
            "倒金字塔分档为保底张数）；固定比例不分区间。★ 为主方案。"
        )
    # 权益曲线：主方案 / 跨策略对照 / 基准
    curve_specs = [
        (_legend_name(primary["label"]), "primary", "#c0392b", 2),
    ]
    for key in peer_keys:
        curve_specs.append((_legend_name(variants[key]["label"]), key, "#16855a", 1.5))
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

    # 明细表：主方案 + 跨策略对照 + ATM
    short_names = {
        "primary": "主方案 · 动态保证金率",
        "atm": "基准 · ATM 移仓",
        "count_pyramid_50": "对照 · 倒金字塔分档",
        "count_linear_30": "对照 · 等差分档",
    }
    detail_specs = [("primary", short_names["primary"], primary["trades"])]
    for key in peer_keys:
        detail_specs.append((key, short_names.get(key, variants[key]["label"]), variants[key]["trades"]))
    # 收益最优的两个实验加入明细（价格分位500日 / 趋势过滤MA20）
    for target, short in (
        ("价格分位 500日", "实验 · 价格分位"),
        ("趋势过滤 MA20", "实验 · 趋势过滤"),
    ):
        exp = next((e for e in experiments_for_page if e["label"] == target), None)
        if exp:
            detail_specs.append((f"exp_{exp['group']}", short, exp["trades"]))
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
  document.querySelectorAll('#detailBtns .btn').forEach(function (b) {{
    b.classList.toggle('active', b.getAttribute('data-variant') === v);
  }});
  document.querySelectorAll('.detail-row').forEach(function (row) {{
    row.style.display = row.getAttribute('data-variant') === v ? '' : 'none';
  }});
}}
document.querySelectorAll('#detailBtns .btn').forEach(function (btn) {{
  btn.addEventListener('click', function () {{ showVariant(btn.getAttribute('data-variant')); }});
}});
showVariant('primary');

try {{
  if (typeof echarts === 'undefined') {{ throw new Error('ECharts 未加载'); }}
  const chart = echarts.init(document.getElementById('equityChart'));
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
  document.getElementById('equityChart').innerHTML =
    '<div style="padding:40px;text-align:center;color:#9ca3af;font-size:13px;">图表加载失败（需联网加载 ECharts）：' + e.message + '</div>';
}}
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><link rel="icon" href="{FAVICON}">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{symbol} 卖沽移仓回测报告</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>
:root {{ --paper:#f4f1e8; --ink:#1c1c1c; --accent:#b8272d; --rule:#c9c3b4; --muted:#6b6659; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; padding:0; font-family:Arial,"PingFang SC","Microsoft YaHei",sans-serif;
  background:var(--paper); color:var(--ink); }}
{NAV_CSS}
.container {{ max-width:1180px; margin:0 auto; padding:40px 32px 64px; }}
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
#equityChart {{ width:100%; height:380px; }}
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
  .tldr p {{ font-size:13px; }}
  .cards {{ grid-template-columns:repeat(2,1fr); }}
  .card {{ padding:12px 10px 14px 0; }}
  .card:not(:first-child) {{ padding-left:10px; }}
  .card .value {{ font-size:21px; }}
  #equityChart {{ height:280px; }}
  .table-wrap {{ overflow-x:auto; }}
  .mobile-hide {{ display:none !important; }}
  .note {{ font-size:12px; }}
}}
</style>
</head>
<body>
{nav}
<div class="container">
<h1>{page_title}</h1>
<div class="subtitle">Short Put Rolling Backtest · 初始资金 ¥1,000,000 · {first_day} ~ {last_day}（{n_days} 个交易日）· 生成于 {today}</div>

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
<p class="hint">卡玛比率 = 年化收益 ÷ |最大回撤|（简化口径，Rf=0）；大于 1 表示一年收益可填平历史最大回撤。此表回答"做哪种策略"，下表回答"参数怎么设"。买入持有为一次性投资，无逐笔交易与滚仓，故胜率/滚仓现金流不适用（—）；其已实现损益按期末市值相对初始资金计算。</p>
<div class="risk">⚠ 风险提示：主方案在低价档可能开出 {min_count}~{max_count} 张，{risk_text}。</div>
</div>

<details class="mobile-hide">
<summary>完整对照与实验记录（点击展开）</summary>
<div class="panel">
<p class="hint">主表按"同类只留一个 + 收益/卡玛最优必留"筛选。以下方案未入选主表，保留作反面证据与调参记录；参数含义见第二列。</p>
<div class="table-wrap">
<table class="compare">
<tr><th>方案 Strategy</th><th>参数 Parameters</th><th class="num">累计收益</th><th class="num">年化</th><th class="num">最大回撤</th><th class="num">卡玛比率</th><th class="num">胜率</th><th class="num">已实现损益</th><th class="num">滚仓现金流</th></tr>
{collapsed_table}
</table>
</div>
{experiment_section}
</div>
</details>

<h2 class="mobile-hide">函数对照<span class="en">Function Comparison · 族内方案</span></h2>
<div class="panel mobile-hide">
<div class="table-wrap">
<table class="compare">
<tr><th>方案 Variant</th>{sens_header}</tr>
{sens_table}
</table>
</div>
<p class="hint">{sens_hint}</p>
</div>

<h2>权益曲线<span class="en">Equity Curve</span></h2>
<div class="panel"><div id="equityChart"></div>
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
<div class="btn-group" id="detailBtns">{detail_buttons}</div>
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

<div class="footer">术语对照见术语表 · 数据基础：三标的期权日行情与合约数据 · 方案来自策略登记</div>
</div>
<script>
{script}
</script>
</body>
</html>
"""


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
    # 同一参数组跨标的的最大收益差——"档位不可套用"的量化证据
    common_keys = set.intersection(*(set(data["symbols"][s]["variants"]) for s in symbols))
    spread = 0.0
    for key in common_keys:
        rs = [data["symbols"][s]["variants"][key]["perf"]["total_return"] for s in symbols]
        spread = max(spread, max(rs) - min(rs))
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
            f"<td class='num up'>{_fmt_pct(p['total_return'])}</td>"
            f"<td class='num'>{_fmt_pct(p['max_drawdown'])}</td>"
            f"<td class='num'>{_fmt_ratio(p.get('calmar_ratio'))}</td>"
            f"<td class='go'><a href='report_{sym}.html'>详情 →</a></td></tr>"
        )

    # 策略族稳健性矩阵
    common_keys = set.intersection(*(set(data["symbols"][s]["variants"]) for s in symbols))
    matrix_rows = []
    for key in sorted(common_keys):
        cells = "".join(
            f"<td class='num {'pos' if data['symbols'][s]['variants'][key]['perf']['total_return'] >= 0 else 'neg'}'>"
            f"{_fmt_pct(data['symbols'][s]['variants'][key]['perf']['total_return'])}</td>"
            for s in symbols
        )
        label = data["symbols"][symbols[0]]["variants"][key]["label"]
        matrix_rows.append(f"<tr><td>{label}</td>{cells}</tr>")
    matrix_head = "".join(f"<th class='num'>{s}</th>" for s in symbols)

    # 关键发现
    findings = []
    worst_dd = max(symbols, key=lambda s: abs(primaries[s]["perf"]["max_drawdown"]))
    all_positive = all(primaries[s]["perf"]["total_return"] > 0 for s in symbols)
    findings.append(
        f"主方案在 <strong>{'全部' if all_positive else '部分'}标的</strong>取得正收益；"
        f"收益最高 <strong>{best_sym} {_fmt_pct(primaries[best_sym]['perf']['total_return'])}</strong>。"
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
        f"回撤最深：{worst_dd} {_fmt_pct(primaries[worst_dd]['perf']['max_drawdown'])}；{dd_text}"
    )
    if common_keys:
        diffs = []
        for key in common_keys:
            rs = [data["symbols"][s]["variants"][key]["perf"]["total_return"] for s in symbols]
            diffs.append((max(rs) - min(rs), rs))
        spread, rs = max(diffs)
        if spread > 0.2:
            findings.append(
                f"同一参数组跨标的收益差达 {_fmt_pct(spread)}（{_fmt_pct(min(rs))} ~ {_fmt_pct(max(rs))}）——"
                "<strong>档位不可跨标的套用</strong>。"
            )
    all_keys = set().union(*(set(data["symbols"][s]["variants"]) for s in symbols))
    extras = all_keys - common_keys
    if extras:
        detail = "；".join(
            f"{sym} {data['symbols'][sym]['variants'][k]['label'].split('（')[0]} "
            f"{_fmt_pct(data['symbols'][sym]['variants'][k]['perf']['total_return'])}"
            for k in sorted(extras)
            for sym in symbols
            if k in data["symbols"][sym]["variants"]
        )
        findings.append(f"<strong>各标的专属调优</strong>：{detail}。")
    findings.append("权益曲线按结算价逐日重估持仓市值（卖方为负），反映浮亏；滑点 0、结算价成交。口径见工程说明。")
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
h1 { font-family:Georgia,"Songti SC","Times New Roman",serif; font-size:48px; line-height:1.16; margin:0 0 20px; font-weight:700; }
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
<title>{len(symbols)} 标的卖沽移仓回测 · 汇总</title>
<style>{css}</style></head><body>
{nav_html}
<div class="wrap">
  <div class="kicker">Short Put Rolling Backtest · Research Summary</div>
  <h1>ETF 期权卖沽移仓 · 多标的回测</h1>
  <div class="deck">现金担保卖出平值认沽，临近到期滚动移仓赚取时间价值。三个标的按各自价格带独立设计档位，参数平原法复核稳健性。</div>
  <div class="meta">{len(symbols)} 个标的 · 共同区间 2022-09 起 · 生成于 {today}</div>

  <div class="kpis">
    <div class="k"><span class="kl">最优方案 · 标的</span><span class="kv">{best_overall_sym}</span><span class="ks">综合分最高 · 收益50%+卡玛50%</span></div>
    <div class="k"><span class="kl">该方案收益率</span><span class="kv up">{_fmt_pct(top['total_return'])}</span><span class="ks">累计收益</span></div>
    <div class="k"><span class="kl">该方案卡玛</span><span class="kv">{_fmt_ratio(top['calmar_ratio'])}</span><span class="ks">收益 / 最大回撤</span></div>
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
      <thead><tr><th>#</th><th>标的</th><th>主方案</th><th class="num">累计收益</th><th class="num">最大回撤</th><th class="num">卡玛</th><th class="go">详情</th></tr></thead>
      <tbody>{symbol_rows}</tbody>
    </table>
  </section>

  <section class="section mobile-hide" id="matrix">
    <h2>稳健性矩阵</h2>
    <p class="hint">同一参数组在各标的上的收益——检验"哪个策略族普适"</p>
    <table>
      <thead><tr><th>参数组</th>{matrix_head}</tr></thead>
      <tbody>{''.join(matrix_rows)}</tbody>
    </table>
  </section>

  <div class="toc"><a href="#findings">核心发现</a><a href="#overview">标的概览</a><a href="#matrix">稳健性矩阵</a>
    <a href="report_fit.html">拟合 · 函数定义与选择 →</a></div>
  <div class="src">数据基础：三标的期权日行情与合约数据 · 口径：现金担保卖沽，详见工程说明 · 生成于 {today}</div>
</div>
</body></html>
"""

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
        html = build_html(symbol)
        out = OUTPUT_PATH.with_name(f"report_{symbol}.html")
        out.write_text(html, encoding="utf-8")
        # 抽取内联 JS 供 node --check 校验
        start, end = html.rfind("<script>"), html.rfind("</script>")
        if start != -1 and end != -1:
            check_path = out.parent / f"_check_{symbol}.js"
            check_path.write_text(html[start + len("<script>") : end], encoding="utf-8")
        print(f"HTML 报告已生成: {out}")

    # 卖沽总览页（无内联 JS）；跨策略总览由 generate_home.py 产出 report.html
    overview_path = OUTPUT_PATH.with_name("report_shortput.html")
    overview_path.write_text(build_overview_html("summary"), encoding="utf-8")
    print(f"HTML 报告已生成: {overview_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
