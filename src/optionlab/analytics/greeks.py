"""Black-Scholes-Merton Greeks。

r 或 q 缺失时返回 None，调用方据此把指标留空。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .pricing import _norm_cdf, _norm_pdf


@dataclass(frozen=True)
class Greeks:
    """一阶与二阶风险指标。"""

    delta: float | None
    gamma: float | None
    vega: float | None
    theta: float | None
    rho: float | None


def greeks(
    spot: float,
    strike: float,
    time_to_expiry: float,
    rate: float | None,
    volatility: float,
    is_call: bool,
    dividend_yield: float | None = None,
) -> Greeks:
    """计算欧式期权 Greeks。

    Args:
        spot: 标的价格。
        strike: 行权价。
        time_to_expiry: 剩余年化期限。
        rate: 无风险利率；为空则不计算。
        volatility: 波动率。
        is_call: True 为认购。
        dividend_yield: 连续分红率。

    Returns:
        Greeks；任一前提缺失时各字段为 None。
    """
    empty = Greeks(None, None, None, None, None)
    if (
        rate is None
        or spot <= 0
        or strike <= 0
        or time_to_expiry <= 0
        or volatility <= 0
    ):
        return empty

    q = 0.0 if dividend_yield is None else dividend_yield
    sqrt_t = math.sqrt(time_to_expiry)
    d1 = (math.log(spot / strike) + (rate - q + 0.5 * volatility**2) * time_to_expiry) / (
        volatility * sqrt_t
    )
    d2 = d1 - volatility * sqrt_t
    pdf_d1 = _norm_pdf(d1)
    discount = math.exp(-rate * time_to_expiry)
    dividend_discount = math.exp(-q * time_to_expiry)

    delta = (
        math.exp(-q * time_to_expiry) * _norm_cdf(d1)
        if is_call
        else -math.exp(-q * time_to_expiry) * _norm_cdf(-d1)
    )
    gamma = dividend_discount * pdf_d1 / (spot * volatility * sqrt_t)
    vega = spot * dividend_discount * pdf_d1 * sqrt_t

    common_theta = -(spot * dividend_discount * pdf_d1 * volatility) / (2 * sqrt_t)
    if is_call:
        theta = (
            common_theta
            - rate * strike * discount * _norm_cdf(d2)
            + q * spot * dividend_discount * _norm_cdf(d1)
        ) / 365.0
        rho = strike * time_to_expiry * discount * _norm_cdf(d2) / 100.0
    else:
        theta = (
            common_theta
            + rate * strike * discount * _norm_cdf(-d2)
            - q * spot * dividend_discount * _norm_cdf(-d1)
        ) / 365.0
        rho = -strike * time_to_expiry * discount * _norm_cdf(-d2) / 100.0

    return Greeks(delta, gamma, vega, theta, rho)
