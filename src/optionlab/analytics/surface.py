"""隐含波动率曲面数据点构建。

只生成可用的 IV 点，不在数据缺口处插值填充；曲面拟合留待后续研究。
"""

from __future__ import annotations

import math
from datetime import datetime

import pandas as pd

from optionlab.config import AnalysisConfig

from .iv import implied_volatility


def build_iv_points(
    contracts: pd.DataFrame,
    daily: pd.DataFrame,
    etf_daily: pd.DataFrame,
    trade_date: datetime | str,
    config: AnalysisConfig,
) -> pd.DataFrame:
    """为指定交易日生成 IV 数据点。

    Args:
        contracts: 合约主表，日期已归一。
        daily: 期权日线，日期已归一。
        etf_daily: 标的日线，日期已归一。
        trade_date: 交易日。
        config: 分析配置；r 或 q 为空时输出空表。

    Returns:
        含 moneyness、剩余期限、IV 等列的表格；数据不足时为空表。
    """
    columns = [
        "ts_code",
        "maturity_date",
        "strike",
        "call_put",
        "price",
        "spot",
        "moneyness",
        "time_to_expiry",
        "iv",
    ]
    if config.risk_free_rate is None:
        return pd.DataFrame(columns=columns)

    if isinstance(trade_date, str):
        target = pd.to_datetime(trade_date, format="%Y%m%d")
    else:
        target = pd.Timestamp(trade_date)

    spot_rows = etf_daily.loc[etf_daily["date"].eq(target), "close"].dropna()
    if spot_rows.empty:
        return pd.DataFrame(columns=columns)
    spot = float(spot_rows.iloc[-1])

    day = daily.loc[daily["trade_date"].eq(target)].copy()
    day = day.loc[
        day["vol"].fillna(0).ge(config.min_volume)
        & day["oi"].fillna(0).ge(config.min_open_interest)
        & day[config.price_field].notna()
    ]
    if day.empty:
        return pd.DataFrame(columns=columns)

    merged = day.merge(
        contracts[["ts_code", "call_put", "exercise_price", "maturity_date"]],
        on="ts_code",
        how="left",
        validate="many_to_one",
    )
    merged = merged.dropna(subset=["call_put", "exercise_price", "maturity_date"])

    records: list[dict[str, float | str]] = []
    for row in merged.itertuples(index=False):
        maturity = pd.Timestamp(row.maturity_date)
        years = (maturity - target).days / config.day_count_basis
        if years <= 0:
            continue
        strike = float(row.exercise_price)
        price = float(getattr(row, config.price_field))
        iv = implied_volatility(
            market_price=price,
            spot=spot,
            strike=strike,
            time_to_expiry=years,
            rate=config.risk_free_rate,
            is_call=row.call_put == "C",
            dividend_yield=config.dividend_yield,
            max_iv=config.max_iv,
            tolerance=config.iv_tolerance,
        )
        if iv is None or not math.isfinite(iv):
            continue
        records.append(
            {
                "ts_code": row.ts_code,
                "maturity_date": maturity,
                "strike": strike,
                "call_put": row.call_put,
                "price": price,
                "spot": spot,
                "moneyness": math.log(spot / strike),
                "time_to_expiry": years,
                "iv": iv,
            }
        )
    return pd.DataFrame.from_records(records, columns=columns)
