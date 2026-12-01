"""报告分类配置与三层导航单测。"""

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


def test_groups_structure() -> None:
    """配置至少含一个类别，每个非 disabled 类别至少一个 family，key 唯一。"""
    groups = load_categories()
    assert len(groups) >= 1
    group_keys = [g["key"] for g in groups]
    page_keys = [p["key"] for g in groups for f in g["families"] for p in f["pages"]]
    assert len(group_keys) == len(set(group_keys))
    assert len(page_keys) == len(set(page_keys))
    for g in groups:
        if not g.get("disabled", False):
            assert g["families"], f"{g['key']} 无可展示策略族"
            assert all(f["pages"] for f in g["families"])


def test_groups_sorted_by_order() -> None:
    """类别按 order 升序排列，与配置书写顺序无关。"""
    groups = load_categories()
    orders = [g.get("order", 999) for g in groups]
    assert orders == sorted(orders)


@pytest.mark.parametrize(
    "active,expected_active_html",
    [
        ("home", 'class="home-link active"'),
        ("shortput_overview", 'class="nav-page active"'),
        ("shortput_510300", 'class="nav-page active"'),
        ("fit", 'class="nav-page active"'),
    ],
)
def test_nav_active_highlight(active: str, expected_active_html: str) -> None:
    """导航正确高亮当前页（home / 三层结构下的页面链接）。"""
    html = build_nav(active)
    assert expected_active_html in html
    assert html.count(" active") >= 1


def test_nav_three_level_structure() -> None:
    """三层结构渲染：类别块 + 策略族行 + 页面链接；无旧下拉类名。"""
    html = build_nav("home")
    groups = load_categories()
    assert html.count('class="nav-group') >= len(groups)
    assert html.count('class="nav-family"') >= 1
    assert html.count('class="family-link') >= 1
    assert html.count('class="nav-page') >= 1
    # 下拉结构已移除
    assert 'class="nav-dropdown"' not in html
    assert 'class="nav-item has-sub' not in html
    # 报头 HOME 在右侧，不再作为独立导航项
    assert 'class="home-link' in html
    assert 'class="nav-home' not in html


def test_nav_all_pages_present() -> None:
    """所有非 disabled 类别的页面都出现在导航里。"""
    html = build_nav("home")
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "shared" / "report_categories.yaml")
        .read_text(encoding="utf-8")
    )
    assert f'href="{cfg["home"]["file"]}"' in html
    for g in cfg["groups"]:
        assert g["label"] in html
        if g.get("disabled", False):
            # 占位块不产生任何可点链接
            for f in g["families"]:
                for p in f["pages"]:
                    assert f'href="{p["file"]}"' not in html
            continue
        for f in g["families"]:
            assert f["label"] in html
            for p in f["pages"]:
                assert f'href="{p["file"]}"' in html


def test_disabled_group_has_no_links() -> None:
    """disabled 类别整块置灰、占位文字可见，但不产生可点链接。"""
    html = build_nav("home")
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "shared" / "report_categories.yaml")
        .read_text(encoding="utf-8")
    )
    for g in cfg["groups"]:
        if g.get("disabled", False):
            assert 'nav-group disabled' in html
            assert g["placeholder"] in html


def test_config_file_is_source_of_truth() -> None:
    """新增策略族后无需改代码——模拟临时加一个族。"""
    import generate_report

    original = generate_report.CATEGORY_CONFIG
    tmp = Path(__file__).parent / "_tmp_categories.yaml"
    cfg = yaml.safe_load(original.read_text(encoding="utf-8"))
    cfg["groups"][0]["families"].append({
        "key": "future", "label": "Future Strategy",
        "pages": [
            {"key": "future_a", "label": "Future A", "file": "report_future_a.html"},
            {"key": "future_b", "label": "Future B", "file": "report_future_b.html"},
        ],
    })
    tmp.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    try:
        generate_report.CATEGORY_CONFIG = tmp
        html = generate_report.build_nav("future_a")
        assert "Future Strategy" in html
        assert 'href="report_future_a.html"' in html
        assert 'href="report_future_b.html"' in html
    finally:
        generate_report.CATEGORY_CONFIG = original
        tmp.unlink(missing_ok=True)


def test_all_strategy_families_have_identical_structure() -> None:
    """流程规范化：同一类别下所有策略族的页面结构必须完全对齐。"""
    import yaml
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "shared" / "report_categories.yaml")
        .read_text(encoding="utf-8")
    )
    reg_path = Path(__file__).resolve().parents[2] / "config" / "options" / "strategy_registry.yaml"
    reg = yaml.safe_load(reg_path.read_text(encoding="utf-8"))
    # 无策略说明页已移除（标的均有合格方案并入注册表），不再计入页数
    no_strategy: set[str] = set()
    n_symbols = len(reg["symbols"])
    # 每个展示中的策略族：总览 + N 个标的页（含无策略说明页）+ 专项页（fit/scan）
    for g in cfg["groups"]:
        if g.get("disabled", False):
            continue
        # 期权族的页面结构由标的注册表决定；ETF 现货族是策略/专题页，
        # 不走"总览 + N 标的页 + 专项页"结构，单独校验。
        if g["key"] != "options":
            for f in g["families"]:
                assert f["pages"], f"{f['key']} 无页面"
            continue
        structures = []
        for f in g["families"]:
            pages = f["pages"]
            # 专项页 = overview / fit / alpha / scan；其余为标的页
            special = {"overview", "scan", "fit", "alpha"}
            specials = [p for p in pages if p["key"].split("_")[-1] in special]
            symbols_pages = [p for p in pages if p not in specials]
            assert len(symbols_pages) == n_symbols, f"{f['key']} 标的页数不匹配"
            roles = [p["key"].split("_")[-1] for p in symbols_pages]
            known = set(reg["symbols"]) | no_strategy
            assert all(r in known for r in roles), f"未知标的页: {roles}"
            assert specials[0]["key"].split("_")[-1] == "overview"
            assert any(p["key"].split("_")[-1] in ("scan", "fit") for p in specials)
            structures.append(tuple(
                k.split("_")[-1] if k.split("_")[-1] in special
                else "symbol" for k in (p["key"] for p in pages)
            ))
        if structures:
            assert len(set(structures)) == 1, f"策略族页面结构不一致: {structures}"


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


def test_builders_manifest_covers_all_generators() -> None:
    """builders 清单非空、脚本均存在、首页排在最后（汇总页依赖其他页就位）。"""
    from build_all import load_builders

    root = Path(__file__).resolve().parents[2]
    builders = load_builders()
    assert len(builders) >= 5
    assert len(builders) == len(set(builders)), "builders 不应重复"
    for rel in builders:
        assert (root / rel).exists(), f"builders 中的脚本不存在: {rel}"
    assert builders[-1].endswith("generate_home.py"), "首页应最后生成"
    # 每个启用页面都能由某生成器产出：详情页是运行时拼名 report_{symbol}.html，
    # 故按"模板是否存在"校验，其余固定名页面按字面量校验。
    import re

    page_files = {p["file"] for g in load_categories() for f in g["families"] for p in f["pages"]}
    sources = "\n".join((root / rel).read_text(encoding="utf-8") for rel in builders)
    has_detail_template = bool(re.search(r'report_\{symbol\}\.html|report_\{sym\}\.html', sources))
    missing = [
        f for f in page_files
        if f not in sources and not (re.fullmatch(r'report_\d{6}\.html', f) and has_detail_template)
    ]
    assert not missing, f"以下页面无生成器声明: {missing}"
