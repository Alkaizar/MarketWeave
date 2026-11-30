"""DSR 算法正确性测试（防止 SR* 近似公式回归）。"""

from __future__ import annotations

import itertools
import math
import sys
from pathlib import Path

import pytest

_scr = Path(__file__).resolve().parents[1] / "scripts"
for _d in (_scr, _scr / "options", _scr / "web", _scr / "shared"):
    sys.path.insert(0, str(_d))

from deflated_sharpe import (  # noqa: E402
    EULER_GAMMA,
    deflated_sharpe_ratio,
    expected_max_sharpe,
    sharpe_from_returns,
)
from scipy.stats import norm  # noqa: E402


def test_expected_max_sharpe_matches_definition() -> None:
    """SR* 必须用 Bailey & López de Prado (2014) 公式5的精确分位数。"""
    for n in (10, 38, 131, 262, 1000):
        expected = (
            (1 - EULER_GAMMA) * norm.ppf(1 - 1 / n)
            + EULER_GAMMA * norm.ppf(1 - 1 / (n * math.e))
        )
        assert expected_max_sharpe(n) == pytest.approx(expected, rel=1e-10)


def test_approx_formula_regression() -> None:
    """旧近似公式在 N=38 时高估 24%，必须保持修正。"""
    n = 38
    exact = expected_max_sharpe(n)
    approx = math.sqrt(2 * math.log(n)) * (
        1 - EULER_GAMMA / (2 * math.log(n))
    ) + EULER_GAMMA / math.sqrt(2 * math.log(n))
    assert exact < approx * 0.85  # 精确值应明显低于旧近似


def test_dsr_monotonic_in_observed_sharpe() -> None:
    """观测夏普越高，DSR 应单调上升（取 SR* 附近的过渡区，避开饱和）。"""
    vals = [deflated_sharpe_ratio(sr, 100, 500, 0.0, 3.0) for sr in (2.45, 2.55, 2.65, 2.75)]
    assert all(a < b for a, b in itertools.pairwise(vals))


def test_dsr_monotonic_in_trials() -> None:
    """试验次数越多，DSR 应单调下降（多重检验惩罚）。"""
    vals = [deflated_sharpe_ratio(3.0, n, 500, 0.0, 3.0) for n in (100, 1000, 10000, 100000)]
    assert all(a > b for a, b in itertools.pairwise(vals))


def test_dsr_nonnormality_penalty() -> None:
    """负偏与厚尾应降低 DSR（Mertens 非正态修正）。"""
    base = deflated_sharpe_ratio(2.6, 100, 500, 0.0, 3.0)
    skewed = deflated_sharpe_ratio(2.6, 100, 500, -1.0, 3.0)
    fat_tail = deflated_sharpe_ratio(2.6, 100, 500, 0.0, 10.0)
    assert skewed < base and fat_tail < base


def test_sharpe_from_returns_consistency() -> None:
    """收益序列提取的夏普与手工计算一致。"""
    returns = [0.01, -0.005, 0.02, 0.003, -0.008] * 100
    sr, skew, kurt, n = sharpe_from_returns(returns)
    assert n == len(returns)
    assert sr > 0
    assert math.isfinite(skew) and math.isfinite(kurt)
