"""报告分类配置与两级导航单测。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from generate_report import build_nav, load_categories


def test_categories_structure() -> None:
    """配置含三个策略大类，每类至少一个页面，key 唯一。"""
    cats = load_categories()
    assert len(cats) >= 3
    keys = [p["key"] for c in cats for p in c["pages"]]
    assert len(keys) == len(set(keys))
    assert all(c["pages"] for c in cats)


def test_categories_sorted_by_order() -> None:
    """大类按 order 升序排列，与配置书写顺序无关。"""
    cats = load_categories()
    orders = [c.get("order", 999) for c in cats]
    assert orders == sorted(orders)


@pytest.mark.parametrize(
    "active,expected_cat,expected_page",
    [
        ("总览", "卖沽", "总览"),
        ("510300", "卖沽", "510300"),
        ("multileg_overview", "多策略", "横向对比"),
        ("strangle_scan", "卖宽跨", "专项扫描"),
    ],
)
def test_nav_active_highlight(active: str, expected_cat: str, expected_page: str) -> None:
    """两级导航正确高亮当前大类与当前页。"""
    html = build_nav(active)
    assert 'class="nav-group current"' in html
    assert f'<span class="group-label">{expected_cat}</span>' in html
    assert re.search(
        rf'<a class="subtab active" href="[^"]+">{re.escape(expected_page)}</a>', html
    )


def test_nav_all_pages_present() -> None:
    """所有配置中的页面都出现在导航里。"""
    html = build_nav("总览")
    cats = load_categories()
    for cat in cats:
        assert f'{cat["label"]}</span>' in html
        for page in cat["pages"]:
            assert f'href="{page["file"]}"' in html


def test_config_file_is_source_of_truth() -> None:
    """新增页面后无需改代码——模拟在临时配置中加一个大类。"""
    import generate_report

    original = generate_report.CATEGORY_CONFIG
    tmp = Path(__file__).parent / "_tmp_categories.yaml"
    cfg = yaml.safe_load(original.read_text(encoding="utf-8"))
    cfg["categories"].append({
        "key": "future", "label": "未来策略", "order": 99,
        "pages": [{"key": "future_test", "label": "测试页", "file": "report_future.html"}],
    })
    tmp.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    try:
        generate_report.CATEGORY_CONFIG = tmp
        cats = generate_report.load_categories()
        assert any(c["key"] == "future" for c in cats)
        html = generate_report.build_nav("future_test")
        assert "未来策略" in html
        assert 'href="report_future.html"' in html
    finally:
        generate_report.CATEGORY_CONFIG = original
        tmp.unlink(missing_ok=True)
