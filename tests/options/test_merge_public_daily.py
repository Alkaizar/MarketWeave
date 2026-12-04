"""增量合并的单元测试：幂等性与 settle 回填保留。"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
for _d in (ROOT / "scripts", ROOT / "scripts" / "options", ROOT / "scripts" / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import merge_public_daily as merge  # noqa: E402

KEYS = ["ts_code", "trade_date"]


def test_append_dedup_incoming_overwrites() -> None:
    """默认行为：incoming 覆盖已有 key（幂等）。"""
    old = pd.DataFrame([{"ts_code": "A", "trade_date": 20261201, "close": 1.0}])
    new = pd.DataFrame([{"ts_code": "A", "trade_date": 20261201, "close": 2.0}])
    out = merge.append_dedup(old, new, KEYS)
    assert len(out) == 1
    assert out.iloc[0]["close"] == 2.0


def test_replay_snapshot_keeps_filled_settle() -> None:
    """回归：重放历史快照时，incoming 的 settle 为空，不得抹掉已回填的值。"""
    # existing：12-01 的 settle 已由 T+1 回填为 0.5
    existing = pd.DataFrame([{
        "ts_code": "10012845.SH", "trade_date": 20261201,
        "close": 1.0, "settle": 0.5,
    }])
    # incoming：重放 12-01 快照，settle 为空，close 有微调
    incoming = pd.DataFrame([{
        "ts_code": "10012845.SH", "trade_date": 20261201,
        "close": 1.01, "settle": None,
    }])
    out = merge.append_dedup(existing, incoming, KEYS, preserve_cols=["settle"])
    assert len(out) == 1
    assert out.iloc[0]["settle"] == 0.5, "已回填的 settle 被空值覆盖"
    assert out.iloc[0]["close"] == 1.01, "其他字段仍应由 incoming 覆盖"


def test_replay_new_settle_value_kept() -> None:
    """incoming 有非空 settle 时，使用 incoming 的新值（正常更新）。"""
    existing = pd.DataFrame([{
        "ts_code": "A", "trade_date": 20261201, "settle": 0.5,
    }])
    incoming = pd.DataFrame([{
        "ts_code": "A", "trade_date": 20261201, "settle": 0.6,
    }])
    out = merge.append_dedup(existing, incoming, KEYS, preserve_cols=["settle"])
    assert out.iloc[0]["settle"] == 0.6


def test_replay_empty_existing_settle_stays_empty() -> None:
    """existing 的 settle 本就为空时，不凭空填值。"""
    existing = pd.DataFrame([{
        "ts_code": "A", "trade_date": 20261201, "settle": None,
    }])
    incoming = pd.DataFrame([{
        "ts_code": "A", "trade_date": 20261201, "settle": None,
    }])
    out = merge.append_dedup(existing, incoming, KEYS, preserve_cols=["settle"])
    assert pd.isna(out.iloc[0]["settle"])


def test_replay_preserves_only_matching_keys() -> None:
    """回填值只按相同 key 保留，不串到别的合约/日期。"""
    existing = pd.DataFrame([
        {"ts_code": "A", "trade_date": 20261201, "settle": 0.5},
        {"ts_code": "B", "trade_date": 20261201, "settle": None},
    ])
    incoming = pd.DataFrame([
        {"ts_code": "A", "trade_date": 20261201, "settle": None},
        {"ts_code": "B", "trade_date": 20261201, "settle": None},
    ])
    out = merge.append_dedup(existing, incoming, KEYS, preserve_cols=["settle"])
    settles = {r["ts_code"]: r["settle"] for _, r in out.iterrows()}
    assert settles["A"] == 0.5
    assert pd.isna(settles["B"])


def test_find_missing_dates() -> None:
    """缺口检测：feed 缺失但快照有的历史交易日（不含 target）。"""
    missing = merge.find_missing_dates(
        existing_dates={20261201, 20261203},
        snapshot_dates=[20261130, 20261201, 20261202, 20261203],
        target=20261203,
    )
    assert missing == [20261130, 20261202]


def test_find_missing_dates_no_gap() -> None:
    """无缺口：返回空。"""
    assert merge.find_missing_dates(
        existing_dates={20261201, 20261202},
        snapshot_dates=[20261201, 20261202, 20261203],
        target=20261203,
    ) == []


def test_find_missing_dates_excludes_target() -> None:
    """target 当天不算缺口（由正常增量流程处理）。"""
    assert merge.find_missing_dates(
        existing_dates={20261201, 20261202},
        snapshot_dates=[20261201, 20261202, 20261203],
        target=20261203,
    ) == []


def _setup_gap_fixture(tmp_path):
    """构造漏跑 12-02 的场景，返回 (sym, snap, feed)。"""
    sym = "510300"
    snap = tmp_path / "snap" / "20261203"
    feed = tmp_path / "feed"
    (snap).mkdir(parents=True)
    (feed / sym).mkdir(parents=True)

    # 快照有 3 天 ETF 日线（12-01/12-02/12-03）
    etf_rows = [
        {"ts_code": f"{sym}.SH", "trade_date": d, "close": 4.0 + i, "vol": 1000 + i}
        for i, d in enumerate([20261201, 20261202, 20261203])
    ]
    pd.DataFrame(etf_rows).to_csv(snap / f"{sym}_etf_daily.csv", index=False)

    # feed 只有 12-01（漏了 12-02），期权只有 12-01
    pd.DataFrame([etf_rows[0]]).to_csv(feed / sym / "etf_daily.csv", index=False)
    opt_cols = merge.COLS
    opt_row = {c: 0.0 for c in opt_cols}
    opt_row.update({"ts_code": "10012845.SH", "trade_date": 20261201})
    pd.DataFrame([opt_row]).to_csv(feed / sym / "option_daily.csv", index=False)

    # 期权快照（当日 12-03）
    opt_snap_row = dict(opt_row, trade_date=20261203)
    pd.DataFrame([opt_snap_row]).to_csv(snap / f"{sym}_option_daily.csv", index=False)
    # settle_prev（T-1 = 12-02）
    pd.DataFrame([{
        "ts_code": "10012845.SH", "settle_date": 20261202, "pre_settle": 4.01,
    }]).to_csv(snap / f"{sym}_settle_prev.csv", index=False)

    return sym, snap, feed


def _patch_paths(monkeypatch, tmp_path, sym, feed) -> None:
    monkeypatch.setattr(merge, "SNAP_BASE", tmp_path / "snap")
    monkeypatch.setattr(merge, "FEED_BASE", feed)
    monkeypatch.setattr(merge, "BOOT_BASE", tmp_path / "boot")
    monkeypatch.setattr(merge, "SYMBOLS", [sym])
    monkeypatch.setattr(merge, "FULL_SYMBOLS", [sym])
    monkeypatch.setattr(merge, "QUOTE_SYMBOLS", [])
    monkeypatch.setattr(sys, "argv", ["merge_public_daily.py", "--date", "20261203"])


def test_main_backfills_both_from_sources(tmp_path, monkeypatch, capsys) -> None:
    """集成：漏跑一天，ETF 从快照补齐，期权从东财 K 线补齐。"""
    sym, _snap, feed = _setup_gap_fixture(tmp_path)
    # 合约主表（东财补齐时读代码列表）
    pd.DataFrame([{"ts_code": "10012845.SH", "symbol": "510300C2612M03600"}]).to_csv(
        feed / sym / "option_contracts.csv", index=False
    )
    # mock 东财返回 12-02 的历史行
    hist = pd.DataFrame([{
        "ts_code": "10012845.SH", "trade_date": 20261202, "exchange": "SSE",
        "pre_settle": None, "pre_close": None, "open": 0.5, "high": 0.6,
        "low": 0.4, "close": 0.45, "settle": 0.46, "vol": 100.0,
        "amount": 1000.0, "oi": None,
    }])
    import fetch_em_option_history as em
    monkeypatch.setattr(em, "fetch_symbol_history", lambda *a, **k: hist)
    _patch_paths(monkeypatch, tmp_path, sym, feed)

    merge.main()

    got_etf = pd.read_csv(feed / sym / "etf_daily.csv")
    assert 20261202 in set(got_etf["trade_date"].astype(int))
    got_opt = pd.read_csv(feed / sym / "option_daily.csv")
    assert 20261202 in set(got_opt["trade_date"].astype(int))
    assert "东财补齐" in capsys.readouterr().out


def test_main_warns_when_em_fails(tmp_path, monkeypatch, capsys) -> None:
    """集成：东财补齐失败（返回空）→ 告警，不静默跳过。"""
    sym, _snap, feed = _setup_gap_fixture(tmp_path)
    pd.DataFrame([{"ts_code": "10012845.SH"}]).to_csv(
        feed / sym / "option_contracts.csv", index=False
    )
    import fetch_em_option_history as em
    monkeypatch.setattr(
        em, "fetch_symbol_history", lambda *a, **k: pd.DataFrame(columns=merge.COLS)
    )
    _patch_paths(monkeypatch, tmp_path, sym, feed)

    merge.main()

    err = capsys.readouterr().err
    assert "东财无法补齐" in err and "20261202" in err


def test_missing_option_rows_uses_contract_identity_not_counts() -> None:
    existing = pd.DataFrame([
        {"trade_date": 20261201, "ts_code": code} for code in ["A", "B", "expired"]
    ] + [{"trade_date": 20261202, "ts_code": "A"}])
    current = pd.DataFrame([
        {"trade_date": 20261203, "ts_code": code} for code in ["A", "B", "new"]
    ])
    missing, uncertain = merge.find_missing_option_rows(
        existing, current, [20261201, 20261202, 20261203], 20261203
    )
    assert missing == {("B", 20261202)}
    assert uncertain == []


def test_missing_option_rows_consecutive_empty_days() -> None:
    existing = pd.DataFrame([{"trade_date": 20261130, "ts_code": "A"}])
    current = pd.DataFrame([{"trade_date": 20261203, "ts_code": "A"}])
    missing, uncertain = merge.find_missing_option_rows(
        existing, current, [20261130, 20261201, 20261202, 20261203], 20261203
    )
    assert missing == {("A", 20261201), ("A", 20261202)}
    assert uncertain == [20261201, 20261202]


def test_main_backfills_partial_options_when_etf_complete(tmp_path, monkeypatch, capsys) -> None:
    sym, snap, feed = _setup_gap_fixture(tmp_path)
    etf = pd.read_csv(snap / f"{sym}_etf_daily.csv")
    etf.iloc[:2].to_csv(feed / sym / "etf_daily.csv", index=False)
    old = pd.read_csv(feed / sym / "option_daily.csv")
    a = old.iloc[0].to_dict()
    b = dict(a, ts_code="10012846.SH")
    rows = [a, b, dict(a, trade_date=20261202, close=9.0, pre_settle=8.0)]
    pd.DataFrame(rows).to_csv(feed / sym / "option_daily.csv", index=False)
    pd.DataFrame([dict(a, trade_date=20261203), dict(b, trade_date=20261203)]).to_csv(
        snap / f"{sym}_option_daily.csv", index=False
    )
    returned = pd.DataFrame([
        dict(a, trade_date=20261202, close=1.0, pre_settle=None),
        dict(b, trade_date=20261202, close=2.0, pre_settle=None),
    ])
    import fetch_em_option_history as em

    calls = []
    monkeypatch.setattr(em, "fetch_symbol_history", lambda *args: calls.append(args) or returned)
    _patch_paths(monkeypatch, tmp_path, sym, feed)
    merge.main()

    assert calls == [(sym, ["10012846"], "20261202", "20261202")]
    result = pd.read_csv(feed / sym / "option_daily.csv")
    day = result[result["trade_date"] == 20261202].set_index("ts_code")
    assert day.loc["10012845.SH", "close"] == 9.0
    assert day.loc["10012845.SH", "pre_settle"] == 8.0
    assert day.loc["10012846.SH", "close"] == 2.0
    assert "东财补齐" in capsys.readouterr().out


def test_main_warns_and_retries_missing_option_with_etf_complete(tmp_path, monkeypatch, capsys):
    sym, snap, feed = _setup_gap_fixture(tmp_path)
    pd.read_csv(snap / f"{sym}_etf_daily.csv").iloc[:2].to_csv(
        feed / sym / "etf_daily.csv", index=False
    )
    import fetch_em_option_history as em

    calls = []
    monkeypatch.setattr(
        em, "fetch_symbol_history",
        lambda *args: calls.append(args) or pd.DataFrame(columns=merge.COLS),
    )
    _patch_paths(monkeypatch, tmp_path, sym, feed)
    merge.main()
    merge.main()
    assert len(calls) == 2
    assert "东财无法补齐" in capsys.readouterr().err
