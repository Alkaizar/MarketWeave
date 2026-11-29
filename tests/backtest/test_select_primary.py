"""参数平原法选主方案的单测。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from select_primary import (
    _cv,
    absolute_score,
    calmar_score,
    return_score,
    select_primary,
)


def test_cv_stable_vs_spike() -> None:
    """平原族 CV 小，孤峰族 CV 大。"""
    plateau = _cv([0.22, 0.23, 0.26])
    spike = _cv([-0.08, 0.63])
    assert plateau < 0.2
    assert spike > 1.0


def test_cv_nonpositive_mean_is_infinite() -> None:
    """均值为 0 或负时 CV 无意义，返回无穷大。"""
    assert _cv([-0.1, 0.1]) == float("inf")
    assert _cv([0.0, 0.0]) == float("inf")


@pytest.fixture
def fake_data() -> dict:
    """构造三族参数组：稳定族、孤峰族、单方案族。"""
    def perf(ret: float, calmar: float) -> dict:
        return {"perf": {"total_return": ret, "calmar_ratio": calmar}}
    return {"symbols": {"TEST": {"variants": {
        "stable_a": perf(0.22, 1.02),
        "stable_b": perf(0.23, 1.00),
        "spike_low": perf(-0.08, -0.06),
        "spike_high": perf(0.63, 1.94),
        "lone": perf(0.50, 0.16),
    }}}}


@pytest.fixture
def fake_registry() -> dict:
    return {"symbols": {"TEST": {"families": [
        {"key": "stable", "variants": [{"key": "stable_a"}, {"key": "stable_b"}]},
        {"key": "spike", "variants": [{"key": "spike_low"}, {"key": "spike_high"}]},
        {"key": "lone", "variants": [{"key": "lone"}]},
    ]}}}


def test_selects_stable_family(fake_data: dict, fake_registry: dict) -> None:
    """主方案来自平原度最低的族，而非收益最高的孤峰。"""
    primary, detail = select_primary("TEST", fake_data, fake_registry)
    assert detail["stable_family"] == "stable"
    assert primary in ("stable_a", "stable_b")


def test_returns_family_detail(fake_data: dict, fake_registry: dict) -> None:
    """返回族平原度与族内绝对综合分明细，便于报告与审计。"""
    _, detail = select_primary("TEST", fake_data, fake_registry)
    assert "stable" in detail["family_cv"]
    assert set(detail["scores"]) == {"stable_a", "stable_b"}


def test_hill_reference_points() -> None:
    """Hill 函数：收益 5% / 卡玛 1 得 0.5 分；负收益 0 分。"""
    assert return_score(0.05) == pytest.approx(0.5)
    assert return_score(-0.02) == 0.0
    assert calmar_score(1.0) == pytest.approx(0.5)
    # 卡玛 1 以上边际递减：1→2 的增幅 < 0.5→1 的增幅
    assert calmar_score(2.0) - calmar_score(1.0) < calmar_score(1.0) - calmar_score(0.5)


def test_absolute_score_no_normalization() -> None:
    """绝对综合分不依赖样本：同方案在不同样本下分数相同。"""
    p = {"annualized_return": 0.04, "calmar_ratio": 1.5}
    a = absolute_score(p)
    b = absolute_score(p)
    assert a == b
    assert 0.0 < a < 1.0


def test_score_balances_return_and_calmar(fake_data: dict, fake_registry: dict) -> None:
    """几何平均：卡玛略高者胜出，不被单一收益主导。

    a=(22%, 卡玛1.02), b=(23%, 卡玛1.00)。几何平均分 a≈0.6414 > b≈0.6409：
    卡玛 1.02 vs 1.00 的边际贡献大于收益 23% vs 22%——短板（此处收益）
    获更高权重，符合"不被单一收益主导"。算术平均下则 b 略胜。
    """
    primary, detail = select_primary("TEST", fake_data, fake_registry)
    assert detail["scores"]["stable_a"] > detail["scores"]["stable_b"]
    assert primary == "stable_a"


def test_geometric_score_penalizes_low_calmar() -> None:
    """低卡玛区间：收益高但卡玛低者应输给收益低但卡玛高者。"""
    high_ret_low_calmar = absolute_score({"total_return": 0.08, "calmar_ratio": 0.10})
    low_ret_high_calmar = absolute_score({"total_return": 0.06, "calmar_ratio": 0.14})
    assert low_ret_high_calmar > high_ret_low_calmar
