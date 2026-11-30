"""参数平原分析单测：孤峰检测与平原宽度。"""

from __future__ import annotations

import pytest

from optionlab.backtest.plateau import analyze_plateau


def _pt(a: float, b: float, calmar: float) -> dict:
    return {"base": a, "decay": b, "calmar": calmar, "ret": calmar * 0.1, "dd": -0.05}


def test_wide_plateau_not_spike() -> None:
    """平原：大量点的卡玛接近最优，邻域也高。"""
    points = [_pt(a / 10, b / 10, 2.0 - abs(a - 5) * 0.05 - abs(b - 5) * 0.05)
              for a in range(11) for b in range(11)]
    stats = analyze_plateau("dynamic_floor", points, ("base", "decay"))
    assert stats.plateau_width > 0.5
    assert not stats.is_spike
    assert stats.score > 0.4


def test_lone_spike_detected() -> None:
    """孤峰：单点极高、四邻极低。"""
    points = [_pt(a / 10, b / 10, 0.2) for a in range(11) for b in range(11)]
    points[60] = _pt(0.5, 0.5, 5.0)  # 唯一尖峰
    stats = analyze_plateau("count_by_price", points, ("base", "decay"))
    assert stats.plateau_width < 0.2
    assert stats.neighbor_stability < 0.65
    assert stats.is_spike
    assert stats.score < 0.2


def test_1d_grid() -> None:
    """一维网格（固定比例）也能分析。"""
    points = [{"ratio": r / 100, "calmar": 1.0 - abs(r - 20) * 0.02,
               "ret": 0.1, "dd": -0.05} for r in range(5, 51, 5)]
    stats = analyze_plateau("fixed_ratio", points, ("ratio",))
    assert stats.n_points == 10
    assert stats.best_params["ratio"] == pytest.approx(0.2)
    assert not stats.is_spike
