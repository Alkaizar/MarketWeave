"""回测引擎与策略单测（合成数据）。"""

from __future__ import annotations

import pandas as pd
import pytest

from optionlab.backtest.config import BacktestConfig
from optionlab.backtest.costs import calculate_cost
from optionlab.backtest.engine import _roll_dates, _warn_cache_invalid
from optionlab.backtest.metrics import compute_performance
from optionlab.backtest.strategies.short_put import ShortPutStrategy


def _config() -> BacktestConfig:
    return BacktestConfig.model_validate(
        {
            "backtest": {
                "capital": 1000000.0,
                "symbol": "159915",
                "start": None,
                "end": None,
            },
            "strategy": {
                "collateral_ratio": 0.3,
                "max_collateral_ratio": 0.8,
                "entry_moneyness": "atm",
                "tie_break": "otm",
                "roll_days_before_expiry": 5,
                "target_month": "next",
                "allow_quarterly_fallback": True,
                "prefer_standard_contract": True,
                "hold_through_dividend": True,
                "net_credit_roll": {"enabled": True, "buffer": 0.0, "max_strike_steps": 12},
            },
            "costs": {"fee_per_contract": 2.0, "slippage_pct": 0.0},
            "filters": {
                "min_settle": 0.0001,
                "min_volume": 1.0,
                "min_open_interest": 1.0,
            },
            "output": {
                "trades": "outputs/backtest/trades.csv",
                "equity": "outputs/backtest/equity_curve.csv",
                "rolls": "outputs/backtest/roll_details.csv",
                "report": "outputs/backtest/report.md",
                "figure": "outputs/backtest/equity_curve.pdf",
            },
        }
    )


def test_cost_calculation() -> None:
    cost = calculate_cost(10000.0, 10, _config().costs)
    assert cost.fee == 20.0
    assert cost.slippage == 0.0
    assert cost.total == 20.0


def test_roll_dates_mapping() -> None:
    etf = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=30, freq="B")})
    contracts = pd.DataFrame({"maturity_date": [pd.Timestamp("2026-02-06")]})
    mapping = _roll_dates(etf, contracts, days=5)
    assert len(mapping) == 1
    roll_date, maturity = next(iter(mapping.items()))
    assert maturity == pd.Timestamp("2026-02-06")
    calendar = sorted(etf["date"])
    assert roll_date == pd.Timestamp(calendar[calendar.index(maturity) - 5])


def test_compute_performance() -> None:
    equity = pd.DataFrame(
        {
            "date": pd.date_range("2025-01-01", periods=10),
            "equity": [1000000, 1010000, 1005000, 1020000, 1030000,
                       1025000, 1040000, 1050000, 1060000, 1100000],
        }
    )
    trades = pd.DataFrame({"pnl": [10000.0, -5000.0], "net_roll_cash_flow": [500.0, -200.0]})
    perf = compute_performance(equity, trades, 1000000.0)
    assert perf.total_return == pytest.approx(0.10)
    assert perf.total_trades == 2
    assert perf.win_rate == pytest.approx(0.5)
    assert perf.net_roll_cash_flow == pytest.approx(300.0)
    assert perf.max_drawdown < 0


def test_strategy_initial_state() -> None:
    strategy = ShortPutStrategy(_config())
    assert strategy.cash == 1000000.0
    assert strategy.position is None
    assert strategy.equity == 1000000.0
    assert strategy.trades_frame().empty


def test_strategy_equity_updates_with_position() -> None:
    """权益 = 可用现金 + 冻结担保（Cash-Secured 口径）。"""
    strategy = ShortPutStrategy(_config())
    contract = type(
        "C",
        (),
        {
            "ts_code": "X",
            "exercise_price": 2.0,
            "multiplier": 10000.0,
            "maturity_date": pd.Timestamp("2026-04-23"),
            "collateral_per_contract": 20000.0,
            "premium_per_contract": 500.0,
        },
    )()
    from optionlab.backtest.strategies.short_put import Position

    strategy.position = Position(
        contract=contract,
        contracts_count=10,
        entry_date=pd.Timestamp("2026-03-19"),
        entry_premium=5000.0,
        collateral=200000.0,
    )
    assert strategy.equity == 1200000.0


def test_contract_count_respects_collateral_cap() -> None:
    """按价格定张数是保底，开仓张数不得超过 80% 保证金上限。"""
    from optionlab.backtest.config import CountBandParams

    config = _config()
    config.strategy.collateral_ratio = 0.2
    config.strategy.max_collateral_ratio = 0.8
    config.strategy.count_by_price.enabled = True
    config.strategy.count_by_price.bands = [
        CountBandParams(upper=2.0, count=100),  # 保底 100 张，远超上限
        CountBandParams(upper=999.0, count=10),
    ]
    strategy = ShortPutStrategy(config)
    # 每张担保 20000，equity 100 万 => 80% 上限 = 40 张
    assert strategy._contract_count(1.8, 20000.0) == 40
    # 低价区保底 10 张，远低于上限，取保底
    assert strategy._contract_count(3.0, 20000.0) == 10


def test_optional_risk_rules_default_off() -> None:
    """检索到的风控规则默认关闭，不影响基准回测。"""
    config = _config()
    assert config.strategy.exit_rules.enabled is False
    assert config.strategy.vol_filter.enabled is False
    assert config.strategy.strike_offset == 0


def test_cache_invalid_warns_with_rebuild_command() -> None:
    """缓存损坏必须显式告警并给出重建命令，不能静默降级到慢路径。"""
    with pytest.warns(RuntimeWarning, match="510300.*preprocess_option_data.*510300"):
        _warn_cache_invalid("510300", ValueError("bad parquet"))
