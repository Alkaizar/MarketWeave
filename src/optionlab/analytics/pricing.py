"""欧式期权定价（Black-Scholes-Merton）。

无风险利率与分红率由调用方提供；缺失时返回 None，不以估计值填充。
欧式分红以连续分红率 q 处理，标的远期 F = S * exp((r - q) * T)。
"""

from __future__ import annotations

import math


def black_scholes_price(
    spot: float,
    strike: float,
    time_to_expiry: float,
    rate: float | None,
    volatility: float,
    is_call: bool,
    dividend_yield: float | None = None,
) -> float | None:
    """欧式期权理论价。

    Args:
        spot: 标的价格 S。
        strike: 行权价 K。
        time_to_expiry: 剩余年化期限 T。
        rate: 无风险利率 r；为 None 时返回 None。
        volatility: 波动率 sigma。
        is_call: True 为认购，False 为认沽。
        dividend_yield: 连续分红率 q；为 None 时按 0 处理并视为显式假设。

    Returns:
        理论价；当输入缺失或数值非法时返回 None。

    Raises:
        ValueError: 标的价格或行权价非正。
    """
    if spot <= 0 or strike <= 0:
        raise ValueError("spot 与 strike 必须为正数")
    if rate is None or volatility is None or time_to_expiry < 0 or volatility < 0:
        return None

    q = 0.0 if dividend_yield is None else dividend_yield
    # sigma=0 时退化为确定性远期，价格为折现后的内在价值
    if time_to_expiry == 0 or volatility == 0:
        forward = spot * math.exp((rate - q) * time_to_expiry)
        intrinsic = max(forward - strike, 0.0) if is_call else max(strike - forward, 0.0)
        return intrinsic * math.exp(-rate * time_to_expiry)

    sqrt_t = math.sqrt(time_to_expiry)
    d1 = (math.log(spot / strike) + (rate - q + 0.5 * volatility**2) * time_to_expiry) / (
        volatility * sqrt_t
    )
    d2 = d1 - volatility * sqrt_t
    if is_call:
        price = spot * math.exp(-q * time_to_expiry) * _norm_cdf(d1) - strike * math.exp(
            -rate * time_to_expiry
        ) * _norm_cdf(d2)
    else:
        price = strike * math.exp(-rate * time_to_expiry) * _norm_cdf(-d2) - spot * math.exp(
            -q * time_to_expiry
        ) * _norm_cdf(-d1)
    return max(price, 0.0)


def _norm_cdf(x: float) -> float:
    """标准正态分布累积分布函数。"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    """标准正态分布概率密度函数。"""
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)
