"""Greeks 解析值校验。"""

from __future__ import annotations

import pytest

from optionlab.analytics.greeks import greeks


def test_call_delta_range() -> None:
    value = greeks(100, 100, 1.0, 0.05, 0.2, True)
    assert value.delta is not None
    assert 0.5 < value.delta < 0.8


def test_put_delta_is_negative() -> None:
    call = greeks(100, 100, 1.0, 0.05, 0.2, True)
    put = greeks(100, 100, 1.0, 0.05, 0.2, False)
    assert call.delta is not None and put.delta is not None
    assert put.delta < 0 < call.delta


def test_gamma_and_vega_positive() -> None:
    value = greeks(100, 100, 1.0, 0.05, 0.2, True)
    assert value.gamma is not None and value.gamma > 0
    assert value.vega is not None and value.vega > 0


def test_missing_rate_returns_empty_greeks() -> None:
    value = greeks(100, 100, 1.0, None, 0.2, True)
    assert value.delta is None and value.gamma is None and value.vega is None


def test_theta_is_per_day() -> None:
    value = greeks(100, 100, 1.0, 0.05, 0.2, True)
    assert value.theta is not None
    assert value.theta == pytest.approx(-0.0175, abs=0.005)
