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
