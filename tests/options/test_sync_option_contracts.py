"""合约主表同步的单元测试（不依赖网络与上交所接口）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
for _d in (ROOT / "scripts", ROOT / "scripts" / "options", ROOT / "scripts" / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import sync_option_contracts as sync  # noqa: E402

SSE_ROW = {
    "SECURITY_ID": "10012953", "CONTRACT_ID": "510300C2701M04500",
    "CONTRACT_SYMBOL": "300ETF购1月4500", "CALL_OR_PUT": "认购",
    "EXERCISE_PRICE": "4.500", "EXPIRE_DATE": "20270127",
    "EXERCISE_DATE": "20270127", "DELIVERY_DATE": "20270128",
    "END_DATE": "20270128", "START_DATE": "20261130",
    "CONTRACT_UNIT": "10000", "OPTION_TYPE": "E",
    "SETTL_PRICE": "0.0102", "DAILY_PRICE_DOWNLIMIT": "0.0001",
}


def test_to_master_row_maps_all_columns() -> None:
    """上交所字段完整映射到主表 20 列。"""
    row = sync.to_master_row(pd.Series(SSE_ROW))
    assert list(row) == sync.COLS
    assert row["ts_code"] == "10012953.SH"
    assert row["symbol"] == "510300C2701M04500"
    assert row["opt_code"] == "OP510300.SH"
    assert row["s_month"] == "202701"
    assert row["call_put"] == "C"
    assert row["exercise_price"] == 4.5
    assert row["opt_multiplier"] == 10000.0
    assert row["maturity_date"] == 20270127
    assert row["exercise_type"] == "欧式"


def test_to_master_row_put() -> None:
    """认沽映射为 P。"""
    r = dict(SSE_ROW, SECURITY_ID="10012954", CONTRACT_ID="510300P2701M04500",
             CONTRACT_SYMBOL="300ETF沽1月4500", CALL_OR_PUT="认沽")
    assert sync.to_master_row(pd.Series(r))["call_put"] == "P"


def test_symbol_to_underlying() -> None:
    assert sync.symbol_to_underlying("510300C2701M04500") == "510300"
    assert sync.symbol_to_underlying("159915P2612M02350") == "159915"
    assert sync.symbol_to_underlying("bad") is None


def test_szse_row_from_snapshot() -> None:
    """深市合约从新浪快照元数据构造主表行（无需深交所接口）。"""
    row = sync.szse_row_from_snapshot("159915", pd.Series({
        "ts_code": "90008667.SZ", "_strike": "2.4500",
        "_name": "创业板ETF购1月2450", "_expiry": "2027-01-27",
    }))
    assert row is not None
    assert list(row) == sync.COLS
    assert row["ts_code"] == "90008667.SZ"
    assert row["symbol"] == "159915C2701M002450"
    assert row["call_put"] == "C"
    assert row["exercise_price"] == 2.45
    assert row["maturity_date"] == 20270127
    assert row["list_price"] == 0.0  # 快照无挂牌价，不伪造


def test_szse_row_from_snapshot_put() -> None:
    row = sync.szse_row_from_snapshot("159915", pd.Series({
        "ts_code": "90008668.SZ", "_strike": "2.4500",
        "_name": "创业板ETF沽1月2450", "_expiry": "2027-01-27",
    }))
    assert row is not None
    assert row["call_put"] == "P"
    assert row["symbol"] == "159915P2701M002450"


def test_szse_row_incomplete_metadata_returns_none() -> None:
    """上交所合约在快照里元数据为空 → 返回 None（不伪造，走告警）。"""
    row = sync.szse_row_from_snapshot("510300", pd.Series({
        "ts_code": "10012845.SH", "_strike": "0.0000",
        "_name": "", "_expiry": "2026-12-23",
    }))
    assert row is None


def test_snapshot_fallback_rejects_missing_or_wrong_exchange() -> None:
    valid = {
        "ts_code": "90008667.SZ", "_strike": 2.45,
        "_name": "创业板ETF购1月2450", "_expiry": "2027-01-27",
    }
    for changes in (
        {"ts_code": "10012845.SH"}, {"_name": float("nan")},
        {"_strike": float("nan")}, {"_expiry": "bad"}, {"_name": "未知"},
    ):
        assert sync.szse_row_from_snapshot("159915", pd.Series(valid | changes)) is None


def test_snapshot_fallback_accepts_numeric_expiry() -> None:
    row = sync.szse_row_from_snapshot("159915", pd.Series({
        "ts_code": "90008667.SZ", "_strike": 2.45,
        "_name": "创业板ETF购1月2450", "_expiry": 20270127,
    }))
    assert row is not None
    assert row["maturity_date"] == 20270127


def test_to_master_row_missing_fields_do_not_crash() -> None:
    """可选字段缺失时用默认值，不抛异常（避免单行脏数据阻断全量同步）。"""
    row = sync.to_master_row(pd.Series({
        "SECURITY_ID": "10012955", "CONTRACT_ID": "510300C2701M04600",
        "EXERCISE_PRICE": "4.600",
    }))
    assert row["call_put"] == "C"
    assert row["opt_multiplier"] == 0.0
    assert row["maturity_date"] == 0
