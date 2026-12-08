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
    ("now", "latest", "expected"),
    [
        ("2026-12-08 02:18", 20261207, "20261207"),
        ("2026-12-12 02:18", 20261211, "20261211"),
        ("2026-12-14 02:18", 20261211, None),
        ("2026-12-08 02:18", 20261204, None),
        ("2026-12-08 08:44", 20261207, "20261207"),
        ("2026-12-08 08:45", 20261207, None),
        ("2026-12-08 14:59", 20261208, None),
        ("2026-12-08 15:00", 20261208, "20261208"),
        ("2026-12-08 15:30", 20261207, None),
        ("2026-12-12 16:00", 20261211, None),
    ],
)
def test_snapshot_branch(monkeypatch, now, latest, expected):
    monkeypatch.setattr(selector, "SYMBOLS", {"510050": "sh510050"})
    monkeypatch.setattr(
        selector, "fetch_etf_kline", lambda _: pd.DataFrame([{"trade_date": latest}])
    )
    assert selector.snapshot_date(datetime.fromisoformat(now).replace(tzinfo=TZ)) == expected


def test_empty_etf_cannot_select_snapshot(monkeypatch):
    monkeypatch.setattr(selector, "SYMBOLS", {"510050": "sh510050"})
    monkeypatch.setattr(selector, "fetch_etf_kline", lambda _: pd.DataFrame())
    with pytest.raises(RuntimeError, match="无法判断交易日"):
        selector.snapshot_date(datetime(2026, 12, 8, 15, tzinfo=TZ))


def test_backfill_etf_warns_without_touching_missing_options(tmp_path, monkeypatch, capsys):
    sym = "510050"
    feed = tmp_path / "github_feed" / sym
    feed.mkdir(parents=True)
    old_etf = {"ts_code": "510050.SH", "trade_date": 20261204, "close": 2.0}
    pd.DataFrame([old_etf]).to_csv(feed / "etf_daily.csv", index=False)
    pd.DataFrame([{"ts_code": "10000001.SH", "trade_date": 20261204}]).to_csv(
        feed / "option_daily.csv", index=False
    )
    monkeypatch.setattr(backfill, "DATA", tmp_path)
    monkeypatch.setattr(backfill, "QUOTE_SYMBOLS", [])
    monkeypatch.setattr(
        backfill, "fetch_etf_kline",
        lambda _: pd.DataFrame([old_etf, dict(old_etf, trade_date=20261207),
                                dict(old_etf, trade_date=20261208)]),
    )
    backfill.backfill_symbol(sym, 20261208)
    assert set(pd.read_csv(feed / "etf_daily.csv")["trade_date"]) == {20261204, 20261207}
    assert len(pd.read_csv(feed / "option_daily.csv")) == 1
    assert "期权整日缺口 [20261207]" in capsys.readouterr().err
