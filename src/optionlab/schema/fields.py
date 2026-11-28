"""字段契约。

口径以 data/README.md 为准：ETF 日线日期为 YYYY-MM-DD，
期权日线 trade_date 与合约主表日期字段为 YYYYMMDD。
读取后统一归一为 pandas datetime64，原始文件不做修改。
"""

ETF_DAILY_COLUMNS = (
    "ts_code",
    "date",
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "change",
    "pct_chg",
    "vol",
    "amount",
    "symbol",
)

OPTION_CONTRACTS_COLUMNS = (
    "ts_code",
    "symbol",
    "exchange",
    "name",
    "per_unit",
    "opt_code",
    "opt_type",
    "call_put",
    "exercise_type",
    "exercise_price",
    "opt_multiplier",
    "s_month",
    "maturity_date",
    "list_price",
    "list_date",
    "delist_date",
    "last_edate",
    "last_ddate",
    "quote_unit",
    "min_price_chg",
)

OPTION_DAILY_COLUMNS = (
    "ts_code",
    "trade_date",
    "exchange",
    "pre_settle",
    "pre_close",
    "open",
    "high",
    "low",
    "close",
    "settle",
    "vol",
    "amount",
    "oi",
)

DATE_COLUMNS = {
    "etf_daily": ("date",),
    "option_contracts": ("maturity_date", "list_date", "delist_date"),
    "option_daily": ("trade_date",),
}

NUMERIC_COLUMNS = {
    "etf_daily": ("open", "high", "low", "close", "pre_close", "vol", "amount"),
    "option_contracts": ("exercise_price", "opt_multiplier"),
    "option_daily": ("open", "high", "low", "close", "settle", "vol", "oi"),
}
