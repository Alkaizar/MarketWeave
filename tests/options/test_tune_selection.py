"""选优逻辑测试：平原解优先于高分孤峰（v2 逻辑）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "options"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import tune_function as tf  # noqa: E402


def test_plateau_beats_high_score_spike() -> None:
    """平原解（0.80）应胜过高分孤峰（0.90）。"""
    runs = [
        {"start": 0, "score": 0.90, "plateau": False, "neighbor_cv": 0.8},
        {"start": 1, "score": 0.80, "plateau": True, "neighbor_cv": 0.04},
    ]
    chosen, reason = tf.select_best_run(runs)
    assert reason == "plateau_first"
    assert chosen["start"] == 1
    assert chosen["score"] == pytest.approx(0.80)


def test_all_spikes_fallback_to_highest_score() -> None:
    """全是孤峰时退化为按分数选最高。"""
    runs = [
        {"start": 0, "score": 0.70, "plateau": False},
        {"start": 1, "score": 0.60, "plateau": False},
    ]
    chosen, reason = tf.select_best_run(runs)
    assert reason == "all_spikes_fallback"
    assert chosen["start"] == 0


def test_among_plateaus_pick_highest_score() -> None:
    """多个平原解时按分数取最高。"""
    runs = [
        {"start": 0, "score": 0.75, "plateau": True},
        {"start": 1, "score": 0.82, "plateau": True},
        {"start": 2, "score": 0.90, "plateau": False},
    ]
    chosen, reason = tf.select_best_run(runs)
    assert reason == "plateau_first"
    assert chosen["start"] == 1


def test_empty_runs_raises() -> None:
    with pytest.raises(ValueError, match="runs 为空"):
        tf.select_best_run([])
