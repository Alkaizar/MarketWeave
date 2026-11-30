"""报告分类配置与下拉导航单测。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
_scr = Path(__file__).resolve().parents[2] / "scripts"
for _d in (_scr, _scr / "options", _scr / "web", _scr / "shared"):
    sys.path.insert(0, str(_d))
from generate_report import build_nav, load_categories  # noqa: E402


def test_categories_structure() -> None:
    """配置至少含一个策略大类，每类至少一个页面，key 唯一。

    卖宽跨暂隐时只剩卖沽一类；恢复后为两类。不断言固定数量。
    """
    cats = load_categories()
    assert len(cats) >= 1
    keys = [p["key"] for c in cats for p in c["pages"]]
    assert len(keys) == len(set(keys))
    assert all(c["pages"] for c in cats)


def test_categories_sorted_by_order() -> None:
    """大类按 order 升序排列，与配置书写顺序无关。"""
    cats = load_categories()
    orders = [c.get("order", 999) for c in cats]
    assert orders == sorted(orders)


@pytest.mark.parametrize(
    "active,expected_active_html",
    [
        ("home", 'class="nav-home active"'),
        ("shortput_overview", 'class="nav-top active"'),
        ("shortput_510300", 'class="nav-top active"'),
    ],
)
def test_nav_active_highlight(active: str, expected_active_html: str) -> None:
    """导航正确高亮当前页（home / 平铺子项 / 多类时的下拉子项）。"""
    html = build_nav(active)
    assert expected_active_html in html
    assert html.count(" active") >= 1


def test_single_category_flat_multi_category_dropdown() -> None:
    """单一策略大类时平铺全部页面、无下拉；多类时恢复每类下拉。"""
    cats = load_categories()
    html = build_nav("home")
    if len(cats) == 1:
        assert 'class="nav-item has-sub' not in html
        assert 'class="nav-dropdown"' not in html
        for page in cats[0]["pages"]:
            assert f'href="{page["file"]}"' in html
    else:
        n_multi = sum(1 for c in cats if len(c["pages"]) >= 2)
        assert html.count('class="nav-item has-sub') == n_multi
        assert html.count('class="nav-dropdown"') == n_multi


def test_nav_all_pages_present() -> None:
    """所有配置中的页面都出现在导航里。"""
    html = build_nav("home")
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "shared" / "report_categories.yaml")
        .read_text(encoding="utf-8")
    )
    assert f'href="{cfg["home"]["file"]}"' in html
    for cat in cfg["categories"]:
        # 单一大类时平铺页面、不显示大类名；多类时显示大类名（下拉标题）
        if len(cfg["categories"]) >= 2:
            assert cat["label"] in html
        for page in cat["pages"]:
            assert f'href="{page["file"]}"' in html


def test_config_file_is_source_of_truth() -> None:
    """新增策略大类后无需改代码——模拟临时加一个大类。"""
    import generate_report

    original = generate_report.CATEGORY_CONFIG
    tmp = Path(__file__).parent / "_tmp_categories.yaml"
    cfg = yaml.safe_load(original.read_text(encoding="utf-8"))
    baseline_dropdowns = sum(1 for c in cfg["categories"] if len(c["pages"]) >= 2)
    cfg["categories"].append({
        "key": "future", "label": "未来策略", "order": 99,
        "pages": [
            {"key": "future_a", "label": "未来A", "file": "report_future_a.html"},
            {"key": "future_b", "label": "未来B", "file": "report_future_b.html"},
        ],
    })
    tmp.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    try:
        generate_report.CATEGORY_CONFIG = tmp
        html = generate_report.build_nav("future_a")
        assert "未来策略" in html
        assert 'href="report_future_a.html"' in html
        assert 'href="report_future_b.html"' in html
        # 新增的多页大类自动带下拉（原有下拉数 + 1）
        assert html.count('class="nav-dropdown"') == baseline_dropdowns + 1
    finally:
        generate_report.CATEGORY_CONFIG = original
        tmp.unlink(missing_ok=True)


def test_all_strategy_categories_have_identical_structure() -> None:
    """流程规范化：所有策略大类的页面结构必须完全对齐。"""
    import yaml
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "shared" / "report_categories.yaml")
        .read_text(encoding="utf-8")
    )
    cats = cfg["categories"]
    assert len(cats) >= 1  # 卖宽跨暂隐时只剩卖沽一类
    # 每个现存大类结构：总览 + N 个标的页 + 专项页（卖沽拟合/卖宽跨扫描）
    # 标的数从注册表读，新增标的（如 510050）自动适配，不硬编码页数
    import yaml
    reg_path = Path(__file__).resolve().parents[2] / "config" / "options" / "strategy_registry.yaml"
    reg = yaml.safe_load(reg_path.read_text(encoding="utf-8"))
    n_symbols = len(reg["symbols"])
    structures = []
    for cat in cats:
        pages = cat["pages"]
        assert len(pages) == n_symbols + 2, f"{cat['key']} 页数与标的不匹配"
        roles = [p["key"].split("_")[-1] for p in pages[1:-1]]
        assert all(r in reg["symbols"] for r in roles), f"未知标的页: {roles}"
        # 末页是专项页：卖沽已改为「拟合」(fit)，卖宽跨仍为扫描 (scan)
        assert pages[-1]["key"].split("_")[-1] in ("scan", "fit")
        structures.append(tuple(
            k.split("_")[-1] if k.split("_")[-1] in ("overview", "scan", "fit")
            else "symbol" for k in (p["key"] for p in pages)
        ))
    assert len(set(structures)) == 1, f"策略大类页面结构不一致: {structures}"


def test_detail_pages_have_same_chapter_structure() -> None:
    """流程规范化：当前展示的三标的详情页章节一致。

    卖宽跨暂隐、页面不再生成，故只校验卖沽；恢复后需把宽跨页加回循环。
    """
    import re
    bt = Path(__file__).resolve().parents[2] / "outputs" / "backtest"
    expected = ["回测结论", "风险收益", "函数对照", "权益曲线", "策略规则", "方法边界"]
    import yaml
    reg_path = Path(__file__).resolve().parents[2] / "config" / "options" / "strategy_registry.yaml"
    reg = yaml.safe_load(reg_path.read_text(encoding="utf-8"))
    for symbol in reg["symbols"]:
        filename = f"report_{symbol}.html"
        html = (bt / filename).read_text(encoding="utf-8")
        chapters = re.findall(r"<h2[^>]*>(.*?)</h2>", html, re.S)
        names = [re.sub(r"<[^>]+>", "", c).strip() for c in chapters]
        for chapter in expected:
            assert any(chapter in n for n in names), f"{filename} 缺章节: {chapter}"


def test_overview_pages_have_same_chapter_structure() -> None:
    """流程规范化：当前展示的总览页章节完整（卖宽跨暂隐）。"""
    import re
    bt = Path(__file__).resolve().parents[2] / "outputs" / "backtest"
    expected = ["核心发现", "标的概览", "函数横向矩阵"]
    filename = "report_shortput.html"
    html = (bt / filename).read_text(encoding="utf-8")
    chapters = re.findall(r"<h2[^>]*>(.*?)</h2>", html, re.S)
    names = [re.sub(r"<[^>]+>", "", c).strip() for c in chapters]
    for chapter in expected:
        assert any(chapter in n for n in names), f"{filename} 缺章节: {chapter}"


def test_510300_has_dual_window_views() -> None:
    """510300 双区间：默认共同区间，全区间备选；两视图 DOM id 隔离。"""
    import re
    bt = Path(__file__).resolve().parents[2] / "outputs" / "backtest"
    html = (bt / "report_510300.html").read_text(encoding="utf-8")

    # 两个视图，默认共同区间可见、全区间隐藏
    assert html.count('data-window="common"') == 1
    assert html.count('data-window="full"') == 1
    assert 'data-window="full" style="display:none;"' in html
    assert '回测区间 · 切换' in html
    assert "switchWindow('common')" in html and "switchWindow('full')" in html

    common = re.search(r'data-window="common">(.*?)</div>\s*<div class="win-view"', html, re.S)
    full = re.search(r'data-window="full"[^>]*>(.*?)</div>\s*<div class="win-switch"', html, re.S)
    assert common and full, "两个视图的正文段都应存在"
    # 共同区间与其他标的页头一致；全区间保留历史口径
    assert "2022-09-19 ~ 2026-11-27" in common.group(1)
    assert "2019-12-23 ~ 2026-11-27" in full.group(1)
    # 收益数字从数据读，不硬编码（调参后会变）
    import json
    data = json.loads((bt / "report_data.json").read_text(encoding="utf-8"))
    s = data["symbols"]["510300"]
    common_ret = f"{s['variants'][s['primary']]['perf']['total_return']:.2%}"
    full_ret = f"{s['alt_window']['variants'][s['primary']]['perf']['total_return']:.2%}"
    assert common_ret in common.group(1)
    assert full_ret in full.group(1)
    # DOM id 隔离，避免两视图图表/按钮串台
    assert 'id="equityChart"' in html and 'id="equityChart_full"' in html
    assert 'id="detailBtns"' in html and 'id="detailBtns_full"' in html
