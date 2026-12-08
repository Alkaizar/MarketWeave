"""独立于实时快照补齐公开源历史行情。"""

from __future__ import annotations

import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
from fetch_em_option_history import fetch_symbol_history
from fetch_public_daily import DATA, QUOTE_SYMBOLS, SYMBOLS, fetch_etf_kline, months_around
from merge_public_daily import COLS, append_dedup, find_missing_option_rows

KEYS = ["ts_code", "trade_date"]


def missing_full_day_contracts(contracts: pd.DataFrame, day: int) -> set[str]:
    """按当日近两个月和有效期选择整日缺口的候选合约。"""
    months = months_around(str(day), contracts)
    listed = pd.to_numeric(contracts["list_date"], errors="coerce")
    delisted = pd.to_numeric(contracts["delist_date"], errors="coerce")
    maturity = pd.to_numeric(contracts["maturity_date"], errors="coerce")
    valid = listed.gt(0) & delisted.gt(0) & listed.le(day) & delisted.ge(day)
    month = maturity.floordiv(100).mod(10000).astype("Int64")
    selected_months = {int(m) for m in months}
    unknown = (~listed.gt(0) | ~delisted.gt(0)) & month.isin(selected_months)
    if unknown.any():
        print(
            f"警告: {day} 有 {int(unknown.sum())} 个近月合约缺少挂牌或摘牌日期，"
            "无法确认整日缺口完整性",
            file=sys.stderr,
        )
    return set(contracts.loc[valid & month.isin(selected_months), "ts_code"].dropna())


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
    master_path = feed / "option_contracts.csv"
    if not opt_path.exists() or not master_path.exists():
        raise RuntimeError(f"{sym}: 缺少期权 feed 或合约主表")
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
    contracts = pd.read_csv(master_path)
    for day in sorted(set(empty_days) | {days[-1]}):
        expected = missing_full_day_contracts(contracts, day)
        actual = set(existing.loc[existing["trade_date"] == day, "ts_code"].dropna())
        missing.update((code, day) for code in expected - actual)
    if empty_days:
        print(
            f"警告 [{sym}] 期权整日缺口 {empty_days}，历史合约清单可能不完整，请人工核对",
            file=sys.stderr,
        )
    if not missing:
        return

    dates = sorted({day for _, day in missing})
    codes = sorted({code.split(".")[0] for code, _ in missing})
    history = fetch_symbol_history(sym, codes, str(dates[0]), str(dates[-1]))
    keys = list(zip(history["ts_code"], history["trade_date"], strict=True))
    history = history.loc[pd.Series([key in missing for key in keys], index=history.index)]
    recovered = set(zip(history["ts_code"], history["trade_date"], strict=True))
    if not history.empty:
        append_dedup(existing, history[COLS], KEYS).to_csv(
            opt_path, index=False, lineterminator="\n"
        )
        print(f"{sym}: 东财补齐 {len(recovered)} 行期权历史行情")
    still = sorted(missing - recovered)
    if still:
        print(f"警告 [{sym}] 东财无法补齐 {len(still)} 行期权数据: {still[:10]}",
              file=sys.stderr)


def main() -> None:
    today = int(datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d"))
    for sym in SYMBOLS:
        backfill_symbol(sym, today)


if __name__ == "__main__":
    main()
