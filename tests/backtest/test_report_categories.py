"""报告分类配置与下拉导航单测。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from generate_report import build_nav, load_categories


def test_categories_structure() -> None:
    """配置含三个策略大类，每类至少一个页面，key 唯一。"""
    cats = load_categories()
    assert len(cats) >= 2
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
        ("shortput_overview", 'class="nav-sub active"'),
        ("shortput_510300", 'class="nav-sub active"'),
        ("strangle_scan", 'class="nav-sub active"'),
            ],
)
def test_nav_active_highlight(active: str, expected_active_html: str) -> None:
    """导航正确高亮当前页（home / 下拉子项 / 单页大类）。"""
    html = build_nav(active)
    assert expected_active_html in html
    assert html.count(" active") >= 1


def test_multi_page_has_dropdown_single_page_not() -> None:
    """多页大类带下拉，单页大类直接跳转。"""
    html = build_nav("home")
    # 卖沽 5 页 → has-sub；卖宽跨与横向研究各 1 页 → 无 has-sub
    assert html.count('class="nav-item has-sub') == 2
    assert html.count('class="nav-dropdown"') == 2


def test_nav_all_pages_present() -> None:
    """所有配置中的页面都出现在导航里。"""
    html = build_nav("home")
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "report_categories.yaml")
        .read_text(encoding="utf-8")
    )
    assert f'href="{cfg["home"]["file"]}"' in html
    for cat in cfg["categories"]:
        assert cat["label"] in html
        for page in cat["pages"]:
            assert f'href="{page["file"]}"' in html


def test_config_file_is_source_of_truth() -> None:
    """新增策略大类后无需改代码——模拟临时加一个大类。"""
    import generate_report

    original = generate_report.CATEGORY_CONFIG
    tmp = Path(__file__).parent / "_tmp_categories.yaml"
    cfg = yaml.safe_load(original.read_text(encoding="utf-8"))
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
        # 新增的多页大类自动带下拉
        assert html.count('class="nav-dropdown"') == 3
    finally:
        generate_report.CATEGORY_CONFIG = original
        tmp.unlink(missing_ok=True)


def test_all_strategy_categories_have_identical_structure() -> None:
    """流程规范化：所有策略大类的页面结构必须完全对齐。"""
    import yaml
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "report_categories.yaml")
        .read_text(encoding="utf-8")
    )
    cats = cfg["categories"]
    assert len(cats) >= 2
    # 每类 6 页，前 5 页 role 一致，末页为专项扫描
    structures = []
    for cat in cats:
        pages = cat["pages"]
        assert len(pages) == 6
        roles = [p["key"].split("_")[-1] for p in pages[:5]]
        assert all(
            r in ("510300", "510500", "159915", "overview", "portfolio") for r in roles
        )
        assert pages[-1]["key"].endswith("_scan")
        structures.append(tuple(
            k.split("_")[-1] if k.split("_")[-1] in ("overview", "portfolio", "scan")
            else "symbol" for k in (p["key"] for p in pages)
        ))
    assert len(set(structures)) == 1, f"策略大类页面结构不一致: {structures}"


def test_detail_pages_have_same_chapter_structure() -> None:
    """流程规范化：卖沽与卖宽跨的三标的详情页章节必须一致。"""
    import re
    bt = Path(__file__).resolve().parents[2] / "outputs" / "backtest"
    expected = ["回测结论", "风险收益", "参数敏感", "权益曲线", "策略规则", "方法边界"]
    for symbol in ("510300", "510500", "159915"):
        for prefix, filename in (
            ("卖沽", f"report_{symbol}.html"),
            ("卖宽跨", f"report_strangle_{symbol}.html"),
        ):
            html = (bt / filename).read_text(encoding="utf-8")
            chapters = re.findall(r"<h2[^>]*>(.*?)</h2>", html, re.S)
            names = [re.sub(r"<[^>]+>", "", c).strip() for c in chapters]
            for chapter in expected:
                assert any(chapter in n for n in names), f"{prefix} {symbol} 缺章节: {chapter}"


def test_overview_pages_have_same_chapter_structure() -> None:
    """流程规范化：卖沽与卖宽跨的总览页章节必须一致。"""
    import re
    bt = Path(__file__).resolve().parents[2] / "outputs" / "backtest"
    expected = ["标的概览", "组合表现", "稳健性矩阵", "关键发现"]
    for filename in ("report_shortput.html", "report_strangle.html"):
        html = (bt / filename).read_text(encoding="utf-8")
        chapters = re.findall(r"<h2[^>]*>(.*?)</h2>", html, re.S)
        names = [re.sub(r"<[^>]+>", "", c).strip() for c in chapters]
        for chapter in expected:
            assert any(chapter in n for n in names), f"{filename} 缺章节: {chapter}"
