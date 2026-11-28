"""清洗结果的 parquet 缓存。

缓存只写入 derived/，不写回 data/，且不入库。
缓存不存储令牌或凭据。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def _cache_path(cache_dir: Path, symbol: str, name: str) -> Path:
    safe_symbol = "".join(ch for ch in symbol if ch.isalnum() or ch in "-_")
    safe_name = "".join(ch for ch in name if ch.isalnum() or ch in "-_")
    if not safe_symbol or not safe_name:
        raise ValueError(f"非法缓存标识: symbol={symbol!r}, name={name!r}")
    return cache_dir / safe_symbol / f"{safe_name}.parquet"


def write_cache(frame: pd.DataFrame, cache_dir: Path, symbol: str, name: str) -> Path:
    """写入 parquet 缓存，返回缓存文件路径。"""
    path = _cache_path(cache_dir, symbol, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    return path


def read_cache(cache_dir: Path, symbol: str, name: str) -> pd.DataFrame | None:
    """读取 parquet 缓存；不存在时返回 None。"""
    path = _cache_path(cache_dir, symbol, name)
    if not path.is_file():
        return None
    return pd.read_parquet(path)
