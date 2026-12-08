"""独立于实时快照补齐公开源历史行情。"""

from __future__ import annotations

import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
from fetch_public_daily import DATA, QUOTE_SYMBOLS, SYMBOLS, fetch_etf_kline
from merge_public_daily import append_dedup, find_missing_option_rows

KEYS = ["ts_code", "trade_date"]


def backfill_symbol(sym: str, today: int) -> None:
    feed = DATA / "github_feed" / sym
    etf_path = feed / "etf_daily.csv"
    if not etf_path.exists():
        raise RuntimeError(f"{sym}: 缺少 ETF feed {etf_path}")

    etf = fetch_etf_kline(sym)
    historical = etf[etf["trade_date"].astype(int) < today].copy()
    existing_etf = pd.read_csv(etf_path)
    if historical.empty or existing_etf.empty:
        raise RuntimeError(f"{sym}: ETF 历史日线为空")
    historical = historical[
        historical["trade_date"].astype(int) >= int(existing_etf["trade_date"].min())
    ]
    days = sorted(historical["trade_date"].astype(int).unique().tolist())
    if not days:
        raise RuntimeError(f"{sym}: ETF 历史日线与 feed 无可检查日期")
    missing_etf = historical[
        ~historical["trade_date"].astype(int).isin(existing_etf["trade_date"].astype(int))
    ]
    if not missing_etf.empty:
        append_dedup(existing_etf, missing_etf, KEYS).to_csv(
            etf_path, index=False, lineterminator="\n"
        )
        print(f"{sym}: 补齐 {len(missing_etf)} 行 ETF 日线")

    if sym in QUOTE_SYMBOLS:
        return
    opt_path = feed / "option_daily.csv"
    if not opt_path.exists():
        raise RuntimeError(f"{sym}: 缺少期权 feed")
    existing = pd.read_csv(opt_path)
    if existing.empty:
        raise RuntimeError(f"{sym}: 期权 feed 为空，无法判断缺口")
    earliest_opt = int(existing["trade_date"].min())
    days = [day for day in days if day >= earliest_opt]
    if not days:
        return

    missing, empty_days = find_missing_option_rows(
        existing, pd.DataFrame(columns=existing.columns), days, days[-1] + 1
    )
    if empty_days:
        print(
            f"::warning::{sym}: 期权整日缺口 {empty_days}，未自动补齐，请人工核对",
            file=sys.stderr,
        )
    if missing:
        print(
            f"::warning::{sym}: 期权可能缺失 {len(missing)} 行，未自动补齐: {sorted(missing)[:10]}",
            file=sys.stderr,
        )


def main() -> None:
    today = int(datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d"))
    for sym in SYMBOLS:
        backfill_symbol(sym, today)


if __name__ == "__main__":
    main()
