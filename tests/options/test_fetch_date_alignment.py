"""fetch 日期一致性校验：拒绝历史日期与实时快照混用。"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
for _d in (ROOT / "scripts", ROOT / "scripts" / "options", ROOT / "scripts" / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import fetch_public_daily as fetch  # noqa: E402


@pytest.mark.parametrize(("day", "expiry", "expected"), [
    ("20261120", 20261125, ["2611", "2612"]),
    ("20261125", 20261125, ["2611", "2612"]),
    ("20261130", 20261125, ["2612", "2701"]),
    ("20261201", 20261223, ["2612", "2701"]),
    ("20261228", 20261223, ["2701", "2702"]),
    ("20260924", 20260925, ["2609", "2610"]),
    ("20260928", 20260925, ["2610", "2611"]),
])
def test_near_months_follow_actual_expiry(day, expiry, expected) -> None:
    assert fetch.months_around(day, pd.DataFrame({"maturity_date": [expiry]})) == expected


def test_near_months_require_unambiguous_expiry() -> None:
    with pytest.raises(RuntimeError, match="到期日"):
        fetch.months_around("20261130", pd.DataFrame({"maturity_date": [20261223]}))
    with pytest.raises(RuntimeError, match="到期日"):
        fetch.months_around("20261130", pd.DataFrame({"maturity_date": [20261125, 20261126]}))


def test_option_list_rejects_missing_side(monkeypatch) -> None:
    monkeypatch.setattr(
        fetch, "get",
        lambda url, **kwargs: (
            'var hq_str_OP_UP_5103002612="CON_OP_10000001";'
            if "OP_UP" in url else 'var hq_str_OP_DOWN_5103002612="";'
        ),
    )
    with pytest.raises(RuntimeError, match="合约列表为空"):
        fetch.fetch_option_list("510300", "2612")


def test_main_fetches_unexpired_months_and_rejects_missing_quote(tmp_path, monkeypatch) -> None:
    sym = "510300"
    feed = tmp_path / "github_feed" / sym
    feed.mkdir(parents=True)
    pd.DataFrame({"maturity_date": [20261125]}).to_csv(
        feed / "option_contracts.csv", index=False
    )
    pd.DataFrame({"ts_code": ["10000001.SH"], "trade_date": [20261127]}).to_csv(
        feed / "option_daily.csv", index=False
    )
    monkeypatch.setattr(fetch, "DATA", tmp_path)
    monkeypatch.setattr(fetch, "SYMBOLS", {sym: "sh510300"})
    monkeypatch.setattr(fetch, "QUOTE_SYMBOLS", [])
    monkeypatch.setattr(sys, "argv", ["fetch_public_daily.py", "--verify-only"])
    monkeypatch.setattr(fetch, "load_local", lambda *_: pd.DataFrame())
    monkeypatch.setattr(
        fetch, "fetch_etf_kline",
        lambda *_: pd.DataFrame([
            {"ts_code": "510300.SH", "trade_date": 20261127, "close": 4.0},
            {"ts_code": "510300.SH", "trade_date": 20261130, "close": 4.0},
        ]),
    )
    months = []
    monkeypatch.setattr(
        fetch, "fetch_option_list",
        lambda _sym, ym: months.append(ym) or (["10000001"] if ym == "2612" else ["10000002"]),
    )
    monkeypatch.setattr(
        fetch, "fetch_option_quotes",
        lambda _: pd.DataFrame([{"ts_code": "10000001.SH", "trade_date": 20261130}]),
    )
    with pytest.raises(RuntimeError, match="10000002"):
        fetch.main()
    assert months == ["2612", "2701"]


def test_aligned_date_passes() -> None:
    """期权快照日期 == 目标日：通过。"""
    opt = pd.DataFrame([{"trade_date": 20261204, "ts_code": "10012845.SH"}])
    fetch.check_date_alignment("20261204", opt, "510300")  # 不抛异常


def test_historical_date_with_live_snapshot_rejected() -> None:
    """指定历史日期但抓到当日快照：拒绝（核心回归）。"""
    opt = pd.DataFrame([{"trade_date": 20261204, "ts_code": "10012845.SH"}])
    with pytest.raises(RuntimeError, match="不一致"):
        fetch.check_date_alignment("20261127", opt, "510300")


def test_empty_snapshot_rejected() -> None:
    with pytest.raises(RuntimeError, match="为空"):
        fetch.check_date_alignment("20261204", pd.DataFrame(), "510300")


def test_multiple_quote_dates_rejected() -> None:
    """快照里出现多个日期：异常数据，拒绝。"""
    opt = pd.DataFrame([
        {"trade_date": 20261204, "ts_code": "A"},
        {"trade_date": 20261203, "ts_code": "B"},
    ])
    with pytest.raises(RuntimeError, match="不一致"):
        fetch.check_date_alignment("20261204", opt, "510300")


@pytest.mark.parametrize(("timestamps", "valid"), [
    (["2026-12-07 14:30:00", "2026-12-07 15:00:00"], True),
    (["2026-12-07 14:59:59"], False),
    (["invalid", "2026-12-07 15:00:00"], False),
])
def test_close_time(timestamps, valid) -> None:
    opt = pd.DataFrame({"_quote_time": timestamps})
    if valid:
        fetch.check_close_time(opt, "510300")
    else:
        with pytest.raises(RuntimeError, match="期权快照"):
            fetch.check_close_time(opt, "510300")
