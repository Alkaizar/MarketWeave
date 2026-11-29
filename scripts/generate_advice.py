"""生成首页「当前持仓建议」数据 advice.json。

数据同源原则：持仓合约与方案来自已定稿的全样本回测结果 report_data.json，
行情来自公开源快照 data/_public_snapshot/{date}/（或 Tushare 数据回退）。
不重跑回测、不重选方案——保证建议与报告结论一致。

输出：outputs/backtest/advice.json
用法：
    python scripts/generate_advice.py                    # 用最新快照
    python scripts/generate_advice.py --date 20261127    # 指定日
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BT = PROJECT_ROOT / "outputs" / "backtest"
DATA = PROJECT_ROOT / "data"
OUTPUT = BT / "advice.json"
SYMBOLS = ("510300", "510500", "159915")
ROLL_DAYS_BEFORE_EXPIRY = 5  # 与 config/backtest.yaml 一致
INITIAL_CAPITAL = 1_000_000.0


def latest_snapshot_dir() -> Path:
    dirs = sorted((DATA / "_public_snapshot").glob("20*"), reverse=True)
    if not dirs:
        raise RuntimeError("无公开源快照，请先运行 fetch_public_daily.py")
    return dirs[0]


def load_snapshot(snap_dir: Path, sym: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    etf = pd.read_csv(snap_dir / f"{sym}_etf_daily.csv")
    opt = pd.read_csv(snap_dir / f"{sym}_option_daily.csv")
    return etf, opt


def extract_position(report: dict, sym: str) -> dict:
    """从末笔交易恢复末日实际持仓（引擎末日强制平仓，末笔为 FINAL CLOSE）。"""
    s = report["symbols"][sym]
    trades = s["variants"][s["primary"]]["trades"]
    last = trades[-1]
    if last.get("roll_target") == "FINAL CLOSE":
        code, name = last["closed_ts_code"], last["closed_name"]
        strike, maturity = last["entry_strike"], last["closed_maturity"]
    else:
        code, name = last["opened_ts_code"], last["opened_name"]
        strike, maturity = last["exit_strike"], last["opened_maturity"]
    return {
        "ts_code": code, "name": name, "strike": strike, "maturity": maturity,
        "contracts_count": last["contracts_count"],
        "entry_premium_per_contract": (
            last["entry_premium"] / last["contracts_count"] / 10000
        ),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="快照日期 YYYYMMDD；默认最新")
    args = ap.parse_args()

    snap_dir = (DATA / "_public_snapshot" / args.date) if args.date else latest_snapshot_dir()
    report = json.loads((BT / "report_data.json").read_text(encoding="utf-8"))
    reg_path = PROJECT_ROOT / "config" / "strategy_registry.yaml"
    import yaml
    registry = yaml.safe_load(reg_path.read_text(encoding="utf-8"))

    out = {
        "meta": {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "snapshot_date": snap_dir.name,
            "source": "持仓来自全样本回测末笔；行情来自公开源快照（见 docs/public_data_update.md）",
            "caveat": "仅供研究，非投资建议。公开源持仓量口径与Tushare不同，未用于本建议。",
        },
        "symbols": {},
    }

    for sym in SYMBOLS:
        etf, opt = load_snapshot(snap_dir, sym)
        pos = extract_position(report, sym)
        s = report["symbols"][sym]
        primary = s["primary"]
        fam = registry["symbols"][sym]["families"][0]
        variant = next(v for v in fam["variants"] if v["key"] == primary)

        spot = float(etf["close"].iloc[-1])
        row = opt[opt["ts_code"].str.contains(pos["ts_code"].split(".")[0], regex=False)]
        if row.empty:
            # 合约已退市/不在快照——留空标注，不编造价格
            out["symbols"][sym] = {
                "spot": spot, "primary": primary, "primary_label": variant["label"],
                "performance": s["variants"][primary]["perf"],
                "position": pos, "status": "合约不在最新快照中，无法估值",
                "current_price": None, "unrealized_pnl": None,
            }
            continue
        cur_price = float(row["close"].iloc[0])
        pnl = (pos["entry_premium_per_contract"] - cur_price) * pos["contracts_count"] * 10000
        maturity = pd.Timestamp(pos["maturity"])
        asof = pd.Timestamp(snap_dir.name)
        days_to_expiry = int((maturity - asof).days)
        if days_to_expiry <= 0:
            # 持仓已到期：report_data.json 的末笔基准已过时，不能继续给建议
            out["symbols"][sym] = {
                "spot": spot, "primary": primary, "primary_label": variant["label"],
                "performance": s["variants"][primary]["perf"],
                "position": pos, "status": "持仓已到期，需重跑全样本回测更新基准",
                "current_price": None, "unrealized_pnl": None,
            }
            print(f"{sym}: 持仓已到期（{pos['maturity']}），跳过估值")
            continue
        days_to_roll = days_to_expiry - ROLL_DAYS_BEFORE_EXPIRY
        if days_to_roll <= 0:
            action = "已到移仓窗口：按策略应买回旧仓、卖出下月平值沽"
        elif days_to_roll <= 5:
            action = "临近移仓窗口：准备买回旧仓，关注下月合约流动性"
        else:
            action = "持有：未到移仓窗口，继续收取时间价值"

        perf = s["variants"][primary]["perf"]
        out["symbols"][sym] = {
            "spot": spot,
            "primary": primary,
            "primary_label": variant["label"],
            "performance": {
                "annualized_return": perf["annualized_return"],
                "max_drawdown": perf["max_drawdown"],
                "calmar_ratio": perf["calmar_ratio"],
            },
            "position": pos,
            "current_price": cur_price,
            "unrealized_pnl": round(pnl, 2),
            "unrealized_pnl_pct_of_capital": round(pnl / INITIAL_CAPITAL, 4),
            "days_to_expiry": days_to_expiry,
            "days_to_roll": days_to_roll,
            "action": action,
            "status": "ok",
        }
        print(f"{sym}: 点位{spot:.3f} 方案{primary} 持仓{pos['name']} {pos['contracts_count']}张 "
              f"现价{cur_price:.4f} 浮盈{pnl:+,.0f} 距移仓{days_to_roll}天")

    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"建议数据写入: {OUTPUT}")


if __name__ == "__main__":
    main()
