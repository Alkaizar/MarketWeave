"""增量补充 ETF 期权数据到最新交易日（带重叠校对）。

与 fetch_data.py 的全量重建不同，本脚本：
- 从现有末日向前重叠一个月拉取，用于校对重叠区数据一致性；
- 合并去重（ETF 日线按 date、合约按 ts_code、期权日线按 ts_code+trade_date）；
- 按单个合约分段拉取期权日线，规避 Tushare 单次 15000 行上限；
- 令牌只从环境变量读取，不写入任何文件、日志或提交信息。

用法：
    python scripts/fetch_incremental.py --symbols 159915 510300 510500 \
        --end 20261127 --overlap-days 30
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = PROJECT_ROOT / "data"

# 标的配置：ETF 代码、交易所、期权标的代码
SYMBOL_CONFIG = {
    "159915": {"etf": "159915.SZ", "exchange": "SZSE", "opt_code": "OP159915.SZ"},
    "510300": {"etf": "510300.SH", "exchange": "SSE", "opt_code": "OP510300.SH"},
    "510500": {"etf": "510500.SH", "exchange": "SSE", "opt_code": "OP510500.SH"},
}

try:
    import tushare as ts
except ImportError:  # pragma: no cover
    ts = None  # type: ignore[assignment]


def _require_token() -> str:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("请先设置环境变量 TUSHARE_TOKEN；令牌不得写入任何文件")
    return token


def _last_date(path: Path, col: str) -> str:
    """读取现有 CSV 的最后日期，返回 YYYYMMDD。"""
    df = pd.read_csv(path, encoding="utf-8-sig", dtype={col: str})
    raw = df[col].dropna().astype(str).str.replace("-", "").max()
    return str(raw)


def _shift_days(date_str: str, days: int) -> str:
    """日期前移 N 天，返回 YYYYMMDD。"""
    dt = pd.to_datetime(date_str, format="%Y%m%d")
    return (dt - pd.Timedelta(days=days)).strftime("%Y%m%d")


def _merge(old: pd.DataFrame, new: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """合并新旧数据，按主键去重（新数据优先）。"""
    combined = pd.concat([old, new], ignore_index=True)
    combined = combined.drop_duplicates(subset=keys, keep="last")
    return combined.reset_index(drop=True)


def _check_overlap(
    old: pd.DataFrame, new: pd.DataFrame, keys: list[str], value_cols: list[str], label: str
) -> dict:
    """校对重叠区数据一致性，返回校对报告。"""
    old_keyed = old.set_index(keys)
    new_keyed = new.set_index(keys)
    common = old_keyed.index.intersection(new_keyed.index)
    if len(common) == 0:
        return {"label": label, "overlap_rows": 0, "mismatches": 0}
    o = old_keyed.loc[common]
    n = new_keyed.loc[common]
    mismatches = 0
    for col in value_cols:
        if col not in o.columns or col not in n.columns:
            continue
        a = pd.to_numeric(o[col], errors="coerce").fillna(-999999)
        b = pd.to_numeric(n[col], errors="coerce").fillna(-999999)
        mismatches += int((abs(a - b) > 0.0001).sum())
    return {"label": label, "overlap_rows": len(common), "mismatches": mismatches}


def fetch_symbol_incremental(
    symbol: str, end: str, overlap_days: int, pro: object
) -> dict:
    """增量补充单个标的，返回校对与行数报告。"""
    cfg = SYMBOL_CONFIG[symbol]
    target = DATA_ROOT / symbol
    etf_path = target / "etf_daily.csv"
    contracts_path = target / "option_contracts.csv"
    daily_path = target / "option_daily.csv"

    # 现有末日与拉数起点（重叠）
    last_daily = _last_date(daily_path, "trade_date")
    start = _shift_days(last_daily, overlap_days)
    if start > end:
        raise ValueError(f"{symbol}: 起点 {start} 晚于终点 {end}")

    print(f"[{symbol}] 现有末日 {last_daily}，拉取区间 {start}~{end}（重叠 {overlap_days} 天）")

    # 1. ETF 日线（增量）
    etf_new = pro.fund_daily(ts_code=cfg["etf"], start_date=start, end_date=end)  # type: ignore[attr-defined]
    etf_old = pd.read_csv(etf_path, encoding="utf-8-sig")
    etf_new["date"] = pd.to_datetime(
        etf_new["trade_date"].astype(str), format="%Y%m%d"
    ).dt.strftime("%Y-%m-%d")
    etf_new["symbol"] = symbol
    etf_report = _check_overlap(
        etf_old, etf_new, ["date"], ["close", "vol", "amount"], "etf_daily"
    )
    etf_merged = _merge(etf_old, etf_new, ["date"]).sort_values("date")

    # 2. 合约主表（全量重拉，合并去重）
    contracts_new = pro.opt_basic(opt_code=cfg["opt_code"])  # type: ignore[attr-defined]
    contracts_old = pd.read_csv(contracts_path, encoding="utf-8-sig")
    contracts_report = _check_overlap(
        contracts_old,
        contracts_new,
        ["ts_code"],
        ["exercise_price", "opt_multiplier", "maturity_date", "delist_date"],
        "option_contracts",
    )
    contracts_merged = _merge(contracts_old, contracts_new, ["ts_code"])

    # 3. 期权日线（按合约逐个拉取，避开 15000 行上限）
    daily_old = pd.read_csv(daily_path, encoding="utf-8-sig", dtype={"trade_date": str})
    daily_old["trade_date"] = daily_old["trade_date"].astype(str).str.replace("-", "")
    # 候选合约：合并后的合约表中 delist_date >= 起点的全部合约。
    # 注意：不能用 opt_basic 按 opt_code 过滤的结果直接当候选——部分深度虚值合约
    # 可能不在过滤结果中，但区间内确实有行情（实测 510300/510500 均出现此情况）。
    candidates = contracts_merged.copy()
    candidates["delist_date"] = candidates["delist_date"].fillna("99999999").astype(str)
    candidates = candidates[candidates["delist_date"] >= start]
    codes = candidates["ts_code"].tolist()

    # 补漏：本地在区间末月（最后 30 天）无数据的合约，无论候选筛选结果都要重拉。
    # 这是针对接口偶发限流导致部分合约拉取失败的兜底。
    last_month = _shift_days(end, 30)
    have_last_month = set(
        daily_old.loc[daily_old["trade_date"] >= last_month, "ts_code"]
    )
    backfill = [c for c in codes if c not in have_last_month]
    codes = list(dict.fromkeys(codes + backfill))
    print(f"[{symbol}] 候选合约 {len(codes)} 个（含末月补漏 {len(backfill)} 个）")

    frames: list[pd.DataFrame] = []
    failed: list[str] = []
    for i, code in enumerate(codes):
        for attempt in range(3):
            try:
                df = pro.opt_daily(ts_code=code, start_date=start, end_date=end)  # type: ignore[attr-defined]
                if df is not None and not df.empty:
                    frames.append(df)
                break
            except Exception as exc:
                if attempt == 2:
                    failed.append(f"{code}: {type(exc).__name__}")
                time.sleep(1.0)
        time.sleep(0.3)  # 节流，避免触发接口限流
        if (i + 1) % 50 == 0:
            print(f"[{symbol}]   已处理 {i + 1}/{len(codes)}")

    daily_new = (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=daily_old.columns)
    )
    daily_report = _check_overlap(
        daily_old,
        daily_new,
        ["ts_code", "trade_date"],
        ["close", "settle", "vol", "oi"],
        "option_daily",
    )
    daily_merged = _merge(daily_old, daily_new, ["ts_code", "trade_date"])
    daily_merged = daily_merged.sort_values(["trade_date", "ts_code"])

    # 写回（原子替换：先写临时文件再改名）
    etf_merged.to_csv(etf_path.with_suffix(".tmp"), index=False, encoding="utf-8-sig")
    etf_path.with_suffix(".tmp").replace(etf_path)
    contracts_merged.to_csv(
        contracts_path.with_suffix(".tmp"), index=False, encoding="utf-8-sig"
    )
    contracts_path.with_suffix(".tmp").replace(contracts_path)
    daily_merged.to_csv(daily_path.with_suffix(".tmp"), index=False, encoding="utf-8-sig")
    daily_path.with_suffix(".tmp").replace(daily_path)

    metadata_path = target / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["end_date"] = end
    metadata["etf_daily_rows"] = len(etf_merged)
    metadata["option_contract_rows"] = len(contracts_merged)
    metadata["option_daily_rows"] = len(daily_merged)
    metadata["last_incremental_at"] = pd.Timestamp.now().isoformat(timespec="seconds")
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "symbol": symbol,
        "range": f"{start}~{end}",
        "etf_rows": len(etf_merged),
        "contracts_rows": len(contracts_merged),
        "daily_rows": len(daily_merged),
        "new_daily_rows": len(daily_new),
        "failed_contracts": failed,
        "checks": [etf_report, contracts_report, daily_report],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="增量补充 ETF 期权数据（带重叠校对）")
    parser.add_argument("--symbols", nargs="+", required=True, help="ETF 代码列表")
    parser.add_argument("--end", required=True, help="终点日期 YYYYMMDD")
    parser.add_argument("--overlap-days", type=int, default=30, help="重叠天数，默认 30")
    args = parser.parse_args(argv)

    if ts is None:
        print("未安装 tushare：pip install tushare", file=sys.stderr)
        return 1
    pro = ts.pro_api(_require_token())

    reports: list[dict] = []
    for symbol in args.symbols:
        try:
            report = fetch_symbol_incremental(symbol, args.end, args.overlap_days, pro)
            reports.append(report)
            check_lines = "; ".join(
                f"{c['label']}: 重叠{c['overlap_rows']}行/差异{c['mismatches']}"
                for c in report["checks"]
            )
            print(f"[{symbol}] 完成: {check_lines}")
            if report["failed_contracts"]:
                print(f"[{symbol}] 失败合约 {len(report['failed_contracts'])} 个")
        except Exception as exc:
            print(f"[{symbol}] 失败: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1

    print("\n=== 汇总 ===")
    for r in reports:
        print(
            f"{r['symbol']}: {r['range']} 新增日线{r['new_daily_rows']}行 "
            f"合计{r['daily_rows']}行"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
