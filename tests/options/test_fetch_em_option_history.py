"""东财历史 K 线解析的单元测试（不依赖网络）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _d in (ROOT / "scripts", ROOT / "scripts" / "options", ROOT / "scripts" / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import fetch_em_option_history as em  # noqa: E402


def test_market_prefix() -> None:
    assert em.MARKET_PREFIX == {"SSE": "10", "SZSE": "12"}


def test_exchange_of() -> None:
    assert em.exchange_of("510300") == "SSE"
    assert em.exchange_of("588000") == "SSE"
    assert em.exchange_of("159915") == "SZSE"


def test_parse_klines() -> None:
    """K 线 CSV → feed 口径：f65 是 settle，pre_settle/oi 留空不伪造。"""
    lines = [
        "2026-12-02,0.5606,0.5355,0.5606,0.5164,504,2676870.0,7.91,-4.20,"
        "-0.0235,0.00,4603138186334638703,931,4294967012,0.5510"
    ]
    df = em._parse_klines(lines, "10012845", "SSE")
    assert len(df) == 1
    row = df.iloc[0]
    assert row["ts_code"] == "10012845.SH"
    assert row["trade_date"] == 20261202
    assert row["open"] == 0.5606
    assert row["close"] == 0.5355
    assert row["high"] == 0.5606
    assert row["low"] == 0.5164
    assert row["settle"] == 0.5510
    assert row["vol"] == 504.0
    assert row["amount"] == 2676870.0
    assert row["pre_settle"] is None
    assert row["oi"] is None


def test_parse_klines_skip_short() -> None:
    """字段不全的行跳过，不抛异常。"""
    df = em._parse_klines(["2026-12-02,0.5,0.4"], "10012845", "SSE")
    assert df.empty


def test_parse_klines_szse() -> None:
    df = em._parse_klines(
        ["2026-12-02,0.5,0.4,0.6,0.3,10,100,0,0,0,0,0,0,0,0.45"],
        "90008667", "SZSE",
    )
    assert df.iloc[0]["ts_code"] == "90008667.SZ"
    assert df.iloc[0]["exchange"] == "SZSE"


def test_parsed_klines_fit_feed_columns() -> None:
    """解析结果列与 feed COLS 完全一致，可直接 concat 入库。"""
    import merge_public_daily as merge

    lines = [
        "2026-12-02,0.5606,0.5355,0.5606,0.5164,504,2676870.0,7.91,-4.20,"
        "-0.0235,0.00,4603138186334638703,931,4294967012,0.5510"
    ]
    df = em._parse_klines(lines, "10012845", "SSE")
    assert list(df.columns) == merge.COLS
