"""把公开源快照的当日增量合并入库（GitHub 独立数据源）。

设计目标：
1. **数据源隔离**：GitHub 上的 data/github_feed/ 是独立权威源，由定时任务
   自行累积，不依赖本地推送 Tushare 数据。
2. **只存增量**：每天仅追加当日新行（约 23KB/三标的），不是全量快照，
   一年增量约 5.7MB，仓库可持续。
3. **settle 回填**：公开源拿不到当日结算价；T+1 快照的 pre_settle 即 T 日
   settle，用于回填前一日，保证回测口径完整。
4. **幂等**：同一天重复运行不重复追加（按 ts_code+trade_date 去重）。

用法：
    python scripts/options/merge_public_daily.py              # 合并最新快照
    python scripts/options/merge_public_daily.py --date 20261127
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
SNAP_BASE = PROJECT_ROOT / "data" / "_public_snapshot"
FEED_BASE = PROJECT_ROOT / "data" / "github_feed"
BOOT_BASE = PROJECT_ROOT / "data_bootstrap"

from universe import quote_only_symbols, registry_symbols  # noqa: E402

# 与 fetch_public_daily.py 同口径：注册表标的都合并完整数据（含首次建 feed）
FULL_SYMBOLS = [s for s in registry_symbols() if s not in quote_only_symbols()]
QUOTE_SYMBOLS = list(quote_only_symbols())
SYMBOLS = FULL_SYMBOLS + QUOTE_SYMBOLS
COLS = ["ts_code", "trade_date", "exchange", "pre_settle", "pre_close",
        "open", "high", "low", "close", "settle", "vol", "amount", "oi"]


def init_from_bootstrap(sym: str) -> None:
    """本地重建兜底：feed 缺失时从 data_bootstrap/ 初始化基线。

    正常路径下 feed 已随仓库入库，此函数不会改变任何文件。
    """
    dst = FEED_BASE / sym / "option_daily.csv"
    if dst.exists():
        return
    (FEED_BASE / sym).mkdir(parents=True, exist_ok=True)
    src = BOOT_BASE / sym / "option_daily.csv"
    if src.exists():
        shutil.copy(src, dst)
    etf_src = BOOT_BASE / sym / "etf_daily.csv"
    etf_dst = FEED_BASE / sym / "etf_daily.csv"
    if etf_src.exists() and not etf_dst.exists():
        shutil.copy(etf_src, etf_dst)


def append_dedup(existing: pd.DataFrame, incoming: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """追加并去重：incoming 中已存在的 key 覆盖旧行（幂等）。"""
    if existing.empty:
        return incoming.copy()
    combined = pd.concat([existing, incoming], ignore_index=True)
    combined = combined.drop_duplicates(subset=keys, keep="last")
    return combined.sort_values(keys).reset_index(drop=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="快照日期 YYYYMMDD；默认最新")
    args = ap.parse_args()

    if args.date:
        snap_dir = SNAP_BASE / args.date
    else:
        dirs = sorted(SNAP_BASE.glob("20*"), reverse=True)
        if not dirs:
            raise RuntimeError("无公开源快照，请先运行 fetch_public_daily.py")
        snap_dir = dirs[0]

    for sym in SYMBOLS:
        quote_only = sym in QUOTE_SYMBOLS
        if not quote_only:
            init_from_bootstrap(sym)
        opt_path = FEED_BASE / sym / "option_daily.csv"
        etf_path = FEED_BASE / sym / "etf_daily.csv"

        pub_etf = pd.read_csv(snap_dir / f"{sym}_etf_daily.csv")
        if quote_only:
            # 只取行情的标的：快照无期权文件，target 从 ETF 日K 取
            target = int(pub_etf["trade_date"].astype(int).max())
            inc_opt = pd.DataFrame(columns=COLS)
        else:
            pub_opt = pd.read_csv(snap_dir / f"{sym}_option_daily.csv")
            pub_opt = pub_opt[[c for c in COLS if c in pub_opt.columns]].copy()
            # 只取快照当日增量（期权快照本身就是当日，ETF 取最后一天）
            target = int(pub_opt["trade_date"].max())
            inc_opt = pub_opt[pub_opt["trade_date"] == target].copy()
        inc_etf = pub_etf[pub_etf["trade_date"].astype(int) == target].copy()

        if not quote_only:
            # settle 回填：快照的 pre_settle = 前一交易日 settle
            prev = pd.read_csv(snap_dir / f"{sym}_settle_prev.csv")
            prev_day = int(prev["settle_date"].iloc[0])
            if opt_path.exists() and prev_day:
                existing = pd.read_csv(opt_path)
                mask = (existing["trade_date"] == prev_day) & existing["settle"].isna()
                if mask.any():
                    fill = prev.set_index("ts_code")["pre_settle"]
                    idx = existing.loc[mask, "ts_code"].map(fill)
                    existing.loc[mask, "settle"] = idx.values
                    existing = existing.drop_duplicates(
                        subset=["ts_code", "trade_date"], keep="last"
                    )
                    existing.to_csv(opt_path, index=False)
                    print(f"{sym}: 回填 {int(mask.sum())} 条 T-1({prev_day}) settle")

            existing_opt = (
                pd.read_csv(opt_path) if opt_path.exists() else pd.DataFrame(columns=COLS)
            )
            merged_opt = append_dedup(existing_opt, inc_opt, ["ts_code", "trade_date"])
            merged_opt[[c for c in COLS if c in merged_opt.columns]].to_csv(opt_path, index=False)

        (FEED_BASE / sym).mkdir(parents=True, exist_ok=True)
        existing_etf = pd.read_csv(etf_path) if etf_path.exists() else pd.DataFrame()
        merged_etf = append_dedup(existing_etf, inc_etf, ["ts_code", "trade_date"])
        merged_etf.to_csv(etf_path, index=False)

        if quote_only:
            print(f"{sym}: 入库 {target} 增量 {len(inc_etf)} ETF行（quote_only，无期权）")
        else:
            print(f"{sym}: 入库 {target} 增量 {len(inc_opt)} 期权行 + {len(inc_etf)} ETF行；"
                  f"累计 {len(merged_opt)} 期权行")


if __name__ == "__main__":
    main()
