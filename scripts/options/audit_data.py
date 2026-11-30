"""数据完整性审计：核对每个 ETF 交易日的有效合约日是否齐全。

口径与 data/README.md 的一致：对每个 ETF 交易日，统计合约主表中满足
list_date <= trade_date <= delist_date 的有效合约数，与期权日线实际行数比较。
输出 JSON 报告，路径由 --output 指定。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from optionlab.config import load_config  # noqa: E402
from optionlab.io.loaders import (  # noqa: E402
    load_option_contracts,
    load_option_daily,
    load_underlying,
)


def audit_symbol(etf: pd.DataFrame, contracts: pd.DataFrame, daily: pd.DataFrame) -> dict:
    """审计单个标的的合约日覆盖。"""
    dates = pd.to_datetime(etf["date"]).dropna().sort_values()
    daily_dates = pd.to_datetime(daily["trade_date"], format="%Y%m%d")
    actual = daily_dates.value_counts()

    expected_total = 0
    missing_total = 0
    dates_with_missing = 0
    max_missing = 0
    for trade_date in dates:
        active = contracts.loc[
            contracts["list_date"].le(trade_date)
            & contracts["delist_date"].ge(trade_date),
            "ts_code",
        ]
        expected = len(active)
        got = int(actual.get(trade_date, 0))
        expected_total += expected
        missing = expected - got
        if missing > 0:
            missing_total += missing
            dates_with_missing += 1
            max_missing = max(max_missing, missing)

    duplicate_keys = int(daily.duplicated(subset=["ts_code", "trade_date"]).sum())
    known = set(contracts["ts_code"].dropna())
    unknown = int((~daily["ts_code"].isin(known)).sum())
    return {
        "etf_daily_rows": len(etf),
        "etf_first_date": dates.min().strftime("%Y%m%d") if not dates.empty else None,
        "etf_last_date": dates.max().strftime("%Y%m%d") if not dates.empty else None,
        "option_contract_rows": len(contracts),
        "option_daily_rows": len(daily),
        "duplicate_option_keys": duplicate_keys,
        "unknown_contract_rows": unknown,
        "expected_active_contract_day_rows": expected_total,
        "actual_contract_day_rows": len(daily),
        "missing_active_contract_day_rows": missing_total,
        "dates_with_missing_active_contracts": dates_with_missing,
        "max_missing_contracts_on_one_date": max_missing,
        "all_daily_contract_codes_in_contract_master": unknown == 0,
        "complete_against_active_contract_calendar": missing_total == 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="审计期权日线覆盖")
    parser.add_argument("--config", default=None)
    parser.add_argument("--output", default="data/data_audit.json")
    parser.add_argument(
        "--symbols",
        nargs="+",
        default=None,
        help="覆盖配置中的标的列表，用于审计全部 ETF 期权标的",
    )
    args = parser.parse_args(argv)

    config = load_config(args.config)
    symbols = args.symbols or [item.symbol for item in config.underlyings]
    report: dict[str, object] = {}
    for symbol in symbols:
        report[symbol] = audit_symbol(
            load_underlying(config, symbol),
            load_option_contracts(config, symbol),
            load_option_daily(config, symbol),
        )
    output = Path(args.output)
    if not output.is_absolute():
        output = PROJECT_ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"审计报告已写入 {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
