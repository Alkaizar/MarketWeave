"""状态一致性回归测试：现金/担保/权益在各离场路径上的正确性。"""

from __future__ import annotations

import pandas as pd
import pytest

from optionlab.backtest.contracts import available_contracts
from optionlab.backtest.costs import TradeCost
from optionlab.backtest.strategies.short_put import Contract, Position, ShortPutStrategy
from tests.backtest.test_engine import _config

pytestmark = pytest.mark.realdata
def _position(collateral: float = 200000.0) -> Position:
    contract = Contract(
        ts_code="TEST.SZ",
        exercise_price=2.3,
        multiplier=10000.0,
        maturity_date=pd.Timestamp("2026-12-30"),
        settle=0.05,
        volume=100.0,
        open_interest=100.0,
        is_standard=True,
        call_put="P",
    )
    return Position(
        contract=contract,
        contracts_count=1,
        entry_date=pd.Timestamp("2026-09-01"),
        entry_premium=5000.0,
        collateral=collateral,
    )


def test_no_candidates_releases_collateral_exactly_once() -> None:
    """无候选合约离场：担保恰好释放一次，不 double-release。"""
    strategy = ShortPutStrategy(_config())
    pos = _position()
    strategy.position = pos
    strategy.cash = 800000.0
    close_cost = 50000.0
    tx_cost = TradeCost(fee=20.0, slippage=0.0)

    # 模拟 roll_position 里已释放担保、无候选合约后调用 finalize
    strategy.cash += pos.collateral - close_cost - tx_cost.total
    strategy._finalize_no_roll(pos, pd.Timestamp("2026-12-01"), close_cost, tx_cost)

    assert strategy.position is None
    # 800000 + (200000 - 50000 - 20) = 949980
    assert strategy.cash == pytest.approx(949980.0)
    assert len(strategy.trades) == 1
    assert strategy.trades[0].pnl == pytest.approx(5000.0 - 50000.0 - 20.0)


def test_finalize_no_roll_itself_does_not_release_collateral() -> None:
    """_finalize_no_roll 本身不释放担保——由调用方负责，避免重复。"""
    strategy = ShortPutStrategy(_config())
    pos = _position()
    strategy.position = pos
    strategy.cash = 800000.0

    strategy._finalize_no_roll(
        pos, pd.Timestamp("2026-12-01"), 50000.0, TradeCost(fee=20.0, slippage=0.0)
    )

    assert strategy.position is None
    assert strategy.cash == 800000.0  # 未被改动


def test_available_contracts_empty_frame_has_columns() -> None:
    """无期权日线时返回带列的空帧，调用方 frame["ts_code"] 不崩。"""
    daily = pd.DataFrame(
        {"ts_code": ["A.SZ"], "trade_date": [pd.Timestamp("2026-01-01")], "settle": [0.1]}
    )
    contracts = pd.DataFrame(
        {"ts_code": ["A.SZ"], "maturity_date": [pd.Timestamp("2026-02-01")]}
    )
    etf = pd.DataFrame(
        {"date": [pd.Timestamp("2026-01-01")], "pre_close": [2.0]}
    )
    frame = available_contracts(
        daily, contracts, pd.Timestamp("2026-01-05"), "P", 0.0001, 1.0, 1.0, etf
    )
    assert frame.empty
    assert "ts_code" in frame.columns  # 不会 KeyError


def test_open_position_skips_when_all_roll_dates_passed() -> None:
    """所有到期月的移仓日都已过时不开仓——否则永远等不到移仓日。"""
    strategy = ShortPutStrategy(_config())
    strategy.roll_dates = {pd.Timestamp("2026-03-18"): pd.Timestamp("2026-03-25")}
    # _available 会被调用，但即使有合约也不应开仓
    strategy._available = lambda date: pd.DataFrame(  # type: ignore[method-assign]
        {
            "ts_code": ["X.SZ"],
            "maturity_date": [pd.Timestamp("2026-03-25")],
            "exercise_price": [2.3],
            "settle": [0.05],
        }
    )
    cash_before = strategy.cash

    strategy.open_position(pd.Timestamp("2026-03-19"), 2.3)

    assert strategy.position is None
    assert strategy.cash == cash_before


def test_close_final_position_uses_cached_settle_when_row_missing() -> None:
    """期末平仓时当日行情缺失，按最近结算价兜底而非 0 成本。"""
    strategy = ShortPutStrategy(_config())
    pos = _position()
    strategy.position = pos
    strategy.cash = 800000.0
    # 历史结算价：0.05/份（截至当日），验证只取过去数据
    strategy._settle_history = {
        "TEST.SZ": pd.Series([0.05], index=[pd.Timestamp("2026-12-29")])
    }

    # _available 返回空帧（当日无有效行情）
    strategy._available = lambda date: pd.DataFrame(  # type: ignore[method-assign]
        columns=["ts_code", "maturity_date", "exercise_price", "settle"]
    )
    strategy.close_final_position(pd.Timestamp("2026-12-30"))

    # 兜底 close_cost = 0.05 * 10000 * 1 = 500
    assert strategy.position is None
    assert strategy.cash == pytest.approx(800000.0 + 200000.0 - 500.0 - 2.0)
    assert strategy.trades[0].close_cost == pytest.approx(500.0)


def test_settle_fallback_never_uses_future_price() -> None:
    """兜底价不得使用当日之后的价格（前视偏差）。"""
    strategy = ShortPutStrategy(_config())
    strategy._settle_history = {
        "TEST.SZ": pd.Series(
            [0.03, 0.99],
            index=[pd.Timestamp("2026-01-01"), pd.Timestamp("2027-01-01")],
        )
    }
    price = strategy._settle_fallback("TEST.SZ", pd.Timestamp("2026-06-01"))
    assert price == pytest.approx(0.03)  # 不是 0.99（未来价）


def test_realized_pnl_equals_sum_of_trade_pnl() -> None:
    """全样本：realized_pnl 与逐笔 pnl 之和一致（开仓成本已计入）。"""
    from optionlab.backtest import load_backtest_config, run_backtest

    result = run_backtest(load_backtest_config())
    assert result.performance.realized_pnl == pytest.approx(
        sum(t.pnl for t in result.strategy.trades), abs=1.0
    )


def test_open_position_excludes_roll_day_itself() -> None:
    """移仓日当天不再开该月合约（严格 > 而非 >=）。"""
    strategy = ShortPutStrategy(_config())
    d = pd.Timestamp("2026-03-18")
    strategy.roll_dates = {d: pd.Timestamp("2026-03-25")}
    strategy._available = lambda date: pd.DataFrame(  # type: ignore[method-assign]
        {
            "ts_code": ["X.SZ"],
            "maturity_date": [pd.Timestamp("2026-03-25")],
            "exercise_price": [2.3],
            "settle": [0.05],
        }
    )

    strategy.open_position(d, 2.3)

    assert strategy.position is None
