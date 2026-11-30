"""参数平原法选主方案的单测（评分公式 2026-11-30 定稿）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from select_primary import (
    _cv,
    absolute_score,
    drawdown_score,
    return_score,
    select_primary,
)
from tune_function import new_score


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
    def perf(ret: float, dd: float) -> dict:
        # 平原度 CV 仍用收益+卡玛（select_primary 的族筛选逻辑），
        # 评分才用收益+回撤——fixture 两种字段都给
        return {"perf": {
            "total_return": ret, "max_drawdown": dd,
            "calmar_ratio": ret / abs(dd) if dd else 0.0,
        }}
    return {"symbols": {"TEST": {"variants": {
        "stable_a": perf(0.22, -0.28),
        "stable_b": perf(0.23, -0.29),
        "spike_low": perf(-0.08, -0.55),
        "spike_high": perf(0.63, -0.35),
        "lone": perf(0.50, -0.40),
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


def test_reference_points() -> None:
    """收益 5% 得 0.5 分；回撤 0 得 1 分，10% 几乎不降，70% 大幅下降。"""
    assert return_score(0.05) == pytest.approx(0.5)
    assert return_score(-0.02) == 0.0
    assert drawdown_score(0.0) == pytest.approx(1.0)
    assert drawdown_score(0.10) > 0.98       # 低区宽容
    assert drawdown_score(0.70) < 0.20       # 高区重罚


def test_score_penalizes_high_drawdown() -> None:
    """高收益 + 极高回撤不能赢过低收益 + 低回撤（旧卡玛公式会输）。"""
    high_ret_high_dd = absolute_score({"total_return": 0.15, "max_drawdown": -0.70})
    low_ret_low_dd = absolute_score({"total_return": 0.07, "max_drawdown": -0.40})
    assert low_ret_low_dd > high_ret_high_dd


def test_absolute_score_no_normalization() -> None:
    """绝对综合分不依赖样本：同方案在不同样本下分数相同。"""
    p = {"annualized_return": 0.04, "max_drawdown": -0.30}
    assert absolute_score(p) == absolute_score(p)
    assert 0.0 < absolute_score(p) < 1.0


def test_absolute_score_zero_on_nonpositive_return() -> None:
    """负收益或零收益总分 0（乘法，任一项为 0）。"""
    assert absolute_score({"total_return": -0.05, "max_drawdown": -0.20}) == 0.0
    assert absolute_score({"total_return": 0.0, "max_drawdown": -0.20}) == 0.0


def test_select_primary_matches_tune_function() -> None:
    """选主脚本与调参脚本的评分公式必须严格一致（防两处实现漂移）。"""
    class P:
        annualized_return = 0.0865
        max_drawdown = -0.3271

    perf = {"annualized_return": P.annualized_return, "max_drawdown": P.max_drawdown}
    assert absolute_score(perf) == pytest.approx(new_score(P()))
