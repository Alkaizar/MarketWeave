"""日度任务分支与独立历史补数。"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "scripts", ROOT / "scripts" / "options", ROOT / "scripts" / "shared"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import backfill_public_history as backfill  # noqa: E402
import select_daily_snapshot as selector  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")


@pytest.mark.parametrize(
    ("hour", "minute", "latest", "expected"),
    [(14, 59, 20261208, None), (15, 0, 20261208, "20261208"),
     (15, 30, 20261207, None)],
)
def test_snapshot_branch(monkeypatch, hour, minute, latest, expected):
    calls = []
    monkeypatch.setattr(selector, "SYMBOLS", {"510050": "sh510050"})
    monkeypatch.setattr(
        selector, "fetch_etf_kline",
        lambda sym: calls.append(sym) or pd.DataFrame([{"trade_date": latest}]),
    )
    assert selector.snapshot_date(datetime(2026, 12, 8, hour, minute, tzinfo=TZ)) == expected
    assert bool(calls) == (hour >= 15)


def test_non_trading_day_does_not_update_advice(monkeypatch):
    monkeypatch.setattr(selector, "SYMBOLS", {"510050": "sh510050"})
    monkeypatch.setattr(
        selector, "fetch_etf_kline", lambda _: pd.DataFrame([{"trade_date": 20261211}])
    )
    assert selector.snapshot_date(datetime(2026, 12, 12, 16, tzinfo=TZ)) is None


def test_empty_etf_cannot_select_snapshot(monkeypatch):
    monkeypatch.setattr(selector, "SYMBOLS", {"510050": "sh510050"})
    monkeypatch.setattr(selector, "fetch_etf_kline", lambda _: pd.DataFrame())
    with pytest.raises(RuntimeError, match="无法判断交易日"):
        selector.snapshot_date(datetime(2026, 12, 8, 15, tzinfo=TZ))


def test_backfill_last_missing_day_without_snapshot(tmp_path, monkeypatch, capsys):
    sym = "510050"
    feed = tmp_path / "github_feed" / sym
    feed.mkdir(parents=True)
    old_etf = {"ts_code": "510050.SH", "trade_date": 20261204, "close": 2.0}
    pd.DataFrame([old_etf]).to_csv(feed / "etf_daily.csv", index=False)
    old_opt = {col: None for col in backfill.COLS}
    old_opt.update(ts_code="10000001.SH", trade_date=20261204, close=0.1)
    pd.DataFrame([old_opt]).to_csv(feed / "option_daily.csv", index=False)
    pd.DataFrame([
        {"ts_code": "10000001.SH", "list_date": 20261101, "delist_date": 20261223,
         "maturity_date": 20261223},
        {"ts_code": "10000002.SH", "list_date": 20261101, "delist_date": 20270127,
         "maturity_date": 20270127},
        {"ts_code": "10000003.SH", "list_date": 20261208, "delist_date": 20261223,
         "maturity_date": 20261223},
    ]).to_csv(feed / "option_contracts.csv", index=False)
    monkeypatch.setattr(backfill, "DATA", tmp_path)
    monkeypatch.setattr(backfill, "QUOTE_SYMBOLS", [])
    monkeypatch.setattr(
        backfill, "fetch_etf_kline",
        lambda _: pd.DataFrame([old_etf, dict(old_etf, trade_date=20261207),
                                dict(old_etf, trade_date=20261208)]),
    )
    calls = []
    history = pd.DataFrame([
        dict(old_opt, ts_code=code, trade_date=20261207, close=0.2)
        for code in ("10000001.SH", "10000002.SH")
    ])
    monkeypatch.setattr(
        backfill, "fetch_symbol_history", lambda *args: calls.append(args) or history
    )

    backfill.backfill_symbol(sym, 20261208)
    backfill.backfill_symbol(sym, 20261208)

    assert calls == [(sym, ["10000001", "10000002"], "20261207", "20261207")]
    assert set(pd.read_csv(feed / "etf_daily.csv")["trade_date"]) == {20261204, 20261207}
    options = pd.read_csv(feed / "option_daily.csv")
    assert len(options[options["trade_date"] == 20261207]) == 2
    assert "整日缺口" in capsys.readouterr().err


def test_partial_history_is_retried_on_last_day(tmp_path, monkeypatch):
    sym = "510050"
    feed = tmp_path / "github_feed" / sym
    feed.mkdir(parents=True)
    pd.DataFrame([
        {"ts_code": "510050.SH", "trade_date": day, "close": 2.0}
        for day in (20261204, 20261207)
    ]).to_csv(feed / "etf_daily.csv", index=False)
    rows = []
    for code, day in (("10000001.SH", 20261204), ("10000001.SH", 20261207)):
        row = dict.fromkeys(backfill.COLS)
        row.update(ts_code=code, trade_date=day)
        rows.append(row)
    pd.DataFrame(rows).to_csv(feed / "option_daily.csv", index=False)
    pd.DataFrame([
        {"ts_code": code, "list_date": 20261101, "delist_date": 20261223,
         "maturity_date": 20261223}
        for code in ("10000001.SH", "10000002.SH")
    ] + [{"ts_code": "10000003.SH", "list_date": 20261101, "delist_date": 20270127,
          "maturity_date": 20270127}]).to_csv(feed / "option_contracts.csv", index=False)
    monkeypatch.setattr(backfill, "DATA", tmp_path)
    monkeypatch.setattr(backfill, "QUOTE_SYMBOLS", [])
    monkeypatch.setattr(
        backfill, "fetch_etf_kline", lambda _: pd.read_csv(feed / "etf_daily.csv")
    )
    calls = []
    monkeypatch.setattr(
        backfill, "fetch_symbol_history",
        lambda *args: calls.append(args) or pd.DataFrame(columns=backfill.COLS),
    )
    backfill.backfill_symbol(sym, 20261208)
    assert calls == [(sym, ["10000002", "10000003"], "20261207", "20261207")]
