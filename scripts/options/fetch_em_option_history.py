"""从东方财富历史 K 线补齐期权日行情（含结算价）。

用途：公开源快照只有当日行情，漏跑的交易日无法回溯。本脚本按合约代码
+ 日期范围从东财 K 线接口取历史 OHLC/成交量/结算价，用于补齐 feed 缺口。

接口：https://push2his.eastmoney.com/api/qt/stock/kline/get
  secid: 上交所期权 = "10.<8位合约代码>"，深交所期权 = "12.<8位合约代码>"
  fields2 扩到 f65：f51日期 f52开 f53收 f54高 f55低 f56量 f57额 ... f65结算价

字段口径：f65 经比对等于 feed 的 settle（当日结算价），不是 pre_settle。
pre_settle / pre_close / oi 接口不提供，留 NaN（不伪造）。
数据为第三方聚合（东财），仅用于漏跑补漏；常规增量仍走交易所/新浪快照。

用法：
    python scripts/options/fetch_em_option_history.py --symbols 510300 \
        --start 20261201 --end 20261202 --output /tmp/fill.csv
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

FEED_BASE = PROJECT_ROOT / "data" / "github_feed"

from universe import registry_symbols  # noqa: E402

API = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
# 东财所有网页请求共用的公开 ut token（非密钥），detect-secrets 高熵误报，白名单
UT = "bd1d9ddb04089700cf9c27f6f7426281"  # pragma: allowlist secret
FIELDS1 = "f1,f2,f3,f4,f5,f6"
FIELDS2 = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65"
# 交易所 → 东财 secid 市场前缀（上交所期权 10、深交所期权 12）
MARKET_PREFIX = {"SSE": "10", "SZSE": "12"}
COLS = ["ts_code", "trade_date", "exchange", "pre_settle", "pre_close",
        "open", "high", "low", "close", "settle", "vol", "amount", "oi"]


def exchange_of(sym: str) -> str:
    """标的 → 交易所（与 fetch_public_daily.EX_SYMBOLS 同口径）。"""
    return "SZSE" if sym.startswith("15") else "SSE"


def fetch_kline(code: str, exchange: str, start: str, end: str) -> pd.DataFrame:
    """取单个合约在 [start, end] 的历史日线；无数据返回空表。"""
    prefix = MARKET_PREFIX[exchange]
    params = {
        "secid": f"{prefix}.{code}", "klt": "101", "fqt": "0",
        "beg": start, "end": end, "lmt": "500",
        "fields1": FIELDS1, "fields2": FIELDS2, "ut": UT,
    }
    import time

    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
    )
    for attempt in range(2):  # 东财对连续请求限流：重试一次 + 退避
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8", "ignore"))
            break
        except Exception:
            if attempt == 1:
                raise  # 交给上层告警，不中断整体
            time.sleep(2.0)
    data = payload.get("data")
    if not data or not data.get("klines"):
        return pd.DataFrame(columns=COLS)
    return _parse_klines(data["klines"], code, exchange)


def _parse_klines(klines: list[str], code: str, exchange: str) -> pd.DataFrame:
    """K 线 CSV 字符串 → feed 口径 DataFrame。"""
    suffix = "SH" if exchange == "SSE" else "SZ"
    rows = []
    for line in klines:
        f = line.split(",")
        if len(f) < 15:
            continue
        rows.append({
            "ts_code": f"{code}.{suffix}",
            "trade_date": int(f[0].replace("-", "")),
            "exchange": exchange,
            "pre_settle": None,   # 接口不提供，不伪造
            "pre_close": None,
            "open": float(f[1]), "high": float(f[3]), "low": float(f[4]),
            "close": float(f[2]), "settle": float(f[14]),
            "vol": float(f[5]), "amount": round(float(f[6]) / 1000, 4),
            "oi": None,           # 接口不提供，不伪造
        })
    return pd.DataFrame(rows, columns=COLS)


def fetch_symbol_history(
    sym: str, codes: list[str], start: str, end: str
) -> pd.DataFrame:
    """批量取一个标的多个合约的历史行情。单合约失败跳过并告警，不中断整体。"""
    import time

    exchange = exchange_of(sym)
    frames = []
    failed = []
    for i, code in enumerate(codes):
        if i:  # 请求间节流，降低触发东财限流的概率
            time.sleep(0.4)
        try:
            df = fetch_kline(code, exchange, start, end)
            if not df.empty:
                frames.append(df)
        except Exception as exc:
            failed.append(f"{code}: {type(exc).__name__}")
    if failed:
        print(f"警告 [{sym}] 东财历史K线抓取失败 {len(failed)} 个合约: {failed[:5]}",
              file=sys.stderr)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLS)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=registry_symbols())
    ap.add_argument("--start", required=True, help="起始日期 YYYYMMDD")
    ap.add_argument("--end", required=True, help="结束日期 YYYYMMDD")
    ap.add_argument("--output", help="输出 CSV 路径；不指定则打印统计")
    args = ap.parse_args()

    for sym in args.symbols:
        master = pd.read_csv(FEED_BASE / sym / "option_contracts.csv")
        codes = master["ts_code"].str.extract(r"^(\d+)")[0].dropna().astype(str).tolist()
        hist = fetch_symbol_history(sym, codes, args.start, args.end)
        print(f"{sym}: {len(codes)} 合约 → {len(hist)} 行历史行情")
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            mode = "a" if out.exists() else "w"
            hist.to_csv(out, index=False, mode=mode, header=(mode == "w"), lineterminator="\n")


if __name__ == "__main__":
    main()
