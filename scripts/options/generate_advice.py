"""生成首页「当前持仓建议」数据 advice.json。

口径：**测算当前点位下的新开仓建议张数**，不是回测末日的真实持仓。
用户可见文案只说「建议多少张」，不使用口径术语。
- 方案来自已定稿的全样本回测结果 report_data.json（primary + 绩效）
- 当前权益取该方案回测末日权益（策略运行到今天的应有资金）
- 当前点位、ATM 认沽合约、保证金要素来自公开源快照 + feed 合约静态信息
- 建议张数复用引擎的 DynamicFloorParams + Contract.collateral_per_contract
  （与回测同源，口径一致）

输出：outputs/backtest/advice.json
用法：
    python scripts/options/generate_advice.py                    # 用最新快照
    python scripts/options/generate_advice.py --date 20261127    # 指定日
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml

from optionlab.backtest.config import DynamicFloorParams, load_backtest_config
from optionlab.backtest.contracts import Contract, resolve_floor

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
BT = PROJECT_ROOT / "outputs" / "backtest"
DATA = PROJECT_ROOT / "data"
FEED = DATA / "github_feed"
OUTPUT = BT / "advice.json"

from universe import advice_symbols  # noqa: E402

SYMBOLS = advice_symbols()
MAX_COLLATERAL_RATIO = 0.8  # 与 config/options/backtest.yaml 一致（张数硬顶）
ACCOUNT_EQUITY = 1_000_000.0  # 新开仓建议的统一测算口径：固定 100 万（非回测权益）


def latest_snapshot_dir() -> Path:
    dirs = sorted((DATA / "_public_snapshot").glob("20*"), reverse=True)
    if not dirs:
        raise RuntimeError("无公开源快照，请先运行 fetch_public_daily.py")
    return dirs[0]


def floor_params_from_registry(registry: dict, sym: str, primary: str) -> DynamicFloorParams:
    """从注册表方案参数构造引擎的 DynamicFloorParams（与回测同源）。"""
    fam = registry["symbols"][sym]["families"][0]
    variant = next(v for v in fam["variants"] if v["key"] == primary)
    p = variant["params"]
    # 复刻 build_report_data.apply_params：band 模式反序列化 bands，
    # formula 模式带全部函数参数（Gompertz/Logistic 等主方案需要）
    from optionlab.backtest.config import BandParams

    kwargs = {
        "enabled": p["strategy.dynamic_floor.enabled"],
        "mode": p["strategy.dynamic_floor.mode"],
    }
    if "strategy.dynamic_floor.bands" in p:
        kwargs["bands"] = [
            BandParams(upper=b["upper"], ratio=b["ratio"])
            for b in p["strategy.dynamic_floor.bands"]
        ]
    for key in (
        "formula_type", "formula_ref", "formula_ref_source", "formula_c",
        "formula_lambda", "formula_alpha", "formula_x0", "formula_b", "formula_k",
    ):
        fk = f"strategy.dynamic_floor.{key}"
        if fk in p:
            kwargs[key] = p[fk]
    return DynamicFloorParams(**kwargs)


def pick_atm_put(snap: pd.DataFrame, contracts: pd.DataFrame, spot: float, asof: int):
    """选当月 ATM 认沽：到期日最近且 |K-spot| 最小，排除已到期。"""
    m = snap.merge(
        contracts[["ts_code", "exercise_price", "maturity_date", "call_put",
                   "opt_multiplier", "name"]],
        on="ts_code", how="inner",
    )
    puts = m[m["call_put"].eq("P")].copy()
    puts = puts[puts["maturity_date"].astype(int) >= asof]
    if puts.empty:
        return None
    # 最近到期月
    nearest = int(puts["maturity_date"].min())
    puts = puts[puts["maturity_date"].astype(int) == nearest]
    puts["dist"] = (puts["exercise_price"] - spot).abs()
    puts = puts.sort_values(["dist", "exercise_price"])
    return puts.iloc[0]


def resolve_generated_at(snapshot_date: str, now: str | None = None) -> str:
    """快照日没变就沿用旧 generated_at，避免周末空转产生假提交。"""
    fresh = now or datetime.now().astimezone().isoformat(timespec="seconds")
    path = BT / "advice.json"
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if old.get("meta", {}).get("snapshot_date") == snapshot_date:
                return old["meta"].get("generated_at") or fresh
        except (json.JSONDecodeError, KeyError, OSError):
            pass  # 旧文件损坏时用新时间戳，不阻断
    return fresh


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="快照日期 YYYYMMDD；默认最新")
    args = ap.parse_args()

    snap_dir = (DATA / "_public_snapshot" / args.date) if args.date else latest_snapshot_dir()
    asof = int(snap_dir.name)
    report = json.loads((BT / "report_data.json").read_text(encoding="utf-8"))
    registry = yaml.safe_load(
        (PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml").read_text(encoding="utf-8")
    )
    cfg = load_backtest_config()

    # 回测权益的基准区间：所有标的共用同一回测窗口，取并集范围。
    # 明确标注可避免把旧权益误认为实时权益——权益来自 fixed 回测，不随行情更新。
    equity_dates = [
        d for s in report["symbols"].values()
        for d in (s.get("equity", {}).get("dates") or [])
    ]
    backtest_window = {
        "start": min(equity_dates) if equity_dates else None,
        "end": max(equity_dates) if equity_dates else None,
    }

    generated_at = resolve_generated_at(snap_dir.name)

    out = {
        "meta": {
            "generated_at": generated_at,
            "snapshot_date": snap_dir.name,
            "basis": "按当前点位与策略参数测算的新开仓建议张数（非回测真实持仓）",
            "source": "方案与业绩来自全样本回测；账户权益统一假设 100 万；"
            "点位/合约/保证金要素来自公开源快照",
            "account_equity": ACCOUNT_EQUITY,
            "equity_basis": "统一按 100 万账户权益测算（非回测权益末值）",
            "equity_asof": backtest_window["end"],
            "equity_window": backtest_window,
            "caveat": "仅供研究，非投资建议。张数按策略规定的仓位规则测算。",
        },
        "symbols": {},
    }

    for sym in SYMBOLS:
        etf = pd.read_csv(snap_dir / f"{sym}_etf_daily.csv")
        snap = pd.read_csv(snap_dir / f"{sym}_option_daily.csv")
        contracts = pd.read_csv(FEED / sym / "option_contracts.csv")
        s = report["symbols"][sym]
        primary = s["primary"]
        floor_cfg = floor_params_from_registry(registry, sym, primary)
        perf = s["variants"][primary]["perf"]

        spot = float(etf["close"].iloc[-1])
        spot_prev = float(etf["close"].iloc[-2]) if len(etf) >= 2 else spot
        change_pct = (spot / spot_prev - 1.0) if spot_prev > 0 else None
        equity = ACCOUNT_EQUITY  # 统一按 100 万账户权益测算新开仓建议
        floor_ratio = resolve_floor(spot, floor_cfg)

        atm = pick_atm_put(snap, contracts, spot, asof)
        if atm is None:
            out["symbols"][sym] = {
                "spot": spot, "change_pct": change_pct, "primary": primary,
                "primary_label": next(v for v in registry["symbols"][sym]["families"][0]["variants"]
                                      if v["key"] == primary)["label"],
                "performance": perf, "status": "无可用认沽合约，无法给出建议张数",
                "floor_ratio": floor_ratio, "equity": equity,
            }
            continue

        # 标的前收盘价 spot_prev 已在上方从 ETF 日 K 倒数第二根取得
        contract = Contract(
            ts_code=atm["ts_code"],
            exercise_price=float(atm["exercise_price"]),
            multiplier=float(atm["opt_multiplier"]),
            maturity_date=pd.Timestamp(str(int(atm["maturity_date"]))),
            settle=float(atm["close"]),
            volume=float(atm["vol"] or 0),
            open_interest=0.0,
            is_standard=True,
            call_put="P",
            name=str(atm["name"]),
            pre_settle=float(atm["pre_settle"] or 0),
            spot_pre_close=spot_prev,
            margin_buffer=cfg.strategy.margin_buffer,
        )
        per_collateral = contract.collateral_per_contract
        floor_count = int(equity * floor_ratio // per_collateral)
        cap_count = int(equity * MAX_COLLATERAL_RATIO // per_collateral)
        actual_count = min(floor_count, cap_count)
        premium_per = contract.premium_per_contract

        out["symbols"][sym] = {
            "spot": spot,
            "change_pct": change_pct,
            "primary": primary,
            "primary_label": next(v for v in registry["symbols"][sym]["families"][0]["variants"]
                                  if v["key"] == primary)["label"],
            "performance": {
                "annualized_return": perf["annualized_return"],
                "max_drawdown": perf["max_drawdown"],
                "calmar_ratio": perf["calmar_ratio"],
            },
            "equity": round(equity, 2),
            "floor_ratio": round(floor_ratio, 4),
            "atm": {
                "ts_code": atm["ts_code"],
                "name": contract.name,
                "strike": contract.exercise_price,
                "maturity": str(int(atm["maturity_date"])),
                "current_price": round(contract.settle, 4),
                "pre_settle": round(contract.pre_settle, 4),
            },
            "collateral_per_contract": round(per_collateral, 2),
            "floor_count": floor_count,
            "cap_count": cap_count,
            "recommended_min_count": actual_count,
            "premium_per_contract": round(premium_per, 2),
            "premium_total": round(premium_per * actual_count, 2),
            "status": "ok",
        }
        print(f"{sym}: 点位{spot:.3f} 方案{primary} 下限比例{floor_ratio:.0%} "
              f"ATM{contract.name}({contract.exercise_price:.2f}) 保证金/张{per_collateral:,.0f} "
              f"下限{floor_count}张 上限{cap_count}张 → 建议≥{actual_count}张 "
              f"权利金{premium_per*actual_count:,.0f}")

    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"建议数据写入: {OUTPUT}")


if __name__ == "__main__":
    main()
