"""期权链、统计、组合收益测试。"""

from __future__ import annotations

import numpy as np
import pytest

from optionlab.analytics.chain import build_chain
from optionlab.analytics.stats import put_call_ratio
from optionlab.strategy.payoff import Leg, strategy_payoff


def test_chain_pairs_call_and_put(synthetic_option_data: tuple) -> None:
    _, contracts, daily = synthetic_option_data
    chain = build_chain(contracts, daily, "20260924")
    assert len(chain) == 1
    assert chain.loc[0, "strike"] == 3.0
    assert chain.loc[0, "认购_settle"] == pytest.approx(0.45)
    assert chain.loc[0, "认沽_settle"] == pytest.approx(0.09)


def test_chain_filters_zero_liquidity(synthetic_option_data: tuple) -> None:
    _, contracts, daily = synthetic_option_data
    daily.loc[0, "vol"] = 0.0
    chain = build_chain(contracts, daily, "20260924")
    # 认购被过滤，认沽仍保留；不把整行丢弃
    assert len(chain) == 1
    assert "认购_settle" not in chain.columns
    assert chain.loc[0, "认沽_settle"] == pytest.approx(0.09)


def test_chain_missing_date_returns_empty(synthetic_option_data: tuple) -> None:
    _, contracts, daily = synthetic_option_data
    chain = build_chain(contracts, daily, "20260925")
    assert chain.empty


def test_put_call_ratio(synthetic_option_data: tuple) -> None:
    _, contracts, daily = synthetic_option_data
    result = put_call_ratio(daily, contracts)
    assert result.loc[0, "volume_pcr"] == pytest.approx(2.0)
    assert result.loc[0, "oi_pcr"] == pytest.approx(1.2)


def test_long_call_payoff() -> None:
    legs = [Leg(is_call=True, strike=100.0, premium=5.0, quantity=1, multiplier=1.0)]
    result = strategy_payoff(legs, np.array([90.0, 100.0, 110.0]))
    assert result.payoff.tolist() == pytest.approx([-5.0, -5.0, 5.0])
    assert result.net_credit == pytest.approx(-5.0)


def test_empty_legs_rejected() -> None:
    with pytest.raises(ValueError, match="legs"):
        strategy_payoff([], np.array([100.0]))
