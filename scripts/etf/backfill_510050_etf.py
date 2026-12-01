"""一次性补数：510050 ETF 日线从 2005-02-23 补到现有数据前，含一个月重叠校验。

只写 data/510050/etf_daily.csv 与 metadata.json，不改期权配置、不碰期权脚本。
令牌只从 TUSHARE_TOKEN 环境变量读取，不写入任何文件。

用法：
    python scripts/etf/backfill_510050_etf.py --dry-run   # 只拉数、做重叠校验，不写
    python scripts/etf/backfill_510050_etf.py             # 校验通过后写回
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import tushare as ts  # noqa: E402

DATA_PATH = PROJECT_ROOT / "data" / "510050" / "etf_daily.csv"
META_PATH = PROJECT_ROOT / "data" / "510050" / "metadata.json"
START = "20050223"
END = "20150309"          # 与现有数据 (2015-02-09 起) 重叠约 1 个月
TS_CODE = "510050.SH"
SYMBOL = "510050"
VALUE_COLS = ["open", "high", "low", "close", "vol", "amount"]
TOL = 1e-4


def fetch_yearly(pro: object, start: str, end: str) -> pd.DataFrame:
    """按年分段拉 fund_daily，每段失败重试 3 次。"""
    frames: list[pd.DataFrame] = []
    cur = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    while cur <= end_ts:
        seg_end = min(cur + pd.Timedelta(days=364), end_ts)
        s, e = cur.strftime("%Y%m%d"), seg_end.strftime("%Y%m%d")
        for attempt in range(3):
            try:
                part = pro.fund_daily(  # type: ignore[attr-defined]
                    ts_code=TS_CODE, start_date=s, end_date=e
                )
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(1.0)
        frames.append(part if part is not None else pd.DataFrame())
        print(f"  fetched {s}~{e}: {len(part)} rows", flush=True)
        cur = seg_end + pd.Timedelta(days=1)
        time.sleep(0.2)
    return pd.concat(frames, ignore_index=True)


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """统一字段与现有 CSV 一致：加 symbol、date，按 date 排序。"""
    out = df.copy()
    out["trade_date"] = out["trade_date"].astype(str)
    out["date"] = pd.to_datetime(out["trade_date"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
    out["symbol"] = SYMBOL
    cols = [
        "ts_code", "trade_date", "pre_close", "open", "high", "low", "close",
        "change", "pct_chg", "vol", "amount", "symbol", "date",
    ]
    return (
        out[cols]
        .drop_duplicates(subset=["date"], keep="last")
        .sort_values("date")
        .reset_index(drop=True)
    )


def verify_overlap(new: pd.DataFrame, old: pd.DataFrame) -> dict:
    """重叠日逐字段比对，返回不一致明细。"""
    a = new.set_index("date")
    b = old.set_index("date")
    common = sorted(set(a.index) & set(b.index))
    mismatches: list[dict] = []
    for d in common:
        for col in VALUE_COLS:
            if col not in a.columns or col not in b.columns:
                continue
            av = pd.to_numeric(a.loc[d, col], errors="coerce")
            bv = pd.to_numeric(b.loc[d, col], errors="coerce")
            if pd.isna(av) or pd.isna(bv):
                if not (pd.isna(av) and pd.isna(bv)):
                    mismatches.append({"date": d, "field": col, "new": str(av), "old": str(bv)})
            elif abs(float(av) - float(bv)) > TOL:
                mismatches.append({"date": d, "field": col, "new": float(av), "old": float(bv)})
    return {"overlap_days": len(common), "mismatches": mismatches}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只校验不写文件")
    args = ap.parse_args()

    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("请先设置 TUSHARE_TOKEN；令牌不得写入任何文件")
    pro = ts.pro_api(token)

    print(f"fetching {START}~{END} ...", flush=True)
    raw = fetch_yearly(pro, START, END)
    new = normalize(raw)
    print(f"new rows: {len(new)}, date range: {new['date'].iloc[0]} ~ {new['date'].iloc[-1]}")

    old = pd.read_csv(DATA_PATH, encoding="utf-8-sig")
    old["date"] = pd.to_datetime(old["date"]).dt.strftime("%Y-%m-%d")
    print(f"existing rows: {len(old)}, range: {old['date'].iloc[0]} ~ {old['date'].iloc[-1]}")

    report = verify_overlap(new, old)
    print(f"overlap days: {report['overlap_days']}, mismatches: {len(report['mismatches'])}")
    for m in report["mismatches"][:20]:
        print("  MISMATCH", m)
    if report["overlap_days"] < 15:
        raise RuntimeError(f"重叠只有 {report['overlap_days']} 天，不足一个月，停止")
    if report["mismatches"]:
        raise RuntimeError("重叠数据不一致，停止写回")

    merged = pd.concat([new, old], ignore_index=True)
    merged = merged.drop_duplicates(subset=["date"], keep="last")
    merged = merged.sort_values("date").reset_index(drop=True)
    print(
        f"merged rows: {len(merged)}, "
        f"range: {merged['date'].iloc[0]} ~ {merged['date'].iloc[-1]}"
    )

    if args.dry_run:
        print("dry-run: no files written")
        return

    tmp = DATA_PATH.with_suffix(f".{os.getpid()}.tmp")
    merged.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(DATA_PATH)

    meta = json.loads(META_PATH.read_text(encoding="utf-8"))
    meta["start_date"] = START
    meta["etf_first_date"] = START
    meta["etf_daily_rows"] = len(merged)
    meta["backfilled_at"] = pd.Timestamp.now().isoformat()
    meta["backfill_overlap_check"] = {
        "overlap_days": report["overlap_days"], "mismatches": 0,
        "fields_checked": VALUE_COLS,
    }
    META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote:", DATA_PATH, "and", META_PATH)


if __name__ == "__main__":
    main()
