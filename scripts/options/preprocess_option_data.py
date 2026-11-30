"""预处理期权行情：一次性 merge + 过滤，产出复用的 parquet 缓存。

卖沽回测的每次 available_contracts 调用都要做全表扫描 + merge + 流动性过滤，
而过滤阈值与合约静态信息在所有参数扫描中不变。本脚本把这些重复劳动提前做一次：

    原始 option_daily.csv + option_contracts.csv + ETF 日线
        → derived/put_prepared_{symbol}.parquet（已 merge、已过滤 P 腿、含 spot_pre_close）

产出供 prepare_data() 读取，用按日字典直接取当日合约（O(1)），
避免回测循环里重复全表扫描（实测单次回测省数秒）。

用法：
    python scripts/options/preprocess_option_data.py [--symbols 159915 ...] [--force]

缓存失效：manifest.json 记录原始 CSV 的 mtime/行数，变化则自动重建。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pandas as pd  # noqa: E402

from optionlab.backtest.config import load_backtest_config  # noqa: E402
from optionlab.config import load_config  # noqa: E402
from optionlab.io.loaders import load_option_contracts, load_option_daily, load_underlying  # noqa: E402

DERIVED_DIR = PROJECT_ROOT / "derived"
MANIFEST_PATH = DERIVED_DIR / "preprocess_manifest.json"
CONTRACT_COLS = ["ts_code", "name", "call_put", "exercise_price", "opt_multiplier", "maturity_date"]
# 缓存只留回测实际读取的列：
#   vol/oi   — 流动性过滤 + select_atm 等距排序 + Contract.volume/open_interest
#   pre_settle/spot_pre_close — 上交所保证金公式（缺一则退化为名义市值，口径错）
#   call_put — Contract 构造 & 保证金公式分支
# 删除的 7 列（exchange/pre_close/open/high/low/close/amount）全程不被读取。
KEEP_COLS = [
    "ts_code", "trade_date", "settle", "vol", "oi", "name", "exercise_price",
    "opt_multiplier", "maturity_date", "spot_pre_close", "call_put", "pre_settle",
]


def prepared_path(symbol: str) -> Path:
    return DERIVED_DIR / f"put_prepared_{symbol}.parquet"


def source_fingerprint(symbol: str) -> dict:
    """原始 CSV 的指纹：mtime + 行数，用于缓存失效判断。"""
    cfg = load_config()
    paths = {
        "daily": cfg.data_root / symbol / cfg.data.option_daily,
        "contracts": cfg.data_root / symbol / cfg.data.option_contracts,
        "etf": cfg.data_root / symbol / cfg.data.etf_daily,
    }
    fp = {}
    for key, path in paths.items():
        stat = path.stat()
        fp[key] = {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size}
    return fp


def build_prepared(symbol: str) -> tuple[pd.DataFrame, dict]:
    """读原始 CSV，产出预过滤的 P 腿表。"""
    cfg = load_config()
    bt_cfg = load_backtest_config()
    daily = load_option_daily(cfg, symbol)
    contracts = load_option_contracts(cfg, symbol)
    etf = load_underlying(cfg, symbol)

    # 一次性 merge 合约静态信息 + 流动性过滤（与 available_contracts 同口径）
    merged = daily.merge(
        contracts[CONTRACT_COLS], on="ts_code", how="inner", validate="many_to_one"
    )
    merged = merged.loc[
        merged["call_put"].eq("P")
        & merged["settle"].ge(bt_cfg.filters.min_settle)
        & merged["vol"].ge(bt_cfg.filters.min_volume)
        & merged["oi"].ge(bt_cfg.filters.min_open_interest)
        & merged["exercise_price"].notna()
        & merged["maturity_date"].notna()
    ].copy()

    # 注入标的前收盘价（保证金公式用），与引擎 available_contracts 行为一致
    pre_close = etf.set_index("date")["pre_close"]
    merged["spot_pre_close"] = merged["trade_date"].map(pre_close)
    merged = merged.reset_index(drop=True)

    # 精简到回测实际读取的列
    merged = merged[KEEP_COLS]

    meta = {
        "rows": len(merged),
        "source_rows": len(daily),
        "columns": KEEP_COLS,
        "min_settle": bt_cfg.filters.min_settle,
        "min_volume": bt_cfg.filters.min_volume,
        "min_open_interest": bt_cfg.filters.min_open_interest,
    }
    return merged, meta


def cache_valid(symbol: str, manifest: dict) -> bool:
    path = prepared_path(symbol)
    if not path.exists() or symbol not in manifest.get("symbols", {}):
        return False
    entry = manifest["symbols"][symbol]
    return (
        entry.get("fingerprint") == source_fingerprint(symbol)
        and entry.get("columns") == KEEP_COLS
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="预处理期权行情缓存")
    parser.add_argument("--symbols", nargs="+", default=None, help="只处理指定标的")
    parser.add_argument("--force", action="store_true", help="强制重建")
    args = parser.parse_args()

    DERIVED_DIR.mkdir(exist_ok=True)
    manifest = {}
    if MANIFEST_PATH.exists():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest.setdefault("symbols", {})

    # 默认从引擎配置的 underlyings 读（分析标的），不再硬编码
    if args.symbols:
        symbols = args.symbols
    else:
        from optionlab.config import load_config

        symbols = [item.symbol for item in load_config().underlyings]
    for sym in symbols:
        if not args.force and cache_valid(sym, manifest):
            print(f"{sym}: 缓存有效，跳过")
            continue
        merged, meta = build_prepared(sym)
        path = prepared_path(sym)
        merged.to_parquet(path, index=False)
        manifest["symbols"][sym] = {
            "fingerprint": source_fingerprint(sym),
            **meta,
            "file": path.name,
        }
        print(f"{sym}: {meta['source_rows']}行 → {meta['rows']}行, "
              f"{path.stat().st_size / 1024:.0f}KB → {path}")

    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"manifest 已写入 {MANIFEST_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
