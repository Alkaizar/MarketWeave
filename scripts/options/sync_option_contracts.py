"""从沪深交易所官方挂牌信息补齐 option_contracts.csv 的新合约（不依赖 Tushare）。

上交所 commonQuery.do：数字代码 ↔ 语义代码 ↔ 行权价/到期日/乘数。
深交所 ShowReport/data：合约编码 ↔ 合约简称/行权价/到期日/合约单位。
每日流程在 merge 之后、advice 之前调用：把快照里有、主表里没有的合约补进去；
若两所都查不到，显式告警（不静默跳过，不伪造元数据）。

用法：
    python scripts/options/sync_option_contracts.py              # 用最新快照
    python scripts/options/sync_option_contracts.py --date 20261204
    python scripts/options/sync_option_contracts.py --dry-run    # 只报告不写盘
"""

from __future__ import annotations

import argparse
import json
import math
import re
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

from universe import registry_symbols  # noqa: E402

DATA = PROJECT_ROOT / "data"
SNAPSHOTS = DATA / "_public_snapshot"
FEED = DATA / "github_feed"
SSE_QUERY = "https://query.sse.com.cn/commonQuery.do"
SQL_ID = "SSE_ZQPZ_YSP_GGQQZSXT_XXPL_DRHY_SEARCH_L"
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "Chrome/120.0 Safari/537.36",
    "Referer": "https://www.sse.com.cn/disclosure/optioninfo/info",
}

# 主表字段（与 data/github_feed/*/option_contracts.csv 一致）
COLS = [
    "ts_code", "symbol", "exchange", "name", "per_unit", "opt_code", "opt_type",
    "call_put", "exercise_type", "exercise_price", "opt_multiplier", "s_month",
    "maturity_date", "list_price", "list_date", "delist_date", "last_edate",
    "last_ddate", "quote_unit", "min_price_chg",
]


def fetch_sse_contracts() -> pd.DataFrame:
    """从上交所拉取当日全部在市合约元数据。失败时抛异常，不静默降级。"""
    params = {"jsonCallBack": "cb", "isPagination": "false", "sqlId": SQL_ID}
    url = SSE_QUERY + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as resp:
        text = resp.read().decode("utf-8", "ignore")
    m = re.search(r"cb\((.*)\)", text, re.S)
    if not m:
        raise RuntimeError("上交所合约接口返回格式异常")
    payload = json.loads(m.group(1))
    rows = payload.get("result")
    if not rows:
        raise RuntimeError("上交所合约接口返回空结果，拒绝继续（避免误判新合约）")
    return pd.DataFrame(rows)


def szse_row_from_snapshot(underlying: str, r: pd.Series) -> dict | None:
    """从新浪快照的元数据字段构造深市合约主表行。

    深市合约在新浪快照里元数据齐全（_strike/_name/_expiry 非空），
    上交所合约这些字段为空——两种交易所正好互补，无需额外请求深交所接口。
    元数据不全时返回 None（显式告警，不伪造）。
    """
    strike = pd.to_numeric(r.get("_strike"), errors="coerce")
    name = r.get("_name")
    expiry = pd.to_datetime(str(r.get("_expiry", "")), errors="coerce")
    code_match = re.fullmatch(r"(\d+)\.SZ", str(r.get("ts_code", "")))
    if (
        code_match is None or pd.isna(strike) or not math.isfinite(strike) or strike <= 0
        or not isinstance(name, str) or ("购" not in name and "沽" not in name)
        or pd.isna(expiry)
    ):
        return None
    code = code_match.group(1)
    call_put = "P" if "沽" in name else "C"
    strike_str = f"{round(strike * 1000):06d}"
    expire = expiry.strftime("%Y%m%d")
    ym = expiry.strftime("%y%m")
    sym = f"{underlying}{call_put}{ym}M{strike_str}"
    return {
        "ts_code": f"{code}.SZ",
        "symbol": sym,
        "exchange": "SZSE",
        "name": name,
        "per_unit": 10000.0,  # ETF 期权标准合约单位
        "opt_code": f"OP{underlying}.SZ",
        "opt_type": "ETF期权",
        "call_put": call_put,
        "exercise_type": "欧式",
        "exercise_price": strike,
        "opt_multiplier": 10000.0,
        "s_month": "20" + ym if ym else "",
        "maturity_date": int(expire) if expire.isdigit() else 0,
        "list_price": 0.0,  # 快照无挂牌参考价，不伪造
        "list_date": 0,
        "delist_date": 0,
        "last_edate": int(expire) if expire.isdigit() else 0,
        "last_ddate": 0,
        "quote_unit": "人民币元",
        "min_price_chg": 0.0001,  # ETF 期权统一最小变动价位
    }


def to_master_row(r: pd.Series) -> dict:
    """上交所字段 → 主表 20 列。"""
    code = str(r["SECURITY_ID"])
    sym = str(r["CONTRACT_ID"])
    exchange = "SSE" if code.startswith("1") else "SZSE"
    return {
        "ts_code": f"{code}.{'SH' if exchange == 'SSE' else 'SZ'}",
        "symbol": sym,
        "exchange": exchange,
        "name": str(r.get("CONTRACT_SYMBOL", "")),
        "per_unit": float(r.get("CONTRACT_UNIT") or 0),
        "opt_code": f"OP{sym[:6]}.{'SH' if exchange == 'SSE' else 'SZ'}",
        "opt_type": "ETF期权",
        "call_put": "P" if "认沽" in str(r.get("CALL_OR_PUT", "")) else "C",
        "exercise_type": "欧式" if str(r.get("OPTION_TYPE", "")).upper() == "E" else "美式",
        "exercise_price": float(r["EXERCISE_PRICE"]),
        "opt_multiplier": float(r.get("CONTRACT_UNIT") or 0),
        "s_month": "20" + sym[7:11] if len(sym) >= 11 else "",
        "maturity_date": int(str(r.get("EXPIRE_DATE", "0")).replace("-", "")),
        "list_price": float(r.get("SETTL_PRICE") or 0),
        "list_date": int(str(r.get("START_DATE", "0")).replace("-", "")),
        "delist_date": int(str(r.get("END_DATE", "0")).replace("-", "")),
        "last_edate": int(str(r.get("EXERCISE_DATE", "0")).replace("-", "")),
        "last_ddate": int(str(r.get("DELIVERY_DATE", "0")).replace("-", "")),
        "quote_unit": "人民币元",
        "min_price_chg": float(r.get("DAILY_PRICE_DOWNLIMIT") or 0),
    }


def symbol_to_underlying(sym: str) -> str | None:
    """从语义代码取标的（如 510300C2701M04500 → 510300）。"""
    m = re.match(r"^(\d{6})[PC]", sym)
    return m.group(1) if m else None


def sync(date: str | None = None, dry_run: bool = False) -> dict:
    """补齐各标的合约主表，返回统计。"""
    sse = fetch_sse_contracts()
    # 上交所：数字代码 → 主表行、语义代码 → 标的
    by_code = {str(r["SECURITY_ID"]): to_master_row(r) for _, r in sse.iterrows()}
    underlying = {str(r["SECURITY_ID"]): symbol_to_underlying(str(r["CONTRACT_ID"]))
                  for _, r in sse.iterrows()}

    snap_dir = SNAPSHOTS / date if date else sorted(SNAPSHOTS.glob("20*"), reverse=True)[0]
    if not snap_dir.exists():
        raise RuntimeError(f"快照目录不存在: {snap_dir}")

    stats: dict[str, dict] = {}
    for sym in registry_symbols():
        master_path = FEED / sym / "option_contracts.csv"
        raw = master_path.read_bytes()
        has_bom = raw.startswith(b"\xef\xbb\xbf")
        master = pd.read_csv(master_path, encoding="utf-8-sig")
        master_codes = set(master["ts_code"].str.extract(r"^(\d+)")[0].dropna().astype(str))

        snap_path = snap_dir / f"{sym}_option_daily.csv"
        if not snap_path.exists():
            stats[sym] = {"status": "no_snapshot"}
            continue
        snap = pd.read_csv(snap_path)
        snap_codes = set(snap["ts_code"].str.extract(r"^(\d+)")[0].dropna().astype(str))
        unknown = sorted(snap_codes - master_codes)
        if not unknown:
            stats[sym] = {"status": "ok", "added": 0, "unknown": []}
            continue

        # 快照中数字代码 → 快照行（深市合约的元数据就在这里）
        snap_codes_series = snap["ts_code"].str.extract(r"^(\d+)")[0].astype(str)
        snap_by_code = {
            code_val: snap.iloc[idx]
            for idx, code_val in enumerate(snap_codes_series)
        }
        new_rows = []
        unresolved = []
        for code in unknown:
            sse_row = by_code.get(code)
            if sse_row is not None and underlying.get(code) == sym:
                new_rows.append(sse_row)
                continue
            # 上交所没有 → 深市合约，从快照的 _strike/_name/_expiry 提取
            snap_row = snap_by_code.get(code)
            szse_row = szse_row_from_snapshot(sym, snap_row) if snap_row is not None else None
            if szse_row is not None:
                new_rows.append(szse_row)
                continue
            unresolved.append(code)

        if unresolved:
            print(f"警告 [{sym}] 快照中也无完整元数据、无法补齐 {len(unresolved)} 个合约: "
                  f"{unresolved[:10]}", file=sys.stderr)

        if new_rows:
            # 只追加新行，不重排已有行；保留原文件的 BOM/LF 风格，避免全文件 diff
            combined = pd.concat([master, pd.DataFrame(new_rows)], ignore_index=True)
            combined = combined.drop_duplicates(subset=["ts_code"], keep="first")[COLS]
            if not dry_run:
                encoding = "utf-8-sig" if has_bom else "utf-8"
                combined.to_csv(master_path, index=False, encoding=encoding, lineterminator="\n")
            suffix = "（dry-run，未写盘）" if dry_run else ""
            print(f"{sym}: 补齐 {len(new_rows)} 个新合约{suffix}，"
                  f"主表 {len(master)} → {len(combined)}")
        stats[sym] = {"status": "ok", "added": len(new_rows), "unknown": unresolved}

    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="快照日期 YYYYMMDD，默认最新")
    ap.add_argument("--dry-run", action="store_true", help="只报告不写盘")
    args = ap.parse_args()
    sync(args.date, args.dry_run)


if __name__ == "__main__":
    main()
