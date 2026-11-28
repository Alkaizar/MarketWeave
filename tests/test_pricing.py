"""定价与反解的解析值校验。"""

from __future__ import annotations

import pytest

from optionlab.analytics.iv import implied_volatility, vega
from optionlab.analytics.pricing import black_scholes_price


def test_at_the_money_call_has_known_value() -> None:
    """S=K=100, r=5%, T=1, sigma=20% 的经典参考值。"""
    price = black_scholes_price(
        spot=100.0,
        strike=100.0,
        time_to_expiry=1.0,
        rate=0.05,
        volatility=0.2,
        is_call=True,
    )
    assert price is not None
    assert price == pytest.approx(10.4506, abs=1e-3)


def test_put_call_parity() -> None:
    """欧式平价关系：C - P = S*exp(-qT) - K*exp(-rT)。"""
    call = black_scholes_price(100, 95, 0.5, 0.03, 0.25, True, 0.01)
    put = black_scholes_price(100, 95, 0.5, 0.03, 0.25, False, 0.01)
    assert call is not None and put is not None
    lhs = call - put
    rhs = 100 * __import__("math").exp(-0.01 * 0.5) - 95 * __import__("math").exp(
        -0.03 * 0.5
    )
    assert lhs == pytest.approx(rhs, abs=1e-8)


def test_missing_rate_returns_none() -> None:
    """利率缺失时不返回估计值。"""
    price = black_scholes_price(100, 100, 1.0, None, 0.2, True)
    assert price is None


def test_iv_round_trip() -> None:
    """用理论价反解 IV，应回到原始波动率。"""
    target_iv = 0.23
    market = black_scholes_price(2.0, 2.1, 0.25, 0.02, target_iv, True, 0.0)
    assert market is not None
    recovered = implied_volatility(
        market_price=market,
        spot=2.0,
        strike=2.1,
        time_to_expiry=0.25,
        rate=0.02,
        is_call=True,
        dividend_yield=0.0,
    )
    assert recovered is not None
    assert recovered == pytest.approx(target_iv, abs=1e-6)


def test_iv_below_intrinsic_returns_none() -> None:
    """低于内在价值的市场价无法反解，返回 None。"""
    result = implied_volatility(
        market_price=0.1,
        spot=2.0,
        strike=1.5,
        time_to_expiry=0.25,
        rate=0.02,
        is_call=True,
    )
    assert result is None


def test_vega_positive() -> None:
    value = vega(100, 100, 1.0, 0.05, 0.2)
    assert value is not None and value > 0
