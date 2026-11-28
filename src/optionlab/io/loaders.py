"""原始 CSV 读取与日期归一。

原始文件带 UTF-8 BOM；ETF 日线日期为 YYYY-MM-DD，
期权相关表日期为 YYYYMMDD。读取后统一为 datetime64，原始文件不回写。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from optionlab.config import ProjectConfig
from optionlab.schema.fields import DATE_COLUMNS, NUMERIC_COLUMNS


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"原始数据文件不存在: {path}")
    return pd.read_csv(path, encoding="utf-8-sig", low_memory=False)


def normalize_dates(frame: pd.DataFrame, dataset: str) -> pd.DataFrame:
    """把指定数据集的日期列归一为 datetime64。

    Format 按字段形态分别处理：ETF 日线的 date 为 YYYY-MM-DD，
    期权表的日期字段为 YYYYMMDD。

    Args:
        frame: 原始表。
        dataset: etf_daily / option_contracts / option_daily。

    Returns:
        日期已归一的副本。
    """
    result = frame.copy()
    for column in DATE_COLUMNS[dataset]:
        if column not in result.columns:
            continue
        fmt = "%Y-%m-%d" if dataset == "etf_daily" else "%Y%m%d"
        result[column] = pd.to_datetime(
            result[column].astype("string").str.strip(), format=fmt, errors="coerce"
        )
    for column in NUMERIC_COLUMNS[dataset]:
        if column in result.columns:
            result[column] = pd.to_numeric(result[column], errors="coerce")
    return result


def load_underlying(config: ProjectConfig, symbol: str) -> pd.DataFrame:
    """加载标的 ETF 日线。"""
    path = config.data_root / symbol / config.data.etf_daily
    return normalize_dates(_read_csv(path), "etf_daily")


def load_option_contracts(config: ProjectConfig, symbol: str) -> pd.DataFrame:
    """加载期权合约主表。"""
    path = config.data_root / symbol / config.data.option_contracts
    return normalize_dates(_read_csv(path), "option_contracts")


def load_option_daily(config: ProjectConfig, symbol: str) -> pd.DataFrame:
    """加载期权日线。"""
    path = config.data_root / symbol / config.data.option_daily
    return normalize_dates(_read_csv(path), "option_daily")
