"""选择是否允许抓取当日收盘快照。"""

from __future__ import annotations

import os
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fetch_public_daily import SYMBOLS, fetch_etf_kline


def snapshot_date(now: datetime) -> str | None:
    now = now.astimezone(ZoneInfo("Asia/Shanghai"))
    if time(8, 45) <= now.time() < time(15):
        print("北京时间 08:45–15:00，仅补历史行情")
        return None
    today = now.strftime("%Y%m%d")
    sym = next(iter(SYMBOLS))
    etf = fetch_etf_kline(sym)
    if etf.empty or "trade_date" not in etf.columns:
        raise RuntimeError(f"{sym}: ETF 日线为空，无法判断交易日")
    latest = str(int(etf["trade_date"].max()))
    if now.time() < time(8, 45):
        yesterday = now.date() - timedelta(days=1)
        if yesterday.weekday() < 5 and latest == yesterday.strftime("%Y%m%d"):
            return latest
        print(f"::warning::{sym} 昨日不是有效快照日，ETF 最新日 {latest}，跳过快照")
        return None
    if latest != today:
        print(
            f"::warning::{sym} ETF 最新日 {latest} 不是今天 {today}；"
            "可能是非交易日或行情未更新，跳过快照"
        )
        return None
    return today


def main() -> None:
    day = snapshot_date(datetime.now(ZoneInfo("Asia/Shanghai")))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as file:
            file.write(f"date={day or ''}\n")
    print(f"快照目标日: {day or '跳过'}")


if __name__ == "__main__":
    main()
