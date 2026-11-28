"""期权链构建：按到期日与行权价配对认购/认沽。"""

from __future__ import annotations

from datetime import datetime

import pandas as pd


def build_chain(
    contracts: pd.DataFrame,
    daily: pd.DataFrame,
    trade_date: datetime | str,
    price_field: str = "settle",
    min_volume: float = 1,
    min_open_interest: float = 1,
) -> pd.DataFrame:
    """构建横截面期权链，同到期同行权价的认购与认沽并排。

    空价格保持 NaN，不填零；流动性不足的合约不进入链。

    Args:
        contracts: 合约主表，日期已归一。
        daily: 期权日线，日期已归一。
        trade_date: 交易日，datetime 或 YYYYMMDD 字符串。
        price_field: settle / close。
        min_volume: 最小成交量，0 表示不过滤。
        min_open_interest: 最小持仓量，0 表示不过滤。

    Returns:
        每行一组 (到期日, 行权价) 的并排表格。
    """
    if isinstance(trade_date, str):
        target = pd.to_datetime(trade_date, format="%Y%m%d")
    else:
        target = pd.Timestamp(trade_date)

    day = daily.loc[daily["trade_date"].eq(target)].copy()
    if day.empty:
        return _empty_chain()

    if price_field not in day.columns:
        raise ValueError(f"价格字段不存在: {price_field}")
    day = day.loc[
        day["vol"].fillna(0).ge(min_volume)
        & day["oi"].fillna(0).ge(min_open_interest)
        & day[price_field].notna()
    ].copy()
    if day.empty:
        return _empty_chain()

    merged = day.merge(
        contracts[["ts_code", "call_put", "exercise_price", "maturity_date"]],
        on="ts_code",
        how="left",
        validate="many_to_one",
    )
    merged = merged.loc[merged["call_put"].isin(["C", "P"])].copy()
    if merged.empty:
        return _empty_chain()

    merged["strike"] = pd.to_numeric(merged["exercise_price"], errors="coerce")
    merged = merged.dropna(subset=["strike", "maturity_date"])
    columns = [
        "maturity_date",
        "strike",
        "call_put",
        price_field,
        "vol",
        "oi",
        "ts_code",
    ]
    wide = (
        merged[columns]
        .pivot_table(
            index=["maturity_date", "strike"],
            columns="call_put",
            values=[price_field, "vol", "oi", "ts_code"],
            aggfunc="first",
        )
        .sort_index()
    )
    wide.columns = [f"{'认购' if side == 'C' else '认沽'}_{field}" for field, side in wide.columns]
    wide = wide.reset_index()
    ordered = [
        "maturity_date",
        "strike",
        "认购_close" if price_field == "close" else "认购_settle",
        "认沽_close" if price_field == "close" else "认沽_settle",
        "认购_vol",
        "认沽_vol",
        "认购_oi",
        "认沽_oi",
        "认购_ts_code",
        "认沽_ts_code",
    ]
    return wide.reindex(columns=[col for col in ordered if col in wide.columns])


def _empty_chain() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "maturity_date",
            "strike",
            "认购_settle",
            "认沽_settle",
            "认购_vol",
            "认沽_vol",
            "认购_oi",
            "认沽_oi",
        ]
    )
