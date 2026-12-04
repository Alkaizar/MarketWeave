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


def append_dedup(
    existing: pd.DataFrame,
    incoming: pd.DataFrame,
    keys: list[str],
    preserve_cols: list[str] | None = None,
) -> pd.DataFrame:
    """追加并去重：incoming 中已存在的 key 覆盖旧行（幂等）。

    preserve_cols 指定的列：若 incoming 值为空而 existing 有非空值，保留 existing 的值。
    用于 settle——公开源快照无当日结算价（settle 全空），重放历史快照时不能
    用空值覆盖掉 T+1 已回填的有效结算价（那是静默数据损坏）。
    """
    if existing.empty:
        return incoming.copy()
    # 先记录 existing 中 preserve_cols 的非空值（按 key 索引）
    backup: dict[str, pd.Series] = {}
    for col in preserve_cols or []:
        if col in existing.columns:
            valid = existing.dropna(subset=[col])
            if not valid.empty:
                backup[col] = valid.set_index(keys)[col]

    combined = pd.concat([existing, incoming], ignore_index=True)
    # incoming 覆盖 existing；但对 preserve_cols，先补回 incoming 的空值
    for col, series in backup.items():
        mask = combined[col].isna() if col in combined.columns else True
        if col not in combined.columns:
            combined[col] = pd.NA
            mask = combined[col].isna()
        key_idx = pd.MultiIndex.from_frame(combined[keys]) if len(keys) > 1 \
            else pd.Index(combined[keys[0]])
        filled = key_idx.map(series)
        combined.loc[mask & pd.notna(filled), col] = filled[mask & pd.notna(filled)]

    return (
        combined.drop_duplicates(subset=keys, keep="last")
        .sort_values(keys).reset_index(drop=True)
    )


def find_missing_dates(
    existing_dates: set[int], snapshot_dates: list[int], target: int
) -> list[int]:
    """找出 feed 缺失、但快照 ETF 日线里存在的历史交易日（不含 target）。

    snapshot_dates 来自新浪 30 根 ETF 日 K，是"哪些日子是交易日"的真相源。
    只返回 < target 的日子——target 当天由正常增量流程处理。
    注意：只能发现快照 30 根 K 线范围内的缺口（约 1.5 个月）；更早的漏跑
    快照里没有对应日 K，本函数发现不了，需人工补数。
    """
    return sorted(d for d in set(snapshot_dates) if d < target and d not in existing_dates)


def find_partial_option_dates(
    existing_opt: pd.DataFrame,
    snapshot_dates: list[int],
    target: int,
    ref_count: int,
    ratio: float = 0.5,
) -> list[int]:
    """找出行情不完整的历史日：已有部分期权行，但远少于参考合约数。

    ref_count 是 target 当天的期权合约数（来自快照），作为"完整一天"的参照。
    低于 ref_count * ratio 视为部分缺失（例如漏跑后只补进了少数合约）。
    """
    if existing_opt.empty or ref_count <= 0:
        return []
    counts = existing_opt.groupby("trade_date").size()
    out = []
    for d in set(snapshot_dates):
        if d >= target:  # target 当天由正常增量处理
            continue
        have = int(counts.get(d, 0))
        if 0 < have < ref_count * ratio:
            out.append(int(d))
    return sorted(out)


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

        (FEED_BASE / sym).mkdir(parents=True, exist_ok=True)
        existing_etf = pd.read_csv(etf_path) if etf_path.exists() else pd.DataFrame()
        existing_opt = (
            pd.read_csv(opt_path) if (not quote_only and opt_path.exists())
            else pd.DataFrame(columns=COLS)
        )

        # ===== 缺口自检：快照 ETF 日线含近 30 根 K，用它判断漏跑的交易日 =====
        snap_etf_dates = pub_etf["trade_date"].astype(int).tolist()
        etf_have = (
            set(existing_etf["trade_date"].astype(int)) if not existing_etf.empty else set()
        )
        missing = find_missing_dates(etf_have, snap_etf_dates, target)
        if missing:
            # ETF 缺口从快照补齐（快照里有这些日子的日 K）
            backfill_etf = pub_etf[pub_etf["trade_date"].astype(int).isin(missing)].copy()
            inc_etf = pd.concat([backfill_etf, inc_etf], ignore_index=True)
            print(f"{sym}: 检测到 {len(missing)} 个漏跑交易日 ETF 缺口 {missing}，从快照补齐")

            # 期权缺口：从东财历史 K 线补齐（含结算价）；失败则告警
            if not quote_only:
                opt_have = set(existing_opt["trade_date"].astype(int))
                # 不只按"当天有无任意行"判断——部分合约缺失时行数会明显偏少。
                # 参照同批快照里期权合约数（target 当天），不足一半视为不完整。
                # 阈值保守（1/2）：临近到期合约自然减少也不会误报；若偶尔误报，
                # 东财补齐是幂等的（重复行被去重），仅是多余请求，不破坏数据。
                ref_count = len(inc_opt)  # target 当日期权合约数
                partial = find_partial_option_dates(
                    existing_opt, snap_etf_dates, target, ref_count
                ) if ref_count > 0 else []
                opt_missing = sorted(set(d for d in missing if d not in opt_have) | set(partial))
                if partial:
                    print(
                        f"{sym}: 检测到 {len(partial)} 个交易日仅部分合约有行情 {partial}，纳入补齐"
                    )
                if opt_missing:
                    from fetch_em_option_history import fetch_symbol_history

                    contracts = pd.read_csv(FEED_BASE / sym / "option_contracts.csv")
                    codes = (
                        contracts["ts_code"].str.extract(r"^(\d+)")[0].dropna().astype(str).tolist()
                    )
                    hist = fetch_symbol_history(
                        sym, codes, str(min(opt_missing)), str(max(opt_missing))
                    )
                    hist = hist[hist["trade_date"].isin(opt_missing)]
                    if not hist.empty:
                        inc_opt = pd.concat([inc_opt, hist], ignore_index=True)
                        print(f"{sym}: 东财补齐 {len(hist)} 行期权历史行情（{opt_missing}）")
                        # 补齐后仍未覆盖的日期才告警
                        still = [d for d in opt_missing if d not in set(hist["trade_date"])]
                    else:
                        still = opt_missing
                    if still:
                        print(
                            f"警告 [{sym}] 东财无法补齐 {len(still)} 个漏跑交易日的期权数据"
                            f": {still}——请人工补数（Tushare 源）或确认无需",
                            file=sys.stderr,
                        )

        if not quote_only:
            # settle 回填：快照的 pre_settle = 前一交易日 settle
            prev = pd.read_csv(snap_dir / f"{sym}_settle_prev.csv")
            prev_day = int(prev["settle_date"].iloc[0])
            if opt_path.exists() and prev_day:
                mask = (existing_opt["trade_date"] == prev_day) & existing_opt["settle"].isna()
                if mask.any():
                    fill = prev.set_index("ts_code")["pre_settle"]
                    idx = existing_opt.loc[mask, "ts_code"].map(fill)
                    existing_opt.loc[mask, "settle"] = idx.values
                    print(f"{sym}: 回填 {int(mask.sum())} 条 T-1({prev_day}) settle")

            merged_opt = append_dedup(
                existing_opt, inc_opt, ["ts_code", "trade_date"], preserve_cols=["settle"]
            )
            merged_opt[[c for c in COLS if c in merged_opt.columns]].to_csv(
                opt_path, index=False, lineterminator="\n"
            )

        merged_etf = append_dedup(existing_etf, inc_etf, ["ts_code", "trade_date"])
        merged_etf.to_csv(etf_path, index=False, lineterminator="\n")

        if quote_only:
            print(f"{sym}: 入库 {target} 增量 {len(inc_etf)} ETF行（quote_only，无期权）")
        else:
            print(f"{sym}: 入库 {target} 增量 {len(inc_opt)} 期权行 + {len(inc_etf)} ETF行；"
                  f"累计 {len(merged_opt)} 期权行")


if __name__ == "__main__":
    main()
