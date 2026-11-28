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


def build_nav(active: str, symbols: list[str]) -> str:
    """生成页面顶部导航：各标的 + 组合 + 汇总。"""
    items = [(s, f"report_{s}.html") for s in symbols]
    items += [("组合", "report_portfolio.html"), ("汇总", "report.html")]
    links = "".join(
        f'<a class="nav-item{" active" if label == active else ""}" href="{href}">{label}</a>'
        for label, href in items
    )
    return f'<nav class="topnav">{links}</nav>'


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
        f"综合表现最优的方案「{primary['label']}」{mechanism}；累计收益 "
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
.topnav {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 24px; padding-bottom: 14px; border-bottom: 1px solid #e5e7eb; }}
.nav-item {{ display: inline-block; padding: 7px 15px; border-radius: 6px; background: #fff; border: 1px solid #e5e7eb; color: #4b5563; text-decoration: none; font-size: 13px; font-weight: 500; }}
.nav-item:hover {{ border-color: #185FA5; color: #185FA5; }}
.nav-item.active {{ background: #185FA5; border-color: #185FA5; color: #fff; }}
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
    """生成汇总页或组合详情页：数据驱动、标的数不硬编码。"""
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    symbols = list(data["symbols"])
    nav = build_nav("汇总" if kind == "summary" else "组合", symbols)
    today = str(date.today())
    pf = data.get("portfolio", {})
    css = """
body { margin:0; padding:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif; background:#f5f6f8; color:#1f2937; }
.container { max-width:1180px; margin:0 auto; padding:32px 24px 60px; }
.topnav { display:flex; gap:8px; flex-wrap:wrap; margin-bottom:24px; padding-bottom:14px; border-bottom:1px solid #e5e7eb; }
.nav-item { display:inline-block; padding:7px 15px; border-radius:6px; background:#fff; border:1px solid #e5e7eb; color:#4b5563; text-decoration:none; font-size:13px; font-weight:500; }
.nav-item:hover { border-color:#185FA5; color:#185FA5; }
.nav-item.active { background:#185FA5; border-color:#185FA5; color:#fff; }
h1 { font-size:26px; font-weight:600; margin:0 0 8px; }
h2 { font-size:18px; font-weight:600; margin:32px 0 14px; padding-bottom:8px; border-bottom:2px solid #e5e7eb; }
.subtitle { color:#6b7280; font-size:13px; margin-bottom:24px; }
.panel { background:#fff; border:1px solid #e5e7eb; border-radius:8px; padding:18px; margin-bottom:20px; }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:14px; margin-bottom:24px; }
.card { background:#fff; border:1px solid #e5e7eb; border-radius:8px; padding:16px; }
.card .label { font-size:12px; color:#6b7280; margin-bottom:8px; }
.card .value { font-size:22px; font-weight:600; }
.up { color:#c0392b; } .down { color:#16855a; }
table { width:100%; border-collapse:collapse; background:#fff; font-size:13px; }
th,td { border:1px solid #e5e7eb; padding:9px 11px; text-align:left; }
th { background:#f3f4f6; font-weight:600; }
td.num,th.num { text-align:right; font-variant-numeric:tabular-nums; }
td.pos { color:#c0392b; } td.neg { color:#16855a; }
.note { font-size:13px; color:#4b5563; line-height:1.8; }
.spark { display:flex; gap:20px; flex-wrap:wrap; }
.spark-item { flex:1; min-width:240px; }
.spark-item .cap { font-size:12px; color:#6b7280; margin-bottom:6px; }
.footer { margin-top:30px; font-size:12px; color:#9ca3af; text-align:center; }
"""

    if kind == "summary":
        title = f"{len(symbols)} 标的卖沽移仓回测 · 汇总"
        subtitle = f"Short Put Rolling Backtest · 横向对比 · 生成于 {today}"
        primaries = {
            sym: data["symbols"][sym]["variants"][data["symbols"][sym]["primary"]]
            for sym in symbols
        }
        rets = [primaries[s]["perf"]["total_return"] for s in symbols]
        avg_ret = sum(rets) / len(rets)
        best = max(symbols, key=lambda s: primaries[s]["perf"]["total_return"])
        pf_perf = pf["variants"][pf["primary"]]["perf"] if pf else None
        cards = "".join([
            f'<div class="card"><div class="label">覆盖标的</div><div class="value">{len(symbols)}</div></div>',
            f'<div class="card"><div class="label">主方案平均收益</div><div class="value up">{_fmt_pct(avg_ret)}</div></div>',
            f'<div class="card"><div class="label">收益最优标的</div><div class="value">{best}</div></div>',
            f'<div class="card"><div class="label">组合卡玛</div><div class="value">{_fmt_ratio(pf_perf.get("calmar_ratio")) if pf_perf else "—"}</div></div>',
        ])
        # 主方案对比表
        rows = []
        for sym in symbols:
            p = primaries[sym]["perf"]
            trades = primaries[sym]["trades"]
            net_pos = sum(1 for t in trades if float(t.get("net_roll_cash_flow") or 0) > 0)
            max_cnt = max(int(t.get("contracts_count") or 0) for t in trades)
            dates = data["symbols"][sym]["equity"]["dates"]
            rows.append(
                f"<tr><td><a href='report_{sym}.html'>{sym}</a></td>"
                f"<td class='num'>{_fmt_pct(p['total_return'])}</td>"
                f"<td class='num'>{_fmt_pct(p['max_drawdown'])}</td>"
                f"<td class='num'>{_fmt_ratio(p.get('calmar_ratio'))}</td>"
                f"<td class='num'>{net_pos}/{len(trades)}</td>"
                f"<td class='num'>{max_cnt}</td>"
                f"<td>{dates[0]}~{dates[-1]}</td></tr>"
            )
        if pf_perf:
            rows.append(
                f"<tr><td><a href='report_portfolio.html'>组合</a></td>"
                f"<td class='num'>{_fmt_pct(pf_perf['total_return'])}</td>"
                f"<td class='num'>{_fmt_pct(pf_perf['max_drawdown'])}</td>"
                f"<td class='num'>{_fmt_ratio(pf_perf.get('calmar_ratio'))}</td>"
                f"<td class='num'>—</td><td class='num'>—</td>"
                f"<td>共同区间（共享池）</td></tr>"
            )
        # 策略族稳健性矩阵：所有标的都有的参数组
        common_keys = set.intersection(*(set(data["symbols"][s]["variants"]) for s in symbols))
        matrix_rows = []
        for key in sorted(common_keys):
            cells = []
            for sym in symbols:
                v = data["symbols"][sym]["variants"][key]
                r = v["perf"]["total_return"]
                cls = "pos" if r >= 0 else "neg"
                cells.append(f"<td class='num {cls}'>{_fmt_pct(r)}</td>")
            matrix_rows.append(
                f"<tr><td>{data['symbols'][symbols[0]]['variants'][key]['label'].replace('['+symbols[0]+'] ','')}</td>"
                + "".join(cells) + "</tr>"
            )
        matrix_head = "".join(f"<th class='num'>{s}</th>" for s in symbols)
        # sparkline：共同区间截取主方案
        if pf.get("equity", {}).get("dates"):
            start_date, end_date = pf["equity"]["dates"][0], pf["equity"]["dates"][-1]
            sparks = []
            for sym in symbols:
                eq = data["symbols"][sym]["equity"]
                pairs = [(d, v) for d, v in zip(eq["dates"], eq["values"], strict=False) if start_date <= d <= end_date]
                vals = [v for _, v in pairs]
                label = primaries[sym]["perf"]["total_return"]
                sparks.append(
                    f"<div class='spark-item'><div class='cap'>{sym} · 共同区间 {_fmt_pct(label)}</div>"
                    f"{_sparkline(vals if vals else eq['values'][:len(pf['equity']['values'])])}</div>"
                )
            sparks.append(
                f"<div class='spark-item'><div class='cap'>组合 · 共享池 {_fmt_pct(pf_perf['total_return']) if pf_perf else ''}</div>"
                f"{_sparkline(pf['equity']['values'])}</div>"
            )
            spark_html = "<div class='spark'>" + "".join(sparks) + "</div>"
        else:
            spark_html = ""
        # 关键发现（数据驱动）
        findings = []
        best_sym = max(symbols, key=lambda s: primaries[s]["perf"]["total_return"])
        worst_dd = max(symbols, key=lambda s: abs(primaries[s]["perf"]["max_drawdown"]))
        all_positive = all(primaries[s]["perf"]["total_return"] > 0 for s in symbols)
        findings.append(
            f"<li>主方案在 <strong>{'全部标的' if all_positive else '部分标的'}</strong>取得正收益；"
            f"收益最高 <strong>{best_sym} {_fmt_pct(primaries[best_sym]['perf']['total_return'])}</strong>。</li>"
        )
        findings.append(
            f"<li>回撤最深：{worst_dd} {_fmt_pct(primaries[worst_dd]['perf']['max_drawdown'])}；"
            f"组合共享池回撤 {_fmt_pct(pf_perf['max_drawdown']) if pf_perf else '—'}（资金竞争下的真实结果）。</li>"
        )
        # 找出同参数组内跨标的差异最大的方案
        if common_keys:
            diffs = []
            for key in common_keys:
                rs = [data["symbols"][s]["variants"][key]["perf"]["total_return"] for s in symbols]
                diffs.append((max(rs) - min(rs), key, rs))
            spread, key, rs = max(diffs)
            if spread > 0.2:
                findings.append(
                    f"<li>跨标的差异最大的参数组：{key}，收益从 {_fmt_pct(min(rs))} 到 {_fmt_pct(max(rs))}——"
                    "<strong>档位不可跨标的套用</strong>，需按价格带独立设计。</li>"
                )
        # 各标的专属调优参数组（非公共组）
        all_keys = set().union(*(set(data["symbols"][s]["variants"]) for s in symbols))
        extras = all_keys - common_keys
        if extras:
            detail = "；".join(
                f"{sym}: {data['symbols'][sym]['variants'][k]['label']} "
                f"{_fmt_pct(data['symbols'][sym]['variants'][k]['perf']['total_return'])}"
                for k in sorted(extras)
                for sym in symbols
                if k in data["symbols"][sym]["variants"]
            )
            findings.append(f"<li><strong>标的专属参数调优</strong>：{detail}。参数扫描结论见各详情页与实验记录。</li>")
        findings.append(
            "<li>权益曲线在持仓期间不反映浮亏；滑点 0、成交价用结算价代理。详见 docs/engineering_notes.md。</li>"
        )
        body = f"""
<div class="cards">{cards}</div>
<h2>主方案横向对比</h2>
<div class="panel"><table>
<thead><tr><th>标的</th><th class="num">累计收益</th><th class="num">最大回撤</th><th class="num">卡玛</th><th class="num">净贷记笔数</th><th class="num">最大张数</th><th>区间</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<h2>共同区间权益走势</h2>
<div class="panel">{spark_html}</div>
<h2>策略族稳健性矩阵（收益）</h2>
<div class="panel"><table>
<thead><tr><th>参数组</th>{matrix_head}</tr></thead>
<tbody>{''.join(matrix_rows)}</tbody></table>
<p class="note">同一参数组在不同标的上的收益差异——检验"哪个策略族普适"。完整参数见各详情页。</p></div>
<h2>组合表现</h2>
<div class="panel"><ul class="note">
<li>共享资金池、先到先得：总担保 ≤ 组合权益 80%，单标的 ≤ 30%。</li>
<li>组合收益 <strong>{_fmt_pct(pf_perf['total_return']) if pf_perf else '—'}</strong>、回撤 {_fmt_pct(pf_perf['max_drawdown']) if pf_perf else '—'}、卡玛 {_fmt_ratio(pf_perf.get('calmar_ratio')) if pf_perf else '—'}。</li>
<li><a href="report_portfolio.html">进入组合详情页 →</a></li>
</ul></div>
<h2>关键发现</h2>
<div class="panel"><ul class="note">{''.join(findings)}</ul></div>
"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{title}</title>
<style>{css}</style></head><body>
<div class="container">
{nav}
<h1>{title}</h1>
<div class="subtitle">{subtitle}</div>
{body}
<div class="footer">术语对照见 docs/glossary.md · 口径见 docs/engineering_notes.md · 方案见 config/strategy_registry.yaml</div>
</div></body></html>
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
