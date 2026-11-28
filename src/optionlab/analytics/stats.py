"""成交与持仓统计：PCR 等指标。"""

from __future__ import annotations

import pandas as pd


def put_call_ratio(daily: pd.DataFrame, contracts: pd.DataFrame) -> pd.DataFrame:
    """按交易日计算认沽/认购的成交量比与持仓量比。

    Args:
        daily: 期权日线。
        contracts: 合约主表，需含 call_put。

    Returns:
        以 trade_date 为索引的 PCR 表；无认购记录时 PCR 留空。
    """
    merged = daily.merge(
        contracts[["ts_code", "call_put"]], on="ts_code", how="left", validate="many_to_one"
    )
    merged = merged.loc[merged["call_put"].isin(["C", "P"])]
    if merged.empty:
        return pd.DataFrame(columns=["volume_pcr", "oi_pcr"])

    grouped = merged.groupby(["trade_date", "call_put"], as_index=False).agg(
        vol=("vol", "sum"), oi=("oi", "sum")
    )
    wide = grouped.pivot(index="trade_date", columns="call_put", values=["vol", "oi"])

    def _pcr(field: str) -> pd.Series:
        call_col = (field, "C")
        put_col = (field, "P")
        if call_col not in wide.columns or put_col not in wide.columns:
            return pd.Series(dtype=float, index=wide.index, name=f"{field}_pcr")
        call = wide[call_col].astype(float)
        put = wide[put_col].astype(float)
        return (put / call.where(call > 0)).rename(f"{field}_pcr")

    result = pd.concat([_pcr("vol"), _pcr("oi")], axis=1)
    result = result.rename(columns={"vol_pcr": "volume_pcr"})
    result.index.name = "trade_date"
    return result.reset_index()
