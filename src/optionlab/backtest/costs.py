"""交易成本模型。

中国 ETF 期权手续费按张计；滑点用权利金比例近似。
结算价成交假设下，滑点是保守估计而非实测值。
"""

from __future__ import annotations

from dataclasses import dataclass

from optionlab.backtest.config import CostParams


@dataclass(frozen=True)
class TradeCost:
    """单笔交易成本明细。"""

    fee: float
    slippage: float

    @property
    def total(self) -> float:
        return self.fee + self.slippage


def calculate_cost(
    premium_total: float,
    contracts: int,
    config: CostParams,
) -> TradeCost:
    """计算单边交易成本。

    Args:
        premium_total: 权利金总额（元）
        contracts: 张数
        config: 成本参数

    Returns:
        成本明细。
    """
    fee = config.fee_per_contract * contracts
    slippage = premium_total * config.slippage_pct
    return TradeCost(fee=fee, slippage=slippage)
