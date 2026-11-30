"""合约选择与净贷记滚仓单测（合成数据）。"""

from __future__ import annotations

import itertools

import pandas as pd
import pytest

from optionlab.backtest.contracts import (
    Contract,
    is_standard,
    select_atm,
    select_roll,
    target_expiry,
)


def _frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def test_is_standard() -> None:
    assert is_standard("159915沽3月2100", 10000.0)
    assert not is_standard("300ETF沽1月4540A", 10132.0)
    assert not is_standard("159915沽3月2100", 10132.0)


def test_select_atm_prefers_otm_on_tie() -> None:
    """等距时取 OTM（虚值，K < S for put）。"""
    frame = _frame(
        [
            {
                "ts_code": "LOW",
                "name": "沽2100",
                "call_put": "P",
                "exercise_price": 2.10,
                "opt_multiplier": 10000.0,
                "maturity_date": pd.Timestamp("2026-03-25"),
                "settle": 0.05,
                "vol": 100.0,
                "oi": 500.0,
            },
            {
                "ts_code": "HIGH",
                "name": "沽2300",
                "call_put": "P",
                "exercise_price": 2.30,
                "opt_multiplier": 10000.0,
                "maturity_date": pd.Timestamp("2026-03-25"),
                "settle": 0.10,
                "vol": 100.0,
                "oi": 800.0,
            },
        ]
    )
    chosen = select_atm(frame, spot=2.20, tie_break="otm")
    assert chosen is not None
    assert chosen.ts_code == "LOW"
    assert chosen.exercise_price == 2.10


def test_select_atm_prefers_standard_contract() -> None:
    """标准合约优先于分红调整合约。"""
    frame = _frame(
        [
            {
                "ts_code": "ADJ",
                "name": "沽2190A",
                "call_put": "P",
                "exercise_price": 2.19,
                "opt_multiplier": 10132.0,
                "maturity_date": pd.Timestamp("2026-03-25"),
                "settle": 0.06,
                "vol": 100.0,
                "oi": 900.0,
            },
            {
                "ts_code": "STD",
                "name": "沽2200",
                "call_put": "P",
                "exercise_price": 2.20,
                "opt_multiplier": 10000.0,
                "maturity_date": pd.Timestamp("2026-03-25"),
                "settle": 0.05,
                "vol": 100.0,
                "oi": 500.0,
            },
        ]
    )
    chosen = select_atm(frame, spot=2.20, prefer_standard=True)
    assert chosen is not None
    assert chosen.ts_code == "STD"


def test_select_atm_empty() -> None:
    assert select_atm(pd.DataFrame(), spot=2.0) is None


def test_select_roll_credit_achievable() -> None:
    """净贷记可达：Roll Up and Out，提高行权价凑足权利金。"""
    frame = _frame(
        [
            {
                "ts_code": "K180",
                "name": "沽1800",
                "call_put": "P",
                "exercise_price": 1.80,
                "opt_multiplier": 10000.0,
                "maturity_date": pd.Timestamp("2026-04-23"),
                "settle": 0.0100,
                "vol": 100.0,
                "oi": 500.0,
            },
            {
                "ts_code": "K205",
                "name": "沽2050",
                "call_put": "P",
                "exercise_price": 2.05,
                "opt_multiplier": 10000.0,
                "maturity_date": pd.Timestamp("2026-04-23"),
                "settle": 0.1828,
                "vol": 100.0,
                "oi": 500.0,
            },
        ]
    )
    # 平仓成本 30000 元，权益 100 万：K=2.05 每张担保 20500
    # 下限 30% = 14 张，上限 80% = 39 张；需 17 张（17×1828=31076 ≥ 30000）
    contract, count = select_roll(
        frame, spot=1.87, close_cost=30000.0, collateral_budget=1000000.0
    )
    assert contract is not None
    assert contract.exercise_price == 2.05
    assert count >= 14
    assert contract.premium_per_contract * count >= 30000.0


def test_select_roll_credit_not_achievable() -> None:
    """净贷记不可达：返回 None。"""
    frame = _frame(
        [
            {
                "ts_code": "K180",
                "name": "沽1800",
                "call_put": "P",
                "exercise_price": 1.80,
                "opt_multiplier": 10000.0,
                "maturity_date": pd.Timestamp("2026-04-23"),
                "settle": 0.0010,
                "vol": 100.0,
                "oi": 500.0,
            }
        ]
    )
    contract, count = select_roll(
        frame, spot=1.87, close_cost=600000.0, collateral_budget=400000.0
    )
    assert contract is None
    assert count == 0


def test_target_expiry_next_month() -> None:
    expiries = [
        pd.Timestamp("2026-03-25"),
        pd.Timestamp("2026-04-23"),
        pd.Timestamp("2026-06-25"),
    ]
    target = target_expiry(expiries, pd.Timestamp("2026-03-25"))
    assert target == pd.Timestamp("2026-04-23")


def test_contract_properties() -> None:
    c = Contract(
        ts_code="X",
        exercise_price=2.0,
        multiplier=10000.0,
        maturity_date=pd.Timestamp("2026-04-23"),
        settle=0.05,
        volume=100.0,
        open_interest=500.0,
        is_standard=True,
    )
    assert c.premium_per_contract == 500.0
    assert c.collateral_per_contract == 20000.0
    assert c.moneyness(2.2) == pytest.approx(2.0 / 2.2 - 1.0)


def test_resolve_floor_band() -> None:
    """band 模式：价格越高下限越低，含冗余档位。"""
    from optionlab.backtest.config import DynamicFloorParams
    from optionlab.backtest.contracts import resolve_floor

    config = DynamicFloorParams(
        enabled=True,
        mode="band",
        bands=[
            {"upper": 1.0, "ratio": 0.35},
            {"upper": 1.5, "ratio": 0.30},
            {"upper": 2.0, "ratio": 0.25},
            {"upper": 4.0, "ratio": 0.05},
            {"upper": 999.0, "ratio": 0.0},
        ],
        formula_k=0.5,
    )
    assert resolve_floor(0.8, config) == 0.35
    assert resolve_floor(1.7, config) == 0.25
    assert resolve_floor(4.2, config) == 0.0


def test_resolve_floor_formula() -> None:
    """formula 模式：floor(K/P*100)/100。"""
    from optionlab.backtest.config import DynamicFloorParams
    from optionlab.backtest.contracts import resolve_floor

    config = DynamicFloorParams(enabled=True, mode="formula", formula_k=0.5)
    assert resolve_floor(2.0, config) == 0.25
    assert resolve_floor(4.0, config) == 0.12


def test_resolve_floor_function_forms() -> None:
    """函数族：单一表达式、单调递减、值域有界、公式正确。"""
    import math

    import pytest

    from optionlab.backtest.config import DynamicFloorParams
    from optionlab.backtest.contracts import resolve_floor

    common = dict(enabled=True, mode="formula", formula_ref=2.0, formula_c=0.4,
                  formula_lambda=1.0, formula_alpha=1.5, formula_x0=1.0)
    xs = [0.5, 1.0, 2.0, 4.0, 8.0]
    for kind in ("rational", "exponential", "power", "logistic", "gompertz", "probit"):
        cfg = DynamicFloorParams(formula_type=kind, **common)
        vals = [resolve_floor(x, cfg) for x in xs]
        assert all(a >= b for a, b in itertools.pairwise(vals)), kind
        assert all(0 <= v <= 0.4 for v in vals), kind

    # 公式逐点核对
    cfg = DynamicFloorParams(formula_type="exponential", **common)
    assert resolve_floor(2.0, cfg) == pytest.approx(0.4 * math.exp(-1.0))
    cfg = DynamicFloorParams(formula_type="power", **common)
    assert resolve_floor(2.0, cfg) == pytest.approx(0.4 / 2 ** 1.5)
    cfg = DynamicFloorParams(formula_type="logistic", **common)
    assert resolve_floor(2.0, cfg) == pytest.approx(0.4 / (1 + math.exp(0)))
    cfg = DynamicFloorParams(formula_type="constant", **common)
    assert resolve_floor(6.0, cfg) == 0.4
    cfg = DynamicFloorParams(formula_type="gompertz", **common)
    assert resolve_floor(2.0, cfg) == pytest.approx(0.4 * math.exp(-1.0))
    cfg = DynamicFloorParams(formula_type="probit", **common)
    assert resolve_floor(2.0, cfg) == pytest.approx(0.4 * 0.5)


def test_resolve_count() -> None:
    """按价格定张数：区间查表，未启用返回 None。"""
    from optionlab.backtest.config import CountBandParams, CountByPriceParams
    from optionlab.backtest.contracts import resolve_count

    config = CountByPriceParams(
        enabled=True,
        bands=[CountBandParams(upper=u, count=c) for u, c in [(2.0, 30), (3.0, 15), (999.0, 5)]],
    )
    assert resolve_count(1.8, config) == 30
    assert resolve_count(2.5, config) == 15
    assert resolve_count(5.0, config) == 5
    config.enabled = False
    assert resolve_count(1.8, config) is None


def test_collateral_uses_sse_margin_formula() -> None:
    """保证金按上交所 ETF 认沽期权公式，不是名义市值 K×乘数。"""
    import pandas as pd

    from optionlab.backtest.contracts import Contract

    contract = Contract(
        ts_code="X",
        exercise_price=2.30,
        multiplier=10000.0,
        maturity_date=pd.Timestamp("2026-12-23"),
        settle=0.04,
        volume=10.0,
        open_interest=10.0,
        is_standard=True,
        pre_settle=0.05,
        spot_pre_close=2.35,
    )
    # 认沽虚值 = max(2.35-2.30, 0) = 0.05
    # min[0.05+max(0.12*2.35-0.05, 0.07*2.30), 2.30] * 10000
    expected = min(0.05 + max(0.12 * 2.35 - 0.05, 0.07 * 2.30), 2.30) * 10000
    assert contract.collateral_per_contract == pytest.approx(expected)
    assert contract.collateral_per_contract < 2.30 * 10000  # 明显低于名义市值


def test_collateral_falls_back_to_notional() -> None:
    """缺少 pre_settle/spot_pre_close 时退化为名义市值（合成数据兼容）。"""
    import pandas as pd

    from optionlab.backtest.contracts import Contract

    contract = Contract(
        ts_code="X",
        exercise_price=2.30,
        multiplier=10000.0,
        maturity_date=pd.Timestamp("2026-12-23"),
        settle=0.04,
        volume=10.0,
        open_interest=10.0,
        is_standard=True,
    )
    assert contract.collateral_per_contract == pytest.approx(2.30 * 10000)


def test_margin_buffer_applied() -> None:
    """券商保证金上浮：margin_buffer=0.2 时在交易所标准上乘 1.2。"""
    import pandas as pd

    from optionlab.backtest.contracts import Contract

    base = dict(
        ts_code="X",
        exercise_price=2.30,
        multiplier=10000.0,
        maturity_date=pd.Timestamp("2026-12-23"),
        settle=0.04,
        volume=10.0,
        open_interest=10.0,
        is_standard=True,
        pre_settle=0.05,
        spot_pre_close=2.35,
    )
    plain = Contract(**base)
    buffered = Contract(**base, margin_buffer=0.2)
    assert buffered.collateral_per_contract == pytest.approx(
        plain.collateral_per_contract * 1.2
    )
