"""公开源日度数据补全（新浪 ETF 日K + 新浪期权链快照）。

设计原则（GitHub 独立数据源，与本地 Tushare 隔离、可定期校准）：
1. **快照按日归档到临时目录**：结果写入 data/_public_snapshot/{date}/，用完即弃不入库；
   入库由 merge_public_daily.py 完成（data/github_feed/，每日增量）。
   本地 Tushare 数据不参与自动更新，仅用于定期校准比对。
2. **字段对齐**：ETF 日线列与 data/{sym}/etf_daily.csv 一致；期权 CSV 列与
   option_daily.csv 一致，便于后续 concat / 校准。
3. **诚实标注缺失**：公开源拿不到"当日结算价 settle"，故 settle 列留空；
   但快照的字段[44]是"昨结算价"，等于前一交易日 settle——可反推补齐 T-1 的 settle。
   持仓量 oi 口径与 Tushare 不同（实测 2785 vs 2587），仅作参考，不覆盖 Tushare。
4. **重叠验证**：抓取日若与本地末日重叠，逐字段对比并写 validation.json。

用法：
    python scripts/options/fetch_public_daily.py --date 20261127        # 抓指定日
    python scripts/options/fetch_public_daily.py                        # 抓最近交易日
    python scripts/options/fetch_public_daily.py --date 20261127 --verify-only   # 只验证不落盘

数据源（参考 Gitee/Ursae/etf-option-daily 的取数方法）：
    ETF 日K：https://quotes.sina.cn/cn/api/jsonp_v2.php/.../CN_MarketDataService.getKLineData
    期权合约列表：https://hq.sinajs.cn/list=OP_UP_{sym}{ym} / OP_DOWN_{sym}{ym}
    期权逐合约快照：https://hq.sinajs.cn/list=CON_OP_{code}[,...]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
DATA = PROJECT_ROOT / "data"
OUT_BASE = DATA / "_public_snapshot"
from universe import exchange, public_code, quote_only_symbols, registry_symbols  # noqa: E402

# 注册表标的有定稿回测方案，必须抓 ETF + 期权（含首次建立 feed 的标的）。
# 不能用 advice_symbols() 作抓取范围：它只认已有 option_contracts.csv 的标的，
# 新标的会永远卡在"没有文件所以不抓"的死锁里。
FULL_SYMBOLS = [s for s in registry_symbols() if s not in quote_only_symbols()]
QUOTE_SYMBOLS = list(quote_only_symbols())
SYMBOLS = {s: public_code(s) for s in FULL_SYMBOLS + QUOTE_SYMBOLS}
EX_SYMBOLS = {s: exchange(s) for s in FULL_SYMBOLS}
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://stock.finance.sina.com.cn/",
}
KLINE_URL = ("https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_t=/"
             "CN_MarketDataService.getKLineData?symbol={sym}&scale=240&ma=no&datalen={n}")
SINA_HQ = "https://hq.sinajs.cn/list="

# 新浪 CON_OP_ 快照字段索引（2026-11 实测，共 51 字段）
F = {
    "close": 2, "oi": 5, "strike": 7, "prev_close": 8, "open": 9,
    "time": 32, "name": 37, "high": 39, "low": 40, "vol": 41,
    "amount": 42, "pre_settle": 44, "expiry": 46,
}


def get(url: str, encoding: str = "utf-8", retries: int = 3) -> str:
    last: Exception | None = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read().decode(encoding, "ignore")
        except Exception as exc:
            last = exc
            time.sleep(0.5 * (i + 1))
    raise RuntimeError(f"抓取失败（重试{retries}次）: {url[:80]} · {last}")


def fetch_etf_kline(sym: str, n: int = 30) -> pd.DataFrame:
    """新浪 ETF 日K，列名对齐 Tushare etf_daily.csv。"""
    text = get(KLINE_URL.format(sym=SYMBOLS[sym], n=n))
    m = re.search(r"=\(\[(.*)\]\)", text, re.S)
    if not m:
        raise RuntimeError(f"{sym} 日K解析失败：接口返回格式变化")
    bars = json.loads("[" + m.group(1) + "]")
    rows = []
    for d in bars:
        day = d["day"].replace("-", "")
        rows.append({
            "ts_code": f"{sym}.{'SH' if sym.startswith('5') else 'SZ'}",
            "date": d["day"], "trade_date": int(day), "symbol": int(sym),
            "open": float(d["open"]), "high": float(d["high"]),
            "low": float(d["low"]), "close": float(d["close"]),
            "vol": float(d["volume"]),
        })
    return pd.DataFrame(rows)


def months_around(day: str, contracts: pd.DataFrame) -> list[str]:
    """根据主表中的实际到期日选择最近两个合约月份。"""
    dt = datetime.strptime(day, "%Y%m%d")
    maturity = pd.to_numeric(contracts["maturity_date"], errors="coerce").dropna().astype(int)
    current = sorted({d for d in maturity if d // 100 == int(dt.strftime("%Y%m"))})
    if len(current) != 1:
        raise RuntimeError(f"{day}: 合约主表缺少或存在不一致的当月到期日，无法确定近月")
    offset = int(int(day) > current[0])
    months = []
    for i in (offset, offset + 1):
        year, month = divmod(dt.year * 12 + dt.month - 1 + i, 12)
        months.append(f"{year % 100:02d}{month + 1:02d}")
    return months


def fetch_option_list(sym: str, ym: str) -> list[str]:
    """新浪 OP_UP_/OP_DOWN_ 合约代码列表（纯数字）。"""
    codes: list[str] = []
    for pre in ("OP_UP_", "OP_DOWN_"):
        text = get(SINA_HQ + f"{pre}{sym}{ym}", encoding="gbk")
        m = re.search(rf'hq_str_{pre}{sym}{ym}="([^"]*)"', text)
        if not m or not m.group(1).strip():
            raise RuntimeError(f"{sym}: {ym} {pre} 合约列表为空或格式异常")
        codes += [c.replace("CON_OP_", "") for c in m.group(1).split(",") if c.strip()]
    return list(dict.fromkeys(codes))


def fetch_option_quotes(codes: list[str]) -> pd.DataFrame:
    """新浪逐合约快照，列名对齐 Tushare option_daily.csv；settle 留空。"""
    rows = []
    for i in range(0, len(codes), 55):
        chunk = codes[i:i + 55]
        text = get(SINA_HQ + ",".join("CON_OP_" + c for c in chunk), encoding="gbk")
        for m in re.finditer(r'hq_str_CON_OP_(\d+)="([^"]*)"', text):
            num, f = m.group(1), m.group(2).split(",")
            if len(f) <= max(F.values()):
                continue
            code = f"{num}.{'SH' if num.startswith('1') else 'SZ'}"
            rows.append({
                "ts_code": code,
                "trade_date": int(f[F["time"]][:10].replace("-", "")),
                "exchange": "SSE" if num.startswith("1") else "SZSE",
                "pre_settle": float(f[F["pre_settle"]]) if f[F["pre_settle"]] else None,
                "pre_close": float(f[F["prev_close"]]) if f[F["prev_close"]] else None,
                "open": float(f[F["open"]]) if f[F["open"]] else None,
                "high": float(f[F["high"]]) if f[F["high"]] else None,
                "low": float(f[F["low"]]) if f[F["low"]] else None,
                "close": float(f[F["close"]]) if f[F["close"]] else None,
                "settle": None,  # 公开源无当日结算价；pre_settle 可反推前一日
                "vol": float(f[F["vol"]]) if f[F["vol"]] else None,
                "amount": round(float(f[F["amount"]]) / 1000, 4) if f[F["amount"]] else None,
                "oi": float(f[F["oi"]]) if f[F["oi"]] else None,
                "_name": f[F["name"]], "_quote_time": f[F["time"]],
                "_strike": f[F["strike"]], "_expiry": f[F["expiry"]],
            })
        time.sleep(0.3)
    return pd.DataFrame(rows)


def load_local(sym: str, kind: str) -> pd.DataFrame:
    f = DATA / sym / ("etf_daily.csv" if kind == "etf" else "option_daily.csv")
    return pd.read_csv(f) if f.exists() else pd.DataFrame()


def validate(new: pd.DataFrame, local: pd.DataFrame, fields: list[str]) -> dict:
    """与本地重叠末日逐字段比对；返回每个字段的最大绝对差与样本数。"""
    if local.empty or "trade_date" not in local.columns:
        return {"status": "no_local_data"}
    target = int(new["trade_date"].max())
    prev = local[local["trade_date"] == target]
    cur = new[new["trade_date"] == target]
    if prev.empty or cur.empty:
        return {"status": "no_overlap", "date": target,
                "local_max_date": int(local["trade_date"].max())}
    merged = cur.merge(prev, on="ts_code", suffixes=("_pub", "_loc"))
    out: dict = {"status": "ok", "date": target, "join_rows": len(merged)}
    for fld in fields:
        a, b = f"{fld}_pub", f"{fld}_loc"
        if a not in merged or b not in merged:
            continue
        diff = (merged[a] - merged[b]).abs().dropna()
        out[fld] = {"max_abs_diff": round(float(diff.max()), 6) if len(diff) else None,
                    "n": len(diff)}
    return out


def check_date_alignment(target: str, opt: pd.DataFrame, sym: str) -> None:
    """校验期权快照日期与目标日一致；不一致时拒绝，避免历史日期混用行情。

    新浪只提供实时期权快照，无法按 --date 抓历史期权。若用户指定了历史日期，
    期权快照仍是当日的，用它反推 T-1 settle 会把当前 pre_settle 写到历史日期。
    """
    if opt.empty or "trade_date" not in opt.columns:
        raise RuntimeError(f"{sym}: 期权快照为空，无法校验日期一致性")
    quote_dates = {int(d) for d in opt["trade_date"].unique()}
    target_int = int(target)
    if quote_dates != {target_int}:
        actual = sorted(quote_dates)
        raise RuntimeError(
            f"{sym}: 期权快照日期 {actual} 与目标日 {target_int} 不一致——"
            "新浪只提供实时期权快照，指定历史日期会混用行情，已拒绝。"
            "如需历史期权数据请使用交易所源或本地 Tushare 数据。"
        )


def check_close_time(opt: pd.DataFrame, sym: str) -> None:
    """拒绝收盘前时间戳的快照，避免盘中行情被作为日线。"""
    times = pd.to_datetime(opt["_quote_time"], errors="coerce")
    invalid = times.isna() | (times.dt.hour * 60 + times.dt.minute < 15 * 60)
    if invalid.any():
        sample = opt.loc[invalid, "_quote_time"].drop_duplicates().head(5).tolist()
        raise RuntimeError(
            f"{sym}: {int(invalid.sum())} 个期权快照时间早于 15:00 或无效，示例: {sample}"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="目标交易日 YYYYMMDD；默认取 ETF 快照最新日")
    ap.add_argument("--kline-days", type=int, default=30)
    ap.add_argument("--verify-only", action="store_true", help="只验证不落盘")
    ap.add_argument("--require-closed", action="store_true", help="要求期权快照时间不早于收盘")
    args = ap.parse_args()

    reports: dict = {"generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                     "sources": {"etf": KLINE_URL, "option": SINA_HQ + "CON_OP_*"},
                     "symbols": {}}
    payload: dict[str, dict[str, pd.DataFrame]] = {}
    snapshot_date: str | None = None

    for sym in SYMBOLS:
        etf = fetch_etf_kline(sym, args.kline_days)
        target = args.date or str(int(etf["trade_date"].max()))
        df_etf = etf[etf["trade_date"].astype(int) <= int(target)].copy()
        if df_etf.empty or int(df_etf["trade_date"].max()) != int(target):
            raise RuntimeError(f"{sym}: ETF 日线缺少目标日 {target}")
        if snapshot_date is not None and target != snapshot_date:
            raise RuntimeError(f"{sym}: ETF 目标日 {target} 与其他标的 {snapshot_date} 不一致")
        snapshot_date = target
        local_etf = load_local(sym, "etf")
        # 验证源优先用仓库内 github_feed（Actions 全新 checkout 时存在），
        # 回退到 Tushare 原始数据（仅本地有）。
        boot_etf = DATA.parent / "data" / "github_feed" / sym / "etf_daily.csv"
        if boot_etf.exists():
            local_etf = pd.read_csv(boot_etf)
        v_etf = validate(df_etf, local_etf, ["close", "vol"])

        reports["symbols"][sym] = {
            "target_date": target,
            "etf_bars": len(df_etf),
            "validation_etf": v_etf,
            "quote_only": sym in QUOTE_SYMBOLS,
        }
        eclose = v_etf.get("close", {}).get("max_abs_diff")
        print(f"{sym}: ETF {len(df_etf)}根K线")
        print(f"  ETF比对: {v_etf.get('status')} close差={eclose}")

        if sym in QUOTE_SYMBOLS:
            # 只取行情的标的：不抓期权、不回填 settle，仅落 ETF 日K
            payload[sym] = {"etf": df_etf}
            print("  quote_only：跳过期权抓取")
            continue

        codes = []
        master_path = DATA / "github_feed" / sym / "option_contracts.csv"
        if not master_path.exists():
            raise RuntimeError(f"{sym}: 缺少合约主表 {master_path}，无法确定近月到期日")
        contracts = pd.read_csv(master_path)
        for ym in months_around(target, contracts):
            codes += fetch_option_list(sym, ym)
        opt = fetch_option_quotes(list(dict.fromkeys(codes)))
        check_date_alignment(target, opt, sym)  # 拒绝历史日期与实时快照混用
        if args.require_closed:
            check_close_time(opt, sym)
        quoted = set(opt["ts_code"].str.extract(r"^(\d+)")[0].dropna())
        missing_codes = sorted(set(codes) - quoted)
        if missing_codes:
            raise RuntimeError(f"{sym}: {len(missing_codes)} 个合约快照缺失: {missing_codes[:10]}")
        boot_opt = DATA.parent / "data" / "github_feed" / sym / "option_daily.csv"
        cache_opt = DATA / "_exchange_cache" / (
            "SSE_opt_daily.csv" if EX_SYMBOLS[sym] == "SSE" else "SZSE_opt_daily.csv"
        )
        local_opt = pd.read_csv(boot_opt if boot_opt.exists() else cache_opt)
        v_opt = validate(opt, local_opt, ["close", "vol", "amount", "pre_settle", "oi"])

        reports["symbols"][sym].update({
            "option_rows": len(opt),
            "option_contracts": len(codes),
            "validation_option": v_opt,
        })
        # 快照的 pre_settle = 前一交易日结算价，可反推补齐 T-1 的 settle。
        # 用 ETF 日K 的真实前一交易日，不能用 trade_date-1（会落到周末）。
        dates = sorted(int(d) for d in df_etf["trade_date"])
        quote_day = int(df_etf["trade_date"].max())
        idx = dates.index(quote_day) if quote_day in dates else -1
        prev_day = dates[idx - 1] if idx > 0 else None
        settle_prev = pd.DataFrame({
            "ts_code": opt["ts_code"],
            "settle_date": prev_day,
            "pre_settle": opt["pre_settle"],
            "_quote_date": opt["trade_date"],
        })
        payload[sym] = {"etf": df_etf, "option": opt, "settle_prev": settle_prev}
        oclose = v_opt.get("close", {}).get("max_abs_diff")
        ovol = v_opt.get("vol", {}).get("max_abs_diff")
        ooi = v_opt.get("oi", {}).get("max_abs_diff")
        print(f"  期权 {len(opt)}合约快照")
        print(f"  期权比对: close差={oclose} vol差={ovol} oi差={ooi}")

    if args.verify_only:
        print("\n--verify-only：未落盘")
        print(json.dumps(reports, ensure_ascii=False, indent=2)[:2500])
        return

    out_dir = OUT_BASE / target
    out_dir.mkdir(parents=True, exist_ok=True)
    for sym, frames in payload.items():
        frames["etf"].to_csv(out_dir / f"{sym}_etf_daily.csv", index=False)
        if sym not in QUOTE_SYMBOLS:
            frames["option"].to_csv(out_dir / f"{sym}_option_daily.csv", index=False)
            frames["settle_prev"].to_csv(out_dir / f"{sym}_settle_prev.csv", index=False)
    (out_dir / "validation.json").write_text(
        json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写入 {out_dir}")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        # 日期不一致等明确错误：给用户干净提示，不输出冗长 traceback
        print(f"错误: {exc}", file=sys.stderr)
        sys.exit(1)
