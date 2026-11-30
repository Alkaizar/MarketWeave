"""从 Tushare Pro 官方 REST API 重建原始数据。

令牌只从环境变量 TUSHARE_TOKEN 读取，不写入文件、提交信息或日志。
重新拉数据前请阅读 docs/options/data_dictionary.md 中的数据口径。

用法：
    TUSHARE_TOKEN=xxx python scripts/options/fetch_data.py --symbol 159915 \
        --start 20220919 --end 20260924
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

# Tushare 为可选依赖：仅在真正执行抓取时要求安装
try:
    import tushare as ts
except ImportError:  # pragma: no cover
    ts = None  # type: ignore[assignment]


def _require_token() -> str:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("请先设置环境变量 TUSHARE_TOKEN；令牌不得写入任何文件")
    return token


def _fetch_dataset(pro: object, api_name: str, **kwargs: object) -> pd.DataFrame:
    func = getattr(pro, api_name, None)  # type: ignore[attr-defined]
    if func is None:
        raise RuntimeError(f"Tushare 接口不可用: {api_name}")
    return func(**kwargs)


def _save(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig")


def fetch_symbol(symbol: str, start: str, end: str, exchange: str, opt_code: str) -> dict:
    """下载单个 ETF 的三张表并写入 data/{symbol}/。"""
    if ts is None:
        raise RuntimeError("未安装 tushare：pip install tushare")
    pro = ts.pro_api(_require_token())
    etf_ts_code = f"{symbol}.{'SH' if exchange == 'SSE' else 'SZ'}"

    etf = _fetch_dataset(
        pro, "fund_daily", ts_code=etf_ts_code, start_date=start, end_date=end
    )
    contracts = _fetch_dataset(pro, "opt_basic", opt_code=opt_code)

    # opt_daily 不支持 opt_code 参数（传了会被静默忽略，返回全市场数据）。
    # 正确做法：按 exchange 拉该交易所全部期权，再按 opt_basic 合约白名单过滤。
    # 单次上限 15000 行，长区间需按日期分段。
    allowed_codes = set(contracts["ts_code"])
    daily_parts: list[pd.DataFrame] = []
    chunk = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    while chunk <= end_ts:
        chunk_end = min(chunk + pd.Timedelta(days=30), end_ts)
        part = _fetch_dataset(
            pro,
            "opt_daily",
            exchange=exchange,
            start_date=chunk.strftime("%Y%m%d"),
            end_date=chunk_end.strftime("%Y%m%d"),
        )
        if part is not None and not part.empty:
            daily_parts.append(part[part["ts_code"].isin(allowed_codes)])
        chunk = chunk_end + pd.Timedelta(days=1)
    daily = (
        pd.concat(daily_parts, ignore_index=True)
        if daily_parts
        else pd.DataFrame()
    )

    # fund_daily 返回 trade_date=YYYYMMDD；按本地契约改为 date=YYYY-MM-DD
    etf_local = etf.copy()
    if "trade_date" in etf_local.columns:
        etf_local["date"] = pd.to_datetime(
            etf_local["trade_date"].astype(str), format="%Y%m%d"
        ).dt.strftime("%Y-%m-%d")
    etf_local["symbol"] = symbol

    target = PROJECT_ROOT / "data" / symbol
    _save(etf_local.sort_values("date"), target / "etf_daily.csv")
    _save(contracts, target / "option_contracts.csv")
    _save(daily.sort_values(["trade_date", "ts_code"]), target / "option_daily.csv")

    metadata = {
        "source": "Tushare Pro official REST API",
        "underlying": symbol,
        "etf_ts_code": etf_ts_code,
        "option_exchange": exchange,
        "option_opt_code": opt_code,
        "start_date": start,
        "end_date": end,
        "etf_daily_rows": len(etf),
        "option_contract_rows": len(contracts),
        "option_daily_rows": len(daily),
        "api_endpoints": ["fund_daily", "opt_basic", "opt_daily"],
    }
    (target / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return metadata


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从 Tushare Pro 重建原始数据")
    parser.add_argument("--symbol", required=True, help="六位 ETF 代码")
    parser.add_argument("--start", required=True, help="开始日期 YYYYMMDD")
    parser.add_argument("--end", required=True, help="结束日期 YYYYMMDD")
    parser.add_argument("--exchange", default="SSE", choices=["SSE", "SZSE"])
    parser.add_argument("--opt-code", required=True, help="期权标的代码，如 OP510300.SH")
    args = parser.parse_args(argv)

    try:
        metadata = fetch_symbol(
            args.symbol, args.start, args.end, args.exchange, args.opt_code
        )
    except (RuntimeError, ValueError) as exc:
        print(f"抓取失败: {exc}", file=sys.stderr)
        return 1
    print(f"已重建 {args.symbol}：{metadata}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
