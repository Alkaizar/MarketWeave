"""隐含波动率反解（二分法）。"""

from __future__ import annotations

import math

from .pricing import _norm_pdf, black_scholes_price


def implied_volatility(
    market_price: float,
    spot: float,
    strike: float,
    time_to_expiry: float,
    rate: float | None,
    is_call: bool,
    dividend_yield: float | None = None,
    max_iv: float = 5.0,
    tolerance: float = 1e-8,
    max_iterations: int = 200,
) -> float | None:
    """用二分法反解隐含波动率。

    Args:
        market_price: 市场价，使用结算价或收盘价，由调用方决定。
        spot: 标的价格。
        strike: 行权价。
        time_to_expiry: 剩余年化期限。
        rate: 无风险利率；为空则不计算。
        is_call: True 为认购。
        dividend_yield: 连续分红率。
        max_iv: 波动率搜索上限，超出视为无效。
        tolerance: 价格收敛容差。
        max_iterations: 最大迭代次数。

    Returns:
        隐含波动率；无法反解时返回 None，不返回估计值。
    """
    if rate is None or market_price is None or spot <= 0 or strike <= 0:
        return None
    if time_to_expiry <= 0 or market_price <= 0:
        return None

    q = _optional_dividend(dividend_yield)
    intrinsic = (
        max(spot * math.exp(-q * time_to_expiry) - strike, 0.0)
        if is_call
        else max(
            strike * math.exp(-rate * time_to_expiry)
            - spot * math.exp(-q * time_to_expiry),
            0.0,
        )
    )
    if market_price <= intrinsic:
        return None

    low, high = 0.0, max_iv
    price_low = black_scholes_price(
        spot, strike, time_to_expiry, rate, low, is_call, dividend_yield
    )
    price_high = black_scholes_price(
        spot, strike, time_to_expiry, rate, high, is_call, dividend_yield
    )
    if price_low is None or price_high is None or market_price > price_high:
        return None

    for _ in range(max_iterations):
        mid = (low + high) / 2.0
        price_mid = black_scholes_price(
            spot, strike, time_to_expiry, rate, mid, is_call, dividend_yield
        )
        if price_mid is None:
            return None
        if abs(price_mid - market_price) < tolerance:
            return mid
        if price_mid < market_price:
            low = mid
        else:
            high = mid
    return None


def vega(
    spot: float,
    strike: float,
    time_to_expiry: float,
    rate: float | None,
    volatility: float,
    dividend_yield: float | None = None,
) -> float | None:
    """期权 Vega，用于 Greeks 与 IV 灵敏度说明。"""
    if rate is None or spot <= 0 or strike <= 0 or time_to_expiry <= 0:
        return None
    q = _optional_dividend(dividend_yield)
    d1 = (math.log(spot / strike) + (rate - q + 0.5 * volatility**2) * time_to_expiry) / (
        volatility * math.sqrt(time_to_expiry)
    )
    return spot * math.exp(-q * time_to_expiry) * _norm_pdf(d1) * math.sqrt(time_to_expiry)


def _optional_dividend(dividend_yield: float | None) -> float:
    return 0.0 if dividend_yield is None else dividend_yield
