"""测试公共夹具：全部使用合成数据，不读取 data/ 下的原始 CSV。"""

from __future__ import annotations

import pandas as pd
import pytest


@pytest.fixture
def synthetic_option_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """构造三张最小可校验的表。"""
    trade_day = pd.Timestamp("2026-09-24")
    maturity = pd.Timestamp("2026-10-28")

    etf = pd.DataFrame(
        {
            "ts_code": ["159915.SZ"],
            "date": [trade_day],
            "open": [2.0],
            "high": [2.1],
            "low": [1.9],
            "close": [2.0],
            "pre_close": [1.98],
            "change": [0.02],
            "pct_chg": [1.0],
            "vol": [1000.0],
            "amount": [2000.0],
            "symbol": ["159915"],
        }
    )
    contracts = pd.DataFrame(
        {
            "ts_code": ["C1", "P1"],
            "symbol": ["159915C2610M3000", "159915P2610M3000"],
            "exchange": ["SZSE", "SZSE"],
            "name": ["认购", "认沽"],
            "per_unit": [10000.0, 10000.0],
            "opt_code": ["OP159915.SZ", "OP159915.SZ"],
            "opt_type": ["ETF期权", "ETF期权"],
            "call_put": ["C", "P"],
            "exercise_type": ["欧式", "欧式"],
            "exercise_price": [3.0, 3.0],
            "opt_multiplier": [10000.0, 10000.0],
            "s_month": ["202610", "202610"],
            "maturity_date": [maturity, maturity],
            "list_price": [0.5, 0.1],
            "list_date": [pd.Timestamp("2026-01-01")] * 2,
            "delist_date": [maturity, maturity],
            "last_edate": [maturity, maturity],
            "last_ddate": [maturity, maturity],
            "quote_unit": ["人民币元", "人民币元"],
            "min_price_chg": [0.0001, 0.0001],
        }
    )
    daily = pd.DataFrame(
        {
            "ts_code": ["C1", "P1"],
            "trade_date": [trade_day, trade_day],
            "exchange": ["SZSE", "SZSE"],
            "pre_settle": [0.45, 0.08],
            "pre_close": [0.45, 0.08],
            "open": [0.46, 0.09],
            "high": [0.47, 0.10],
            "low": [0.44, 0.07],
            "close": [0.45, 0.09],
            "settle": [0.45, 0.09],
            "vol": [100.0, 200.0],
            "amount": [10.0, 20.0],
            "oi": [500.0, 600.0],
        }
    )
    return etf, contracts, daily
