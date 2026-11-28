"""补全全部 9 个 ETF 期权标的的期权与 ETF 日线数据（一次拉取，本地拆分）。

设计原则：每个接口每个交易所只拉一遍，本地按 opt_code 拆分复用，避免重复请求。
- opt_basic：按 exchange 拉全量，按 opt_code 拆给各标的。
- opt_daily：按 exchange + 日期分段拉全量，按 opt_code 拆给各标的。
- fund_daily：按标的逐个拉，超 5000 行按年分段。

现有标的合并去重（重叠校对），新标的直接建库。
令牌只从 TUSHARE_TOKEN 环境变量读取，不写入任何文件。

用法：
    python scripts/fetch_all_etf_options.py --end 20261127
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

# 9 个有 ETF 期权的标的：代码 -> (ETF ts_code, 交易所, 期权标的代码, 期权上市日)
TARGETS: dict[str, tuple[str, str, str, str]] = {
    "510050": ("510050.SH", "SSE", "OP510050.SH", "20150209"),
    "510300": ("510300.SH", "SSE", "OP510300.SH", "20191223"),
    "510500": ("510500.SH", "SSE", "OP510500.SH", "20191223"),
    "588000": ("588000.SH", "SSE", "OP588000.SH", "20230605"),
    "588080": ("588080.SH", "SSE", "OP588080.SH", "20230605"),
    "159901": ("159901.SZ", "SZSE", "OP159901.SZ", "20221212"),
    "159915": ("159915.SZ", "SZSE", "OP159915.SZ", "20191223"),
    "159919": ("159919.SZ", "SZSE", "OP159919.SZ", "20191223"),
    "159922": ("159922.SZ", "SZSE", "OP159922.SZ", "20220919"),
}

# 510300 ETF 日线额外补到 ETF 上市日（其余标的 ETF 日线从期权上市日起）
ETF_EARLY_START = {"510300": "20120528"}

try:
    import tushare as ts
except ImportError:  # pragma: no cover
    ts = None  # type: ignore[assignment]


def _require_token() -> str:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("请先设置环境变量 TUSHARE_TOKEN；令牌不得写入任何文件")
    return token


def _fetch(pro: object, api: str, **kwargs: object) -> pd.DataFrame:
    func = getattr(pro, api, None)  # type: ignore[attr-defined]
    if func is None:
        raise RuntimeError(f"Tushare 接口不可用: {api}")
    for attempt in range(3):
        try:
            result = func(**kwargs)
            return result if result is not None else pd.DataFrame()
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1.0)
    return pd.DataFrame()


def _save(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    frame.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(path)


def _merge(old: pd.DataFrame, new: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    combined = pd.concat([old, new], ignore_index=True)
    return combined.drop_duplicates(subset=keys, keep="last").reset_index(drop=True)


def _check_overlap(
    old: pd.DataFrame, new: pd.DataFrame, keys: list[str], cols: list[str], label: str
) -> dict:
    if old.empty or new.empty:
        return {"label": label, "overlap_rows": 0, "mismatches": 0}
    o = old.set_index(keys)
    n = new.set_index(keys)
    common = o.index.intersection(n.index)
    if len(common) == 0:
        return {"label": label, "overlap_rows": 0, "mismatches": 0}
    mismatches = 0
    for col in cols:
        if col not in o.columns or col not in n.columns:
            continue
        a = pd.to_numeric(o.loc[common, col], errors="coerce").fillna(-999999)
        b = pd.to_numeric(n.loc[common, col], errors="coerce").fillna(-999999)
        mismatches += int((abs(a - b) > 0.0001).sum())
    return {"label": label, "overlap_rows": len(common), "mismatches": mismatches}


def fetch_exchange_basic(pro: object, exchange: str) -> pd.DataFrame:
    """按标的拉全量合约表并合并（含 opt_code，用于拆分）。

    注意：opt_basic 按 exchange 拉有单次行数上限，会漏掉早期合约
    （实测 SSE 全量返回 12000 行，漏掉 510050 的 948 个 2015-2017 合约），
    因此必须按 opt_code 逐个标的拉取再合并。
    """
    frames: list[pd.DataFrame] = []
    for _symbol, (_, ex, opt_code, _) in TARGETS.items():
        if ex != exchange:
            continue
        part = _fetch(pro, "opt_basic", opt_code=opt_code)
        if not part.empty:
            frames.append(part)
        time.sleep(0.2)
    result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    print(f"[basic] {exchange}: {len(result)} 行, {result.opt_code.nunique()} 个标的")
    return result


def fetch_exchange_daily(
    pro: object, exchange: str, start: str, end: str, days_per_chunk: int = 20
) -> pd.DataFrame:
    """按交易所 + 日期分段拉全量期权日线（一次拉取，后续本地拆分）。

    全量日线缓存到 data/_exchange_cache/，避免修正拆分逻辑时重复拉取。
    """
    cache_dir = DATA_ROOT / "_exchange_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"{exchange}_{start}_{end}.csv"
    if cache_path.exists():
        result = pd.read_csv(cache_path, encoding="utf-8-sig", dtype={"trade_date": str})
        print(f"[daily] {exchange} 命中缓存: {len(result)} 行")
        return result

    frames: list[pd.DataFrame] = []
    chunk = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    total = 0
    while chunk <= end_ts:
        chunk_end = min(chunk + pd.Timedelta(days=days_per_chunk), end_ts)
        part = _fetch(
            pro,
            "opt_daily",
            exchange=exchange,
            start_date=chunk.strftime("%Y%m%d"),
            end_date=chunk_end.strftime("%Y%m%d"),
        )
        if not part.empty:
            frames.append(part)
            total += len(part)
        chunk = chunk_end + pd.Timedelta(days=1)
        time.sleep(0.3)
    result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    _save(result, cache_path)
    print(f"[daily] {exchange} {start}~{end}: 共 {total} 行（已缓存）")
    return result


def fetch_etf_daily(pro: object, symbol: str, start: str, end: str) -> pd.DataFrame:
    """按标的拉 ETF 日线，超 5000 行按年分段。"""
    etf_code = TARGETS[symbol][0]
    frames: list[pd.DataFrame] = []
    chunk = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    while chunk <= end_ts:
        chunk_end = min(chunk + pd.Timedelta(days=365), end_ts)
        part = _fetch(
            pro,
            "fund_daily",
            ts_code=etf_code,
            start_date=chunk.strftime("%Y%m%d"),
            end_date=chunk_end.strftime("%Y%m%d"),
        )
        if not part.empty:
            frames.append(part)
        chunk = chunk_end + pd.Timedelta(days=1)
        time.sleep(0.2)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def process_symbol(
    symbol: str,
    basic_all: pd.DataFrame,
    daily_all: pd.DataFrame,
    etf_new: pd.DataFrame,
    end: str,
) -> dict:
    """拆分并写入单个标的的三张表 + metadata。"""
    etf_code, exchange, opt_code, opt_start = TARGETS[symbol]
    target = DATA_ROOT / symbol
    target.mkdir(parents=True, exist_ok=True)

    # 合约表：按 opt_code 拆分
    contracts_new = basic_all[basic_all["opt_code"] == opt_code].copy()

    # 期权日线：按合约代码白名单拆分
    allowed = set(contracts_new["ts_code"])
    daily_new = daily_all[daily_all["ts_code"].isin(allowed)].copy()
    if "trade_date" in daily_new.columns:
        daily_new["trade_date"] = daily_new["trade_date"].astype(str).str.replace("-", "")

    checks: list[dict] = []
    # ETF 日线：合并
    etf_local = etf_new.copy()
    etf_local["date"] = pd.to_datetime(
        etf_local["trade_date"].astype(str), format="%Y%m%d"
    ).dt.strftime("%Y-%m-%d")
    etf_local["symbol"] = symbol
    etf_path = target / "etf_daily.csv"
    if etf_path.exists():
        etf_old = pd.read_csv(etf_path, encoding="utf-8-sig")
        checks.append(_check_overlap(etf_old, etf_local, ["date"], ["close", "vol"], "etf_daily"))
        etf_merged = _merge(etf_old, etf_local, ["date"]).sort_values("date")
    else:
        etf_merged = etf_local.drop_duplicates(subset=["date"]).sort_values("date")

    # 合约表：合并
    contracts_path = target / "option_contracts.csv"
    if contracts_path.exists():
        contracts_old = pd.read_csv(contracts_path, encoding="utf-8-sig")
        checks.append(
            _check_overlap(
                contracts_old,
                contracts_new,
                ["ts_code"],
                ["exercise_price", "maturity_date", "delist_date"],
                "option_contracts",
            )
        )
        contracts_merged = _merge(contracts_old, contracts_new, ["ts_code"])
    else:
        contracts_merged = contracts_new.drop_duplicates(subset=["ts_code"])

    # 期权日线：合并
    daily_path = target / "option_daily.csv"
    if daily_path.exists():
        daily_old = pd.read_csv(daily_path, encoding="utf-8-sig", dtype={"trade_date": str})
        daily_old["trade_date"] = daily_old["trade_date"].astype(str).str.replace("-", "")
        checks.append(
            _check_overlap(
                daily_old,
                daily_new,
                ["ts_code", "trade_date"],
                ["close", "settle", "vol", "oi"],
                "option_daily",
            )
        )
        daily_merged = _merge(daily_old, daily_new, ["ts_code", "trade_date"])
    else:
        daily_merged = daily_new.drop_duplicates(subset=["ts_code", "trade_date"])
    daily_merged = daily_merged.sort_values(["trade_date", "ts_code"])

    _save(etf_merged, etf_path)
    _save(contracts_merged, contracts_path)
    _save(daily_merged, daily_path)

    metadata_path = target / "metadata.json"
    if metadata_path.exists():
        meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    else:
        meta = {
            "source": "Tushare Pro official REST API",
            "underlying": symbol,
            "etf_ts_code": etf_code,
            "option_exchange": exchange,
            "option_opt_code": opt_code,
            "api_endpoints": ["fund_daily", "opt_basic", "opt_daily"],
        }
    meta.update(
        {
            "start_date": opt_start,
            "end_date": end,
            "etf_daily_rows": len(etf_merged),
            "option_contract_rows": len(contracts_merged),
            "option_daily_rows": len(daily_merged),
            "etf_first_date": str(etf_merged.date.min()).replace("-", ""),
            "last_full_refresh_at": pd.Timestamp.now().isoformat(timespec="seconds"),
        }
    )
    metadata_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    dmin = daily_new.trade_date.min() if not daily_new.empty else "-"
    dmax = daily_new.trade_date.max() if not daily_new.empty else "-"
    return {
        "symbol": symbol,
        "etf_rows": len(etf_merged),
        "contracts": len(contracts_merged),
        "daily_rows": len(daily_merged),
        "etf_range": f"{etf_merged.date.min()}~{etf_merged.date.max()}",
        "daily_range": f"{dmin}~{dmax}",
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="补全全部 ETF 期权标的数据（一次拉取本地拆分）")
    parser.add_argument("--end", required=True, help="终点日期 YYYYMMDD")
    args = parser.parse_args(argv)

    if ts is None:
        print("未安装 tushare", file=sys.stderr)
        return 1
    pro = ts.pro_api(_require_token())

    # 按交易所拉全量合约表与期权日线（每个交易所各一次）
    exchange_data: dict[str, tuple[pd.DataFrame, pd.DataFrame]] = {}
    for exchange, start in [("SSE", "20150209"), ("SZSE", "20191223")]:
        basic = fetch_exchange_basic(pro, exchange)
        daily = fetch_exchange_daily(pro, exchange, start, args.end)
        exchange_data[exchange] = (basic, daily)

    reports: list[dict] = []
    for symbol, (_, exchange, _, opt_start) in TARGETS.items():
        basic_all, daily_all = exchange_data[exchange]
        # ETF 日线起点：510300 补到 ETF 上市，其余从期权上市日起
        etf_start = ETF_EARLY_START.get(symbol, opt_start)
        print(f"[{symbol}] 拉取 ETF 日线 {etf_start}~{args.end}...")
        etf = fetch_etf_daily(pro, symbol, etf_start, args.end)
        report = process_symbol(symbol, basic_all, daily_all, etf, args.end)
        reports.append(report)
        checks = "; ".join(
            f"{c['label']}:重叠{c['overlap_rows']}/差异{c['mismatches']}" for c in report["checks"]
        )
        print(
            f"[{symbol}] ETF {report['etf_rows']}行({report['etf_range']}) "
            f"合约{report['contracts']} 日线{report['daily_rows']}行({report['daily_range']}) "
            f"{checks}"
        )

    print("\n=== 汇总 ===")
    for r in reports:
        print(f"{r['symbol']}: ETF {r['etf_rows']} 合约 {r['contracts']} 日线 {r['daily_rows']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
