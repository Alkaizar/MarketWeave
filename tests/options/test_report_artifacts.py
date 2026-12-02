"""生成的报告页面产物校验。

CI 中本测试在 build_all.py 之后运行，读的是当次生成的 HTML（HTML 不入库，
由入库 JSON 现生成）。本地同样须先跑 build_all 再跑 pytest。

校验的是结构性错误（页面缺失 / 导航错乱 / 数字污染 / 术语漂移），
不校验具体数值——那由回测测试与各页数据负责。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
for _d in (ROOT / "scripts", ROOT / "scripts" / "web", ROOT / "scripts" / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from paths import CATEGORIES_YAML  # noqa: E402

BT = ROOT / "outputs" / "backtest"
CFG = yaml.safe_load(CATEGORIES_YAML.read_text(encoding="utf-8"))


def _active_pages() -> list[str]:
    """首页 + 所有启用策略族的页面文件名。"""
    pages = [CFG["home"]["file"]]
    for group in CFG["groups"]:
        if group.get("disabled"):
            continue
        for family in group["families"]:
            pages.extend(p["file"] for p in family["pages"])
    return pages


def _html(name: str) -> str:
    return (BT / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def pages() -> dict[str, str]:
    """一次读全部页面，供多个测试复用；缺文件时给出明确提示（须先 build_all）。"""
    missing = [name for name in _active_pages() if not (BT / name).exists()]
    assert not missing, f"以下页面未生成，请先运行 python scripts/web/build_all.py: {missing}"
    return {name: _html(name) for name in _active_pages()}


def test_all_active_pages_generated(pages: dict[str, str]) -> None:
    """配置中每个启用页面都产出 HTML。"""
    assert len(pages) >= 12
    assert all(text.strip() for text in pages.values()), "页面不应为空文件"


def test_all_pages_share_navigation_order(pages: dict[str, str]) -> None:
    """所有页面的导航标的顺序一致（按 display_order.yaml），无局部错乱。"""
    from universe import registry_symbols

    expected = registry_symbols()
    for name, html in pages.items():
        nav = html[: html.find("</nav>")] if "</nav>" in html else html[:4000]
        seq = re.findall(r"report_(\d{6})\.html", nav)
        assert seq == expected, f"{name} 导航标的顺序异常: {seq} != {expected}"


def test_pages_have_no_polluted_numbers(pages: dict[str, str]) -> None:
    """页面数字输出不含 NaN/inf（0% 等合法值不算异常）。

    不查 undefined：页面中 JS 的 `typeof echarts === 'undefined'` 是正常的库加载检查。
    """
    for name, html in pages.items():
        bad = re.findall(r"\b(?:NaN|nan|Infinity)\b|(?<![\w])inf(?![\w])", html)
        assert not bad, f"{name} 含异常数字标记: {set(bad)}"


def test_pages_use_current_score_term(pages: dict[str, str]) -> None:
    """评分术语统一为「综合评分」，不残留旧词「拟合分」。"""
    for name, html in pages.items():
        assert "拟合分" not in html, f"{name} 残留旧术语「拟合分」"
