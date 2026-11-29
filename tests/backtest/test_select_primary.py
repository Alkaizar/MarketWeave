"""参数平原法选主方案的单测。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from select_primary import _cv, select_primary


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
    """返回族平原度与族内综合分明细，便于报告与审计。"""
    _, detail = select_primary("TEST", fake_data, fake_registry)
    assert "stable" in detail["family_cv"]
    # 基准取族内（非全组）：stable 族最高收益 0.23、最高卡玛 1.02
    assert detail["max_ret"] == pytest.approx(0.23)
    assert detail["max_calmar"] == pytest.approx(1.02)
    assert set(detail["scores"]) == {"stable_a", "stable_b"}


def test_score_balances_return_and_calmar(fake_data: dict, fake_registry: dict) -> None:
    """族内综合分：收益略低但卡玛高者应胜出，不被单一收益主导。"""
    primary, detail = select_primary("TEST", fake_data, fake_registry)
    # stable_a 收益 0.22/卡玛 1.02；stable_b 收益 0.23/卡玛 1.00
    # 综合分 a = 0.5*(0.22/0.23) + 0.5*(1.02/1.02) ≈ 0.978
    # 综合分 b = 0.5*(0.23/0.23) + 0.5*(1.00/1.02) ≈ 0.990
    assert detail["scores"]["stable_b"] > detail["scores"]["stable_a"]
    assert primary == "stable_b"
