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

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report_data.json"
OUTPUT_PATH = PROJECT_ROOT / "outputs" / "backtest" / "report.html"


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
    for idx, t in enumerate(trades):
        entry, exit_ = t["entry_date"], t["exit_date"]
        pnl = float(t.get("pnl") or 0.0)
        target = str(t.get("roll_target", ""))
        is_final = target == "FINAL CLOSE"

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


def _build_trade_rows(trades: list[dict], variant: str) -> str:
    """按日期生成移仓明细行（每日期一行）。"""
    rows: list[str] = []
    for e in _build_daily_events(trades):
        net = float(e["net_cf"])
        period = float(e.get("period_pnl") or 0.0)
        cum = float(e["cum_pnl"])
        closed_cell = (
            f"{e['closed']}<br><span class='sub'>到期 {e['closed_mat']}</span>"
            if e["closed"] != "—" else "—"
        )
        opened_cell = (
            f"{e['opened']}<br><span class='sub'>到期 {e['opened_mat']}</span>"
            if e["opened"] != "—" else "—"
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
            f"<td class='num {_sign_class(net)}'>{_fmt_money(net)}</td>"
            f"<td class='num {_sign_class(period)}'>{_fmt_money(period)}</td>"
            f"<td class='num {_sign_class(cum)}'>{_fmt_money(cum)}</td>"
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


def build_nav(active: str, symbols: list[str], style: str = "float") -> str:
    """生成页面导航：各标的 + 组合 + 汇总。

    style="float"：详情页右下角浮动胶囊（不占正文空间）
    style="cover"：封面页内的横向导航条
    """
    items = [(s, f"report_{s}.html") for s in symbols]
    items += [
        ("组合", "report_portfolio.html"),
        ("多策略", "report_multileg.html"),
        ("汇总", "report.html"),
    ]
    links = "".join(
        f'<a class="nav-item{" active" if label == active else ""}" href="{href}">{label}</a>'
        for label, href in items
    )
    return f'<nav class="topnav nav-{style}">{links}</nav>'


def build_html(symbol: str) -> str:
    """生成单个标的的完整 HTML。"""
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if symbol == "组合":
        if "portfolio" not in data:
            raise ValueError("数据中无 portfolio 段，请先运行 scripts/build_portfolio_data.py")
        s = data["portfolio"]
        nav_label = "组合"
    elif symbol in data["symbols"]:
        s = data["symbols"][symbol]
        nav_label = symbol
    else:
        raise ValueError(f"数据中无标的 {symbol}，可用: {list(data['symbols'])}")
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

    def reason(key: str) -> str:
        tags = []
        if key == primary_key:
            tags.append("主方案 · Calmar 最高")
        if key == calmar_key and key != primary_key:
            tags.append("Calmar 最高")
        if key == return_key:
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
    # 实验基于 159915 运行，未在其他标的/组合上重跑——避免张冠李戴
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
    experiment_notes = "<ul class='note'>" + "\n".join(
        f"<li>{d}</li>" for d in experiment_details
    ) + "</ul>" if experiment_details else (
        "<p class='hint'>探索性实验基于 159915 运行，未在本标的/组合上重跑。"
        "方法可复用，见 <code>scripts/experiments/strategy_experiments.py</code>。</p>"
    )

    # 参数敏感：矩阵表，行=方案，列=价格区间，单元格=该区间参数值
    # 区间边界取所有 band upper 的并集（去掉 999 哨兵，最后一列为 ≥最大 upper）
    uppers: set[float] = set()
    for v in variants.values():
        for b in v.get("params", {}).get(f"strategy.{v['family']}.bands", []):
            if b["upper"] < 999:
                uppers.add(b["upper"])
    upper_list = sorted(uppers)
    edges: list[tuple[float, float]] = [(0.0, upper_list[0])]
    for lo, hi in itertools.pairwise(upper_list):
        edges.append((lo, hi))
    edges.append((upper_list[-1], 999.0))

    sens_rows: list[str] = []
    for key, v in variants.items():
        cells, unit = _param_cells(v, edges)
        if unit == "static":
            # 固定比例不分区间，不属于分档矩阵，已在折叠区展示参数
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
            values = equity["values"]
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
    # 回撤对比的自然表述：避免"0.1倍（即1/10）"这类重复拗口的说法
    if dd_ratio < 1:
        dd_fraction = max(1, round(1 / dd_ratio))
        dd_sentence = (
            f"本方案最大回撤仅约为其 <strong>1/{dd_fraction}</strong>"
            f"（{_fmt_pct(perf_main['max_drawdown'])} vs {_fmt_pct(bh_perf['max_drawdown'])}）"
        )
    else:
        dd_sentence = (
            f"本方案最大回撤约为其 <strong>{dd_ratio:.1f} 倍</strong>"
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
    is_portfolio = symbol == "组合"
    page_title = "多标的组合卖沽移仓回测报告" if is_portfolio else f"{symbol} ETF 卖沽移仓回测报告"
    idea_text = (
        "多标的共享同一资金池、先到先得：总担保 ≤ 组合权益 80%、单标的 ≤ 30%。"
        "各标的按自己的绝对价格档位卖沽并滚动移仓。"
        if is_portfolio else
        "本报告回测现金担保卖出看跌期权并滚动移仓——卖出平值沽收取权利金，"
        "临近到期买回旧仓、卖出下月新仓，循环赚取时间价值。"
    )
    # 主方案的机制描述按族动态生成——不可假设所有标的都是"动态保证金率"
    _family = primary["family"]
    if _family == "dynamic_floor":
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
        f"组合主方案「{primary['label']}」共享资金池下累计收益 "
        f"<strong>{_fmt_pct(perf_main['total_return'])}</strong>{ret_note}、"
        f"最大回撤 {_fmt_pct(perf_main['max_drawdown'])}、卡玛比率 "
        f"<strong>{_fmt_ratio(perf_main.get('calmar_ratio'))}</strong>{calmar_note}。"
        if is_portfolio else
        f"主方案「{primary['label']}」{mechanism}（按「收益达全组最高 70% 以上、再取卡玛最优」规则选取）；累计收益 "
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
    legend: {{ data: {json.dumps(legend, ensure_ascii=False)}, top: 0 }},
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
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{symbol} 卖沽移仓回测报告</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; padding: 0; font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; background: #f5f6f8; color: #1f2937; }}
.container {{ max-width: 1180px; margin: 0 auto; padding: 32px 24px 60px; }}
.nav-float {{ position: fixed; right: 24px; bottom: 24px; z-index: 999; display: flex; flex-direction: column; gap: 4px; padding: 8px; background: rgba(255,255,255,.94); border: 1px solid #e5e7eb; border-radius: 14px; box-shadow: 0 6px 24px rgba(0,0,0,.12); backdrop-filter: blur(8px); }}
.nav-item {{ display: inline-block; padding: 7px 15px; border-radius: 8px; background: transparent; border: 1px solid transparent; color: #4b5563; text-decoration: none; font-size: 13px; font-weight: 500; text-align: center; white-space: nowrap; }}
.nav-item:hover {{ background: #f3f4f6; color: #185FA5; }}
.nav-item.active {{ background: #185FA5; color: #fff; font-weight: 600; }}
h1 {{ font-size: 26px; font-weight: 600; margin: 0 0 8px; }}
h2 {{ font-size: 18px; font-weight: 600; margin: 32px 0 14px; padding-bottom: 8px; border-bottom: 2px solid #e5e7eb; }}
h2 .en {{ font-size: 13px; font-weight: 400; color: #9ca3af; margin-left: 8px; }}
.subtitle {{ color: #6b7280; font-size: 13px; margin-bottom: 24px; }}
.tldr {{ background: #fff; border-left: 4px solid #c0392b; border-radius: 6px; padding: 18px 22px; margin-bottom: 24px; box-shadow: 0 1px 3px rgba(0,0,0,.06); }}
.tldr p {{ margin: 6px 0; font-size: 14px; line-height: 1.7; }}
.cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 14px; margin-bottom: 24px; }}
.card {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 16px; box-shadow: 0 1px 2px rgba(0,0,0,.04); }}
.card .label {{ font-size: 12px; color: #6b7280; margin-bottom: 8px; }}
.card .value {{ font-size: 22px; font-weight: 600; }}
.card .value.up {{ color: #c0392b; }}
.card .value.down {{ color: #16855a; }}
.panel {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 18px; margin-bottom: 20px; }}
.hint {{ font-size: 12px; color: #6b7280; margin: 10px 0 0; }}
.risk {{ background: #fff8e6; border-left: 3px solid #d68910; padding: 10px 14px; font-size: 13px; line-height: 1.7; margin-top: 12px; }}
#equityChart {{ width: 100%; height: 380px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; background: #fff; }}
th {{ background: #f3f4f6; padding: 9px 8px; text-align: left; font-weight: 600; border-bottom: 2px solid #e5e7eb; white-space: nowrap; }}
th.num {{ text-align: right; }}
td {{ padding: 7px 8px; border-bottom: 1px solid #f0f1f3; white-space: nowrap; }}
tr:hover td {{ background: #fafafa; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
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
.btn-group {{ display: inline-flex; flex-wrap: wrap; gap: 4px; margin-bottom: 14px; padding: 4px; background: #eef0f3; border-radius: 10px; }}
.btn {{ display: inline-flex; align-items: center; gap: 6px; padding: 7px 14px; font-size: 12.5px; font-weight: 500; border: 1px solid transparent; border-radius: 7px; background: transparent; color: #6b7280; cursor: pointer; transition: background .15s, color .15s, box-shadow .15s; }}
.btn:hover {{ background: #fff; color: #374151; }}
.btn.active {{ background: #fff; color: #185FA5; border-color: #e5e7eb; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
.btn .dot {{ width: 7px; height: 7px; border-radius: 50%; background: #cbd5e1; }}
.btn.active .dot {{ background: #185FA5; }}
details > summary {{ cursor: pointer; font-weight: 600; font-size: 16px; padding: 10px 0; }}
.note {{ font-size: 13px; color: #4b5563; line-height: 1.8; }}
.note li {{ margin-bottom: 6px; }}
.footer {{ margin-top: 30px; font-size: 12px; color: #9ca3af; text-align: center; }}
</style>
</head>
<body>
<div class="container">
{nav}
<h1>{page_title}</h1>
<div class="subtitle">Short Put Rolling Backtest · 初始资金 ¥1,000,000 · {first_day} ~ {last_day}（{n_days} 个交易日）· 生成于 {today}</div>

<h2>回测结论<span class="en">Backtest Conclusion</span></h2>
<div class="tldr">
<p><strong>整体思路</strong>：{idea_text}</p>
<p>{optimal_text}</p>
<p>{'标的等权' if is_portfolio else 'ETF '}买入持有收益 {_fmt_pct(bh_perf['total_return'])}、最大回撤 {_fmt_pct(bh_perf['max_drawdown'])}；{dd_sentence}，收益约为其 {ret_ratio:.1f} 倍。</p>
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

<details>
<summary>完整对照与实验记录（点击展开）</summary>
<div class="panel">
<p class="hint">主表按"同类只留一个 + 收益/卡玛最优必留"筛选。以下方案未入选主表，保留作反面证据与调参记录；参数含义见第二列。</p>
<div class="table-wrap">
<table class="compare">
<tr><th>方案 Strategy</th><th>参数 Parameters</th><th class="num">累计收益</th><th class="num">年化</th><th class="num">最大回撤</th><th class="num">卡玛比率</th><th class="num">胜率</th><th class="num">已实现损益</th><th class="num">滚仓现金流</th></tr>
{collapsed_table}
</table>
</div>
<p class="hint" style="margin-top:14px;"><strong>实验机制说明</strong>（上表"实验·"行的参数列仅列简短标识，机制如下；完整设计与踩坑见 <code>research/experiments/2026-11-28_filters.md</code>）：</p>
{experiment_notes}
<p class="hint">{'' if symbol == "159915" else '以下实验基于 159915，不代表本标的实测。'}实验方法可复用，见 <code>scripts/experiments/strategy_experiments.py</code>。</p>
</div>
</details>

<h2>参数敏感<span class="en">Parameter Sensitivity · 价格区间设置</span></h2>
<div class="panel">
<div class="table-wrap">
<table class="compare">
<tr><th>方案 Variant</th>{sens_header}</tr>
{sens_table}
</table>
</div>
<p class="hint">单元格为该价格区间内的参数值（动态保证金率为占用比例 %，倒金字塔分档为保底张数）；固定比例不分区间。★ 为主方案，调参说明见 <code>config/strategy_registry.yaml</code>。</p>
</div>

<h2>权益曲线<span class="en">Equity Curve</span></h2>
<div class="panel"><div id="equityChart"></div>
<p class="hint">权益 = 可用现金 + 冻结担保，持仓期间不反映期权浮动盈亏。首日开仓权利金即时入账，故曲线起点高于初始资金；累计收益仍以初始资金为基准。</p></div>

<h2>策略规则<span class="en">Strategy Rules</span></h2>
<div class="panel">
<ul class="note">
<li>开仓 Entry：严格平值 ATM（|K−S| 最小，等距取虚值 OTM）</li>
<li>担保 Collateral：券商上浮 20% 的交易所保证金；张数下限按比例/价格查表，80% 保证金为硬顶</li>
<li>移仓 Roll Out：到期前 5 个交易日；目标月下月，标准合约优先</li>
<li>分红 Dividend：持仓期不因分红移仓</li>
<li>止损 Stop loss：无（纯日历 Pure calendar）</li>
<li>成本 Cost：¥2/张/边，滑点 0（结算价成交假设）</li>
{'' if not is_portfolio else '<li>组合 Portfolio：共享现金池、先到先得；总担保 ≤ 组合权益 80%，单标的 ≤ 30%</li>'}
</ul>
</div>

<details>
<summary>逐日移仓明细 Daily Roll Events（点击展开）</summary>
<div class="btn-group" id="detailBtns">{detail_buttons}</div>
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
<tbody>{detail_rows}</tbody>
</table>
</div>
</details>

<h2>方法边界<span class="en">Limitations</span></h2>
<div class="panel">
<ul class="note">
<li>首日（{first_day}）按严格平值开仓；末日（{last_day}）强制平仓（非策略移仓）。</li>
<li>成交价用结算价代理，无盘口买卖价；滑点设为 0，需按券商实际费率调整。</li>
<li>权益曲线在持仓期间不反映期权浮动盈亏。</li>
<li>原始数据不入库，复现需 data/ 下 CSV；方案与参数见 config/strategy_registry.yaml。</li>
</ul>
</div>

<div class="footer">术语对照见 docs/glossary.md · 数据与方案来自 report_data.json + strategy_registry.yaml</div>
</div>
<script>
{script}
</script>
</body>
</html>
"""


def _sparkline(values: list[float], width: int = 260, height: int = 56) -> str:
    """内联 SVG 迷你曲线（不依赖 JS，汇总页保持轻量）。"""
    if not values:
        return ""
    lo, hi = min(values), max(values)
    span = hi - lo or 1.0
    step = width / max(1, len(values) - 1)
    pts = " ".join(
        f"{i * step:.1f},{height - 4 - (v - lo) / span * (height - 8):.1f}"
        for i, v in enumerate(values)
    )
    color = "#c0392b" if values[-1] >= values[0] else "#16855a"
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'preserveAspectRatio="none"><polyline fill="none" stroke="{color}" '
        f'stroke-width="1.6" points="{pts}"/></svg>'
    )


def build_overview_html(kind: str) -> str:
    """生成封面式汇总页：分组顶栏 + 主视觉 KPI + 标的名片 + 目录锚点。"""
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    symbols = list(data["symbols"])
    pf = data.get("portfolio", {})
    pf_perf = pf["variants"][pf["primary"]]["perf"] if pf else None
    primaries = {
        sym: data["symbols"][sym]["variants"][data["symbols"][sym]["primary"]]
        for sym in symbols
    }
    today = str(date.today())
    rets = [primaries[s]["perf"]["total_return"] for s in symbols]
    avg_ret = sum(rets) / len(rets)
    best_sym = max(symbols, key=lambda s: primaries[s]["perf"]["total_return"])
    rank_by_ret = sorted(symbols, key=lambda s: primaries[s]["perf"]["total_return"], reverse=True)

    # ── 分组顶栏（仅汇总页使用，详情页仍是右下浮动导航）
    sym_links = "".join(
        f'<a class="nav-link" href="report_{s}.html">{s}</a>' for s in symbols
    )
    view_links = (
        '<a class="nav-link" href="report_portfolio.html">组合</a>'
        '<a class="nav-link" href="report_multileg.html">多策略</a>'
        '<a class="nav-link active" href="report.html">汇总</a>'
    )
    nav_html = f"""
<nav class="topbar"><div class="topbar-inner">
  <a class="brand" href="report.html"><span class="brand-mark">OP</span> ETF 期权回测 <span class="brand-sub">/ Research</span></a>
  <div class="nav-groups">
    <span class="nav-group"><span class="group-label">标的</span>{sym_links}</span>
    <span class="nav-sep"></span>
    <span class="nav-group"><span class="group-label">视图</span>{view_links}</span>
  </div>
</div></nav>"""

    # ── 标的名片：排名徽章 + 收益刻度条 + sparkline
    cards = []
    max_abs = max(abs(r) for r in rets) or 1.0
    for sym in symbols:
        p = primaries[sym]["perf"]
        eq = data["symbols"][sym]["equity"]
        dates, vals = eq["dates"], eq["values"]
        if pf.get("equity", {}).get("dates"):
            d0, d1 = pf["equity"]["dates"][0], pf["equity"]["dates"][-1]
            pairs = [v for d, v in zip(dates, vals, strict=False) if d0 <= d <= d1]
        else:
            pairs = vals
        rank = rank_by_ret.index(sym) + 1
        bar = abs(p["total_return"]) / max_abs * 100
        bar_cls = "bar-up" if p["total_return"] >= 0 else "bar-down"
        cards.append(f"""
        <a class="sym-card" href="report_{sym}.html">
          <div class="sym-top">
            <span class="rank-badge">#{rank}</span>
            <span class="sym-code">{sym}</span>
            <span class="sym-arrow">↗</span>
          </div>
          <div class="sym-label">{primaries[sym]['label']}</div>
          <div class="sym-spark">{_sparkline(pairs)}</div>
          <div class="ret-bar"><span class="{bar_cls}" style="width:{bar:.1f}%"></span></div>
          <div class="sym-metrics">
            <div><span class="m-label">累计收益</span><span class="m-val up">{_fmt_pct(p['total_return'])}</span></div>
            <div><span class="m-label">最大回撤</span><span class="m-val">{_fmt_pct(p['max_drawdown'])}</span></div>
            <div><span class="m-label">卡玛</span><span class="m-val">{_fmt_ratio(p.get('calmar_ratio'))}</span></div>
          </div>
        </a>""")

    # ── 策略族稳健性矩阵
    common_keys = set.intersection(*(set(data["symbols"][s]["variants"]) for s in symbols))
    matrix_rows = []
    for key in sorted(common_keys):
        cells = "".join(
            f"<td class='num {'pos' if data['symbols'][s]['variants'][key]['perf']['total_return'] >= 0 else 'neg'}'>"
            f"{_fmt_pct(data['symbols'][s]['variants'][key]['perf']['total_return'])}</td>"
            for s in symbols
        )
        label = data["symbols"][symbols[0]]["variants"][key]["label"].replace(f"[{symbols[0]}] ", "")
        matrix_rows.append(f"<tr><td>{label}</td>{cells}</tr>")
    matrix_head = "".join(f"<th class='num'>{s}</th>" for s in symbols)

    # ── 关键发现（卡片化，无 li 包装）
    findings = []
    worst_dd = max(symbols, key=lambda s: abs(primaries[s]["perf"]["max_drawdown"]))
    all_positive = all(primaries[s]["perf"]["total_return"] > 0 for s in symbols)
    findings.append(
        f"主方案在 <strong>{'全部' if all_positive else '部分'}标的</strong>取得正收益；"
        f"收益最高 <strong>{best_sym} {_fmt_pct(primaries[best_sym]['perf']['total_return'])}</strong>。"
    )
    findings.append(
        f"回撤最深：{worst_dd} {_fmt_pct(primaries[worst_dd]['perf']['max_drawdown'])}；"
        "各标的回撤均显著低于同期买入持有。"
    )
    if pf_perf:
        findings.append(
            f"组合共享池回撤 {_fmt_pct(pf_perf['max_drawdown'])}、卡玛 {_fmt_ratio(pf_perf.get('calmar_ratio'))}；"
            "资金竞争下回撤深于单标的，是真实实盘的代价。"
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
    findings.append("权益曲线持仓期间不反映浮亏；滑点 0、结算价成交。口径见 docs/engineering_notes.md。")
    findings_html = "".join(
        f'<div class="finding"><span class="fnum">{i:02d}</span><span>{t}</span></div>'
        for i, t in enumerate(findings, 1)
    )

    combo_html = ""
    if pf_perf:
        combo_html = f"""
<section class="section" id="portfolio">
  <div class="sec-head"><span class="sec-num">02</span><div><h2>组合表现 · 共享资金池</h2>
    <p class="hint">总担保 ≤ 组合权益 80%，单标的 ≤ 30%，先到先得</p></div></div>
  <div class="combo">
    <div class="combo-item"><div class="combo-label">累计收益</div><div class="combo-num">{_fmt_pct(pf_perf['total_return'])}</div></div>
    <div class="combo-item"><div class="combo-label">最大回撤</div><div class="combo-num">{_fmt_pct(pf_perf['max_drawdown'])}</div></div>
    <div class="combo-item"><div class="combo-label">卡玛比率</div><div class="combo-num">{_fmt_ratio(pf_perf.get('calmar_ratio'))}</div></div>
    <div class="combo-item combo-note"><div class="combo-label">口径</div>
      <div>成员标的共享现金池，反映真实资金竞争。<a href="report_portfolio.html">查看组合详情 →</a></div></div>
  </div>
</section>"""

    css = """
* { box-sizing:border-box; }
body { margin:0; padding:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif; background:#f4f6f9; color:#1f2937; }
.topbar { position:sticky; top:0; z-index:100; background:rgba(18,32,50,.97); backdrop-filter:blur(10px); border-bottom:1px solid rgba(255,255,255,.08); }
.topbar-inner { max-width:1180px; margin:0 auto; padding:0 24px; height:56px; display:flex; align-items:center; justify-content:space-between; gap:24px; }
.brand { color:#fff; text-decoration:none; font-size:14px; font-weight:600; white-space:nowrap; }
.brand-mark { display:inline-block; width:26px; height:26px; line-height:26px; text-align:center; background:#c0392b; border-radius:6px; font-size:11px; margin-right:8px; }
.brand-sub { color:#7f97b2; font-weight:400; font-size:12px; }
.nav-groups { display:flex; align-items:center; gap:14px; flex-wrap:wrap; }
.nav-group { display:flex; align-items:center; gap:4px; }
.group-label { font-size:10px; color:#6f86a1; letter-spacing:1px; margin-right:4px; }
.nav-link { color:#c3d2e2; text-decoration:none; font-size:12px; padding:6px 10px; border-radius:6px; }
.nav-link:hover { background:rgba(255,255,255,.08); color:#fff; }
.nav-link.active { background:#fff; color:#16243a; font-weight:600; }
.nav-sep { width:1px; height:18px; background:rgba(255,255,255,.15); }
.hero { background:linear-gradient(130deg,#142238 0%,#213b59 55%,#2d5578 100%); color:#fff; padding:54px 24px 122px; position:relative; overflow:hidden; }
.hero:before { content:""; position:absolute; right:-120px; top:-140px; width:460px; height:460px; border:1px solid rgba(255,255,255,.07); border-radius:50%; }
.hero:after { content:""; position:absolute; right:40px; bottom:-180px; width:340px; height:340px; border:1px solid rgba(255,255,255,.05); border-radius:50%; }
.hero-inner { max-width:1180px; margin:0 auto; position:relative; z-index:1; }
.eyebrow { font-size:11px; letter-spacing:3px; color:#8fb2d4; margin-bottom:16px; }
h1 { font-size:40px; font-weight:600; margin:0 0 14px; letter-spacing:1px; }
.lede { font-size:15px; color:#c4d5e6; line-height:1.85; max-width:700px; }
.meta { margin-top:26px; display:flex; gap:9px; flex-wrap:wrap; }
.chip { padding:6px 14px; border:1px solid rgba(255,255,255,.22); border-radius:20px; font-size:11px; color:#d6e4f2; background:rgba(255,255,255,.04); }
.wrap { max-width:1180px; margin:-88px auto 0; padding:0 24px 60px; position:relative; z-index:2; }
.kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(195px,1fr)); gap:14px; }
.kpi { background:#fff; border-radius:12px; padding:20px 22px; box-shadow:0 10px 30px rgba(16,35,58,.12); border-top:3px solid #c0392b; position:relative; overflow:hidden; }
.kpi:nth-child(2) { border-top-color:#2d5578; } .kpi:nth-child(3) { border-top-color:#16855a; } .kpi:nth-child(4) { border-top-color:#d4a017; }
.kpi .label { font-size:12px; color:#6b7280; margin-bottom:10px; }
.kpi .value { font-size:30px; font-weight:600; line-height:1.1; letter-spacing:-.5px; }
.kpi .sub { font-size:11px; color:#9ca3af; margin-top:8px; }
.up,.pos { color:#c0392b; } .neg { color:#16855a; }
.section { margin-top:44px; scroll-margin-top:72px; }
.sec-head { display:flex; gap:14px; align-items:flex-start; margin-bottom:18px; }
.sec-num { font-size:13px; font-weight:600; color:#c0392b; background:#fdecea; padding:5px 10px; border-radius:6px; margin-top:3px; }
.section h2 { font-size:20px; font-weight:600; margin:0 0 5px; color:#16243a; }
.section .hint { font-size:12px; color:#8b95a3; margin:0; }
.sym-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:16px; }
.sym-card { display:block; background:#fff; border:1px solid #e2e7ed; border-radius:12px; padding:19px 20px 16px; text-decoration:none; color:inherit; box-shadow:0 2px 8px rgba(0,0,0,.03); transition:transform .18s,box-shadow .18s,border-color .18s; }
.sym-card:hover { transform:translateY(-4px); box-shadow:0 12px 28px rgba(16,35,58,.13); border-color:#b9c9db; }
.sym-top { display:flex; align-items:center; gap:9px; margin-bottom:4px; }
.rank-badge { font-size:10px; font-weight:600; color:#c0392b; background:#fdecea; padding:2px 7px; border-radius:10px; }
.sym-code { font-size:20px; font-weight:600; color:#16243a; }
.sym-arrow { margin-left:auto; color:#b6c2d0; font-size:16px; }
.sym-card:hover .sym-arrow { color:#c0392b; }
.sym-label { font-size:11px; color:#9ca3af; margin-bottom:10px; }
.sym-spark { margin:4px 0 10px; }
.ret-bar { height:4px; background:#f0f2f5; border-radius:2px; overflow:hidden; margin-bottom:14px; }
.ret-bar span { display:block; height:100%; border-radius:2px; }
.bar-up { background:#c0392b; } .bar-down { background:#16855a; }
.sym-metrics { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; border-top:1px solid #eef0f3; padding-top:12px; }
.sym-metrics div { display:flex; flex-direction:column; gap:4px; }
.m-label { font-size:11px; color:#9ca3af; } .m-val { font-size:15px; font-weight:600; }
.panel { background:#fff; border:1px solid #e2e7ed; border-radius:12px; padding:22px; box-shadow:0 2px 8px rgba(0,0,0,.03); }
table { width:100%; border-collapse:collapse; font-size:13px; }
th,td { border:1px solid #e8ebef; padding:9px 11px; text-align:left; }
th { background:#f6f8fa; font-weight:600; color:#374151; }
td.num,th.num { text-align:right; font-variant-numeric:tabular-nums; }
tbody tr:hover { background:#fafbfc; }
.combo { background:linear-gradient(120deg,#1d3552,#2c5579); color:#fff; border-radius:12px; padding:24px 26px; display:grid; grid-template-columns:repeat(3,1fr) 1.6fr; gap:20px; align-items:center; box-shadow:0 8px 24px rgba(16,35,58,.16); }
.combo-item { border-right:1px solid rgba(255,255,255,.14); }
.combo-item:last-child { border-right:none; }
.combo-label { font-size:11px; color:#a9c2dc; margin-bottom:8px; }
.combo-num { font-size:30px; font-weight:600; }
.combo-note { font-size:12px; line-height:1.7; color:#dae6f2; }
.combo a { color:#fff; text-decoration:underline; text-underline-offset:3px; }
.finding { display:flex; gap:14px; align-items:flex-start; padding:11px 0; border-bottom:1px dashed #e8ebef; font-size:13px; line-height:1.8; color:#4b5563; }
.finding:last-child { border-bottom:none; }
.fnum { font-size:12px; font-weight:600; color:#c0392b; background:#fdecea; min-width:28px; height:28px; line-height:28px; text-align:center; border-radius:6px; flex-shrink:0; }
.toc { position:fixed; right:22px; top:50%; transform:translateY(-50%); z-index:90; background:rgba(255,255,255,.94); border:1px solid #e2e7ed; border-radius:10px; padding:10px 8px; box-shadow:0 4px 18px rgba(16,35,58,.10); }
.toc a { display:block; padding:6px 10px; font-size:11px; color:#6b7280; text-decoration:none; border-radius:6px; white-space:nowrap; }
.toc a:hover { background:#f3f5f8; color:#c0392b; }
.footer { margin-top:40px; padding-top:18px; border-top:1px solid #e2e7ed; text-align:center; font-size:11px; color:#9ca3af; line-height:1.9; }
@media (max-width:1000px) { .toc { display:none; } .combo { grid-template-columns:repeat(2,1fr); } .brand-sub { display:none; } }
@media (max-width:640px) { .nav-groups { gap:6px; } .group-label,.nav-sep { display:none; } .combo { grid-template-columns:1fr; } .combo-item { border-right:none; border-bottom:1px solid rgba(255,255,255,.14); } }
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{len(symbols)} 标的卖沽移仓回测 · 汇总</title>
<style>{css}</style></head><body>
{nav_html}
<div class="hero"><div class="hero-inner">
  <div class="eyebrow">Short Put Rolling Backtest · Research Summary</div>
  <h1>ETF 期权卖沽移仓 · 多标的回测</h1>
  <div class="lede">现金担保卖出平值认沽，临近到期滚动移仓赚取时间价值。三标的按各自价格带独立设计档位，并在共享资金池下检验资金竞争的真实表现。</div>
  <div class="meta">
    <span class="chip">{len(symbols)} 个标的</span>
    <span class="chip">共同区间 2022-09 起</span>
    <span class="chip">共享资金池 · 双约束</span>
    <span class="chip">生成于 {today}</span>
  </div>
</div></div>
<div class="wrap">
  <div class="kpis">
    <div class="kpi"><div class="label">覆盖标的</div><div class="value">{len(symbols)}</div><div class="sub">各自独立档位</div></div>
    <div class="kpi"><div class="label">主方案平均收益</div><div class="value up">{_fmt_pct(avg_ret)}</div><div class="sub">收益门槛 + 卡玛规则</div></div>
    <div class="kpi"><div class="label">收益最优标的</div><div class="value">{best_sym}</div><div class="sub">{_fmt_pct(primaries[best_sym]['perf']['total_return'])}</div></div>
    <div class="kpi"><div class="label">组合卡玛</div><div class="value">{_fmt_ratio(pf_perf.get('calmar_ratio')) if pf_perf else '—'}</div><div class="sub">共享池真实结果</div></div>
  </div>

  <section class="section" id="overview">
    <div class="sec-head"><span class="sec-num">01</span><div><h2>标的概览</h2>
      <p class="hint">点击卡片进入完整详情页（回测结论 / 风险收益 / 参数敏感 / 逐日明细）</p></div></div>
    <div class="sym-grid">{''.join(cards)}</div>
  </section>

  {combo_html}

  <section class="section" id="matrix">
    <div class="sec-head"><span class="sec-num">03</span><div><h2>策略族稳健性矩阵</h2>
      <p class="hint">同一参数组在各标的上的收益——检验"哪个策略族普适"</p></div></div>
    <div class="panel"><table>
      <thead><tr><th>参数组</th>{matrix_head}</tr></thead>
      <tbody>{''.join(matrix_rows)}</tbody>
    </table></div>
  </section>

  <section class="section" id="findings">
    <div class="sec-head"><span class="sec-num">04</span><div><h2>关键发现</h2>
      <p class="hint">从回测数据中自动提炼的核心结论</p></div></div>
    <div class="panel">{findings_html}</div>
  </section>

  <div class="footer">术语对照见 docs/glossary.md · 口径见 docs/engineering_notes.md · 方案见 config/strategy_registry.yaml<br>
  数据来源 report_data.json + multileg_data.json · 生成于 {today}</div>
</div>
<aside class="toc">
  <a href="#overview">标的概览</a>
  <a href="#portfolio">组合表现</a>
  <a href="#matrix">稳健性矩阵</a>
  <a href="#findings">关键发现</a>
</aside>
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

    # 组合页：与单标的同一布局（含内联 JS，需校验）
    if "portfolio" in data:
        html = build_html("组合")
        pf_path = OUTPUT_PATH.with_name("report_portfolio.html")
        pf_path.write_text(html, encoding="utf-8")
        start, end = html.rfind("<script>"), html.rfind("</script>")
        if start != -1 and end != -1:
            (pf_path.parent / "_check_组合.js").write_text(
                html[start + len("<script>") : end], encoding="utf-8"
            )
        print(f"HTML 报告已生成: {pf_path}")

    # 汇总页（无内联 JS）
    OUTPUT_PATH.write_text(build_overview_html("summary"), encoding="utf-8")
    print(f"HTML 报告已生成: {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
