"""补全 ETF 期权标的的期权与 ETF 日线数据（配置化、一次拉取、增量缓存）。

标的清单来自 config/options/etf_universe.yaml，新增标的无需改代码。
设计原则：每个接口每个交易所只拉一遍，本地按 opt_code 拆分复用。
- opt_basic：按 opt_code 逐个标的拉（按 exchange 拉有行数上限会漏早期合约）。
- opt_daily：按 exchange + 日期分段拉，缓存按交易所单文件增量追加。
- fund_daily：按标的拉，从现有末日增量补，超 5000 行按年分段。

现有标的合并去重并做重叠校对，新标的直接建库。
令牌只从 TUSHARE_TOKEN 环境变量读取，不写入任何文件。

用法：
    # 全部标的补到指定日期
    python scripts/options/fetch_all_etf_options.py --end 20261127
    # 只补部分标的
    python scripts/options/fetch_all_etf_options.py --end 20261127 --symbols 510300 588000
    # 新增标的首次建库
    python scripts/options/fetch_all_etf_options.py --end 20261127 --symbols 510050 --full
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
DATA_ROOT = PROJECT_ROOT / "data"
UNIVERSE_PATH = PROJECT_ROOT / "config" / "options" / "etf_universe.yaml"
CACHE_DIR = DATA_ROOT / "_exchange_cache"


class Target(BaseModel):
    """单个 ETF 期权标的配置。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    etf_code: str
    exchange: str = Field(pattern=r"^(SSE|SZSE)$")
    opt_code: str
    opt_start: str = Field(pattern=r"^\d{8}$")
    etf_start: str = Field(pattern=r"^\d{8}$")


def load_universe(path: Path = UNIVERSE_PATH) -> list[Target]:
    """加载标的清单配置。"""
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = payload.get("universe")
    if not isinstance(items, list) or not items:
        raise ValueError(f"{path} 中未找到非空 universe 列表")
    targets = [Target(**item) for item in items]
    symbols = [t.symbol for t in targets]
    if len(symbols) != len(set(symbols)):
        raise ValueError("universe 中 symbol 重复")
    return targets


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
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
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


def _last_date(path: Path, col: str) -> str | None:
    """读取现有 CSV 的最后日期，返回 YYYYMMDD。"""
    if not path.exists():
        return None
    df = pd.read_csv(path, encoding="utf-8-sig", dtype={col: str}, usecols=[col])
    raw = df[col].dropna().astype(str).str.replace("-", "").max()
    return str(raw) if raw else None


def fetch_exchange_basic(pro: object, targets: list[Target]) -> pd.DataFrame:
    """按 opt_code 逐个标的拉合约表并合并（含 opt_code，用于拆分）。

    opt_basic 按 exchange 拉有单次行数上限，会漏掉早期合约
    （实测 SSE 全量返回 12000 行，漏掉 510050 的 948 个 2015-2017 合约）。
    """
    frames: list[pd.DataFrame] = []
    for target in targets:
        part = _fetch(pro, "opt_basic", opt_code=target.opt_code)
        if not part.empty:
            frames.append(part)
        time.sleep(0.2)
    result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    print(f"[basic] 合约表 {len(result)} 行, {result.opt_code.nunique()} 个标的")
    return result


def fetch_exchange_daily(
    pro: object, exchange: str, start: str, end: str, days_per_chunk: int = 20
) -> pd.DataFrame:
    """按交易所 + 日期分段拉全量期权日线，缓存按交易所单文件增量追加。

    缓存文件 data/_exchange_cache/{exchange}_opt_daily.csv 记录该交易所全部历史。
    再次调用时从缓存末日的次日起拉到 end，只取增量段。
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"{exchange}_opt_daily.csv"

    cached = pd.DataFrame()
    fetch_start = start
    if cache_path.exists():
        cached = pd.read_csv(cache_path, encoding="utf-8-sig", dtype={"trade_date": str})
        cached["trade_date"] = cached["trade_date"].astype(str).str.replace("-", "")
        cache_first = cached["trade_date"].min()
        if cache_first > start:
            raise ValueError(
                f"{exchange} 缓存起点 {cache_first} 晚于标的期权起始 {start}；"
                "请删除 data/_exchange_cache 下对应缓存后重跑，以补齐早期数据"
            )
        cache_last = cached["trade_date"].max()
        if cache_last >= end:
            print(f"[daily] {exchange} 缓存已覆盖到 {cache_last}，跳过")
            return cached
        # 从缓存末日次日开始增量；若缓存起点晚于请求起点则仍从请求起点补早期
        fetch_start = (pd.Timestamp(cache_last) + pd.Timedelta(days=1)).strftime("%Y%m%d")
        if fetch_start < start:
            fetch_start = start
        # 重叠 5 天用于校对
        overlap_start = (pd.Timestamp(fetch_start) - pd.Timedelta(days=5)).strftime("%Y%m%d")
        fetch_start = overlap_start if overlap_start >= start else start
        print(f"[daily] {exchange} 缓存到 {cache_last}，增量拉取 {fetch_start}~{end}")

    frames: list[pd.DataFrame] = []
    chunk = pd.Timestamp(fetch_start)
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
            part["trade_date"] = part["trade_date"].astype(str).str.replace("-", "")
            frames.append(part)
            total += len(part)
        chunk = chunk_end + pd.Timedelta(days=1)
        time.sleep(0.3)

    new = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not new.empty:
        result = _merge(cached, new, ["ts_code", "trade_date"]) if not cached.empty else new
        result = result.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
        _save(result, cache_path)
        print(f"[daily] {exchange} 新增 {total} 行，缓存合计 {len(result)} 行")
        return result
    print(f"[daily] {exchange} 无新增数据")
    return cached


def fetch_etf_daily(
    pro: object, target: Target, existing_last: str | None, end: str
) -> pd.DataFrame:
    """按标的拉 ETF 日线；若已有数据则从末日次日起增量，超 5000 行按年分段。"""
    start = target.etf_start
    if existing_last and existing_last > start:
        start = (pd.Timestamp(existing_last) + pd.Timedelta(days=1)).strftime("%Y%m%d")
    if start > end:
        return pd.DataFrame()

    frames: list[pd.DataFrame] = []
    chunk = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    while chunk <= end_ts:
        chunk_end = min(chunk + pd.Timedelta(days=365), end_ts)
        part = _fetch(
            pro,
            "fund_daily",
            ts_code=target.etf_code,
            start_date=chunk.strftime("%Y%m%d"),
            end_date=chunk_end.strftime("%Y%m%d"),
        )
        if not part.empty:
            frames.append(part)
        chunk = chunk_end + pd.Timedelta(days=1)
        time.sleep(0.2)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def process_symbol(
    target: Target,
    basic_all: pd.DataFrame,
    daily_all: pd.DataFrame,
    etf_new: pd.DataFrame,
    end: str,
) -> dict:
    """拆分并写入单个标的的三张表 + metadata。"""
    symbol, exchange, opt_code = target.symbol, target.exchange, target.opt_code
    target_dir = DATA_ROOT / symbol
    target_dir.mkdir(parents=True, exist_ok=True)

    contracts_new = basic_all[basic_all["opt_code"] == opt_code].copy()
    allowed = set(contracts_new["ts_code"])
    daily_new = daily_all[daily_all["ts_code"].isin(allowed)].copy()
    if "trade_date" in daily_new.columns:
        daily_new["trade_date"] = daily_new["trade_date"].astype(str).str.replace("-", "")

    checks: list[dict] = []
    etf_local = etf_new.copy()
    if not etf_local.empty:
        etf_local["date"] = pd.to_datetime(
            etf_local["trade_date"].astype(str), format="%Y%m%d"
        ).dt.strftime("%Y-%m-%d")
        etf_local["symbol"] = symbol

    etf_path = target_dir / "etf_daily.csv"
    if etf_path.exists():
        etf_old = pd.read_csv(etf_path, encoding="utf-8-sig")
        checks.append(_check_overlap(etf_old, etf_local, ["date"], ["close", "vol"], "etf_daily"))
        etf_merged = _merge(etf_old, etf_local, ["date"]).sort_values("date")
    else:
        etf_merged = etf_local.drop_duplicates(subset=["date"]).sort_values("date")

    contracts_path = target_dir / "option_contracts.csv"
    if contracts_path.exists():
        contracts_old = pd.read_csv(contracts_path, encoding="utf-8-sig")
        checks.append(
            _check_overlap(
                contracts_old, contracts_new, ["ts_code"],
                ["exercise_price", "maturity_date", "delist_date"], "option_contracts"
            )
        )
        contracts_merged = _merge(contracts_old, contracts_new, ["ts_code"])
    else:
        contracts_merged = contracts_new.drop_duplicates(subset=["ts_code"])

    daily_path = target_dir / "option_daily.csv"
    if daily_path.exists():
        daily_old = pd.read_csv(daily_path, encoding="utf-8-sig", dtype={"trade_date": str})
        daily_old["trade_date"] = daily_old["trade_date"].astype(str).str.replace("-", "")
        checks.append(
            _check_overlap(
                daily_old, daily_new, ["ts_code", "trade_date"],
                ["close", "settle", "vol", "oi"], "option_daily"
            )
        )
        daily_merged = _merge(daily_old, daily_new, ["ts_code", "trade_date"])
    else:
        daily_merged = daily_new.drop_duplicates(subset=["ts_code", "trade_date"])
    daily_merged = daily_merged.sort_values(["trade_date", "ts_code"])

    _save(etf_merged, etf_path)
    _save(contracts_merged, contracts_path)
    _save(daily_merged, daily_path)

    metadata_path = target_dir / "metadata.json"
    if metadata_path.exists():
        meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    else:
        meta = {
            "source": "Tushare Pro official REST API",
            "underlying": symbol,
            "etf_ts_code": target.etf_code,
            "option_exchange": exchange,
            "option_opt_code": opt_code,
            "api_endpoints": ["fund_daily", "opt_basic", "opt_daily"],
        }
    meta.update({
        "start_date": target.opt_start,
        "end_date": end,
        "etf_daily_rows": len(etf_merged),
        "option_contract_rows": len(contracts_merged),
        "option_daily_rows": len(daily_merged),
        "etf_first_date": str(etf_merged.date.min()).replace("-", ""),
        "last_refresh_at": pd.Timestamp.now().isoformat(timespec="seconds"),
    })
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
    parser = argparse.ArgumentParser(description="补全 ETF 期权标的数据（配置化 + 增量缓存）")
    parser.add_argument("--end", required=True, help="终点日期 YYYYMMDD")
    parser.add_argument("--symbols", nargs="+", default=None, help="只处理指定标的")
    parser.add_argument(
        "--full", action="store_true",
        help="强制全量拉取 ETF 日线（默认从现有末日增量）",
    )
    args = parser.parse_args(argv)

    if ts is None:
        print("未安装 tushare", file=sys.stderr)
        return 1

    targets = load_universe()
    if args.symbols:
        unknown = set(args.symbols) - {t.symbol for t in targets}
        if unknown:
            print(
                f"未知标的（请先加入 config/options/etf_universe.yaml）: {sorted(unknown)}",
                file=sys.stderr,
            )
            return 1
        targets = [t for t in targets if t.symbol in args.symbols]

    pro = ts.pro_api(_require_token())

    # 按涉及的交易所拉全量合约表与期权日线（缓存增量）
    basic_all = fetch_exchange_basic(pro, targets)
    exchange_daily: dict[str, pd.DataFrame] = {}
    for exchange in sorted({t.exchange for t in targets}):
        starts = [t.opt_start for t in targets if t.exchange == exchange]
        exchange_daily[exchange] = fetch_exchange_daily(pro, exchange, min(starts), args.end)

    reports: list[dict] = []
    for target in targets:
        etf_path = DATA_ROOT / target.symbol / "etf_daily.csv"
        existing_last = None if args.full else _last_date(etf_path, "date")
        print(f"[{target.symbol}] ETF 日线从 {existing_last or target.etf_start} 增量到 {args.end}")
        etf = fetch_etf_daily(pro, target, existing_last, args.end)
        report = process_symbol(target, basic_all, exchange_daily[target.exchange], etf, args.end)
        reports.append(report)
        checks = "; ".join(
            f"{c['label']}:重叠{c['overlap_rows']}/差异{c['mismatches']}" for c in report["checks"]
        )
        print(
            f"[{target.symbol}] ETF {report['etf_rows']}行({report['etf_range']}) "
            f"合约{report['contracts']} 日线{report['daily_rows']}行({report['daily_range']}) "
            f"{checks}"
        )

    print("\n=== 汇总 ===")
    for r in reports:
        print(f"{r['symbol']}: ETF {r['etf_rows']} 合约 {r['contracts']} 日线 {r['daily_rows']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
