"""到期收益与组合盈亏。

合约乘数从合约主表读取；净权利金为正表示净收入，用于计算到期净损益。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Leg:
    """组合中的一条腿。"""

    is_call: bool
    strike: float
    premium: float
    quantity: int
    multiplier: float = 10000.0

    def __post_init__(self) -> None:
        if self.strike <= 0:
            raise ValueError("strike 必须为正")
        if self.multiplier <= 0:
            raise ValueError("multiplier 必须为正")


@dataclass(frozen=True)
class Position:
    """策略在某标的价格下的盈亏。"""

    spot: np.ndarray
    payoff: np.ndarray
    net_credit: float


def _leg_payoff(leg: Leg, spot: np.ndarray) -> np.ndarray:
    intrinsic = np.maximum(spot - leg.strike, 0.0) if leg.is_call else np.maximum(
        leg.strike - spot, 0.0
    )
    return leg.quantity * leg.multiplier * (intrinsic - leg.premium)


def strategy_payoff(legs: list[Leg], spot: np.ndarray) -> Position:
    """计算组合到期损益。

    Args:
        legs: 组合腿，quantity 为带符号数量，正为买入、负为卖出。
        spot: 到期标的价格数组。

    Returns:
        各价格下的组合盈亏与净权利金。
    """
    if not legs:
        raise ValueError("legs 不能为空")
    prices = np.asarray(spot, dtype=float)
    payoff = np.zeros_like(prices)
    net_credit = 0.0
    for leg in legs:
        payoff = payoff + _leg_payoff(leg, prices)
        net_credit += -leg.quantity * leg.premium * leg.multiplier
    return Position(spot=prices, payoff=payoff, net_credit=net_credit)
