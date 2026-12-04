"""advice 的权益基准标注：防止把旧回测权益误读为实时。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADVICE = ROOT / "outputs" / "backtest" / "advice.json"
REPORT = ROOT / "outputs" / "backtest" / "report_data.json"


def _equity_window(report: dict) -> dict:
    """复刻 generate_advice 的提取逻辑（避免依赖快照目录）。"""
    dates = [
        d for s in report["symbols"].values()
        for d in (s.get("equity", {}).get("dates") or [])
    ]
    return {"start": min(dates), "end": max(dates)} if dates else {}


def test_advice_has_equity_asof() -> None:
    """advice meta 带权益基准日，且与 report_data 的权益曲线末日一致。"""
    advice = json.loads(ADVICE.read_text(encoding="utf-8"))
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    expected = _equity_window(report)
    assert advice["meta"].get("equity_window") == expected
    assert advice["meta"].get("equity_asof") == expected["end"]


def test_equity_window_is_valid_range() -> None:
    """权益区间是合法日期范围（起 <= 止），且格式为 YYYY-MM-DD。"""
    advice = json.loads(ADVICE.read_text(encoding="utf-8"))
    w = advice["meta"]["equity_window"]
    assert w["start"] <= w["end"]
    assert len(w["start"]) == 10 and len(w["end"]) == 10
