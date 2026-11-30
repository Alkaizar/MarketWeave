"""ETF 网格 study 入口（510300）。

流程：读 config/etf/grid_510300.yaml → 展开搜索空间为 trial →
IS 区间跑回测并按卡玛选主 → 平原检验 + DSR 校正 →
主规格在 OOS 区间仅验证一次 → 写 outputs/etf/grid_510300_study.json。

用法：
    python scripts/etf/etf_grid_study.py              # 全量 trial
    python scripts/etf/etf_grid_study.py --limit 12   # 冒烟测试
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd
from statistics import NormalDist

import numpy as np
import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from optionlab.etf.grid import (  # noqa: E402
    Setup,
    SignalParams,
    load_daily,
    metrics,
    run_backtest,
)

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "grid_510300.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "grid_510300_study.json"


def build_trials(cfg: dict) -> list[tuple[str, SignalParams]]:
    s = cfg["search"]
    d = cfg["derived"]
    keys = ["center", "step_type", "bands", "sizing", "init_position"]
    trials = []
    for combo in itertools.product(*[s[k] for k in keys]):
        spec = dict(zip(keys, combo, strict=True))
        # boll_mid 与 ma20 中心线相同 → 强制 sigma_2 带以形成真实差异，并去重
        dedup = dict(spec)
        if dedup["center"] == "boll_mid":
            dedup["bands"] = "sigma_2"
        name = "_".join(f"{k}{v}" for k, v in dedup.items())
        trials.append((name, SignalParams(**dedup, **d)))
    seen = set()
    uniq = []
    for name, p in trials:
        if name in seen:
            continue
        seen.add(name)
        uniq.append((name, p))
    return uniq


def dsr(sharpe: float, rets: np.ndarray, n_trials: int) -> dict:
    """Deflated Sharpe Ratio（Bailey & López de Prado）。"""
    t = len(rets)
    if t < 3 or n_trials < 2:
        return {"dsr": 1.0 if sharpe > 0 else 0.0, "sr0": 0.0, "n_trials": n_trials}
    g3 = float(pd_skew(rets))
    g4 = float(pd_kurt(rets)) + 3.0  # pandas 超额峰度 → 普通峰度
    denom = (1 - sharpe * g3 + ((g4 - 1) / 4) * sharpe**2) / (t - 1)
    sigma_sr = math.sqrt(max(denom, 1e-12))
    euler = 0.5772156649
    nd = NormalDist()
    sr0 = sigma_sr * (
        (1 - euler) * nd.inv_cdf(1 - 1 / n_trials)
        + euler * nd.inv_cdf(1 - 1 / (n_trials * math.e))
    )
    value = float(nd.cdf((sharpe - sr0) / sigma_sr))
    return {"dsr": value, "sr0": float(sr0), "n_trials": n_trials,
            "sigma_sr": float(sigma_sr)}


def pd_skew(x: np.ndarray) -> float:
    m = x.mean()
    s = x.std(ddof=0)
    return float(((x - m) ** 3).mean() / s**3) if s > 0 else 0.0


def pd_kurt(x: np.ndarray) -> float:
    m = x.mean()
    s = x.std(ddof=0)
    return float(((x - m) ** 4).mean() / s**4 - 3) if s > 0 else 0.0


def run_one(df: pd.DataFrame, params: SignalParams, setup: Setup, key: str) -> dict:
    res = run_backtest(df, params, setup)
    met = metrics(res["equity"])
    return {"specification": key, "signal_params": params.__dict__, "metrics": met,
            "n_trades": len(res["trades"])}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="仅跑前 N 个 trial（冒烟测试）")
    args = ap.parse_args()

    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    su = cfg["setup"]
    setup = Setup(
        symbol=su["symbol"], capital=su["capital"], commission=su["commission"],
        min_commission=su["min_commission"], slippage=su["slippage"],
        stamp_tax=su["stamp_tax"], is_start=su["is_start"], is_end=su["is_end"],
        oos_start=su["oos_start"], oos_end=su["oos_end"],
    )
    data_path = PROJECT_ROOT / su["data"]
    is_df = load_daily(data_path, setup.is_start, setup.is_end)
    oos_df = load_daily(data_path, setup.oos_start, setup.oos_end)

    trials = build_trials(cfg)
    if args.limit:
        trials = trials[: args.limit]

    # IS：全部 trial 跑回测，按卡玛选主
    is_results = []
    for i, (name, params) in enumerate(trials, 1):
        r = run_one(is_df, params, setup, name)
        r["trial_id"] = i
        r["status"] = "Complete"
        is_results.append(r)
        if args.limit is None and i % 50 == 0:
            print(f"  IS trials {i}/{len(trials)}", flush=True)

    primary = max(is_results, key=lambda r: r["metrics"]["calmar"])
    n_trials = len(is_results)

    # 平原检验：逐维度换相邻值，看卡玛 CV 与最差邻点比例
    neighbor_metrics = []
    keys = list(cfg["search"].keys())
    primary_dict = primary["signal_params"]
    for k in keys:
        vals = cfg["search"][k]
        if k not in primary_dict or primary_dict[k] not in vals:
            continue
        idx = vals.index(primary_dict[k])
        for j in (idx - 1, idx + 1):
            if 0 <= j < len(vals):
                alt = dict(primary_dict)
                alt[k] = vals[j]
                p2 = SignalParams(**alt)
                r2 = run_one(is_df, p2, setup, f"neighbor_{k}_{vals[j]}")
                neighbor_metrics.append(r2["metrics"]["calmar"])
    cv = float(np.std(neighbor_metrics) / np.mean(neighbor_metrics)) if neighbor_metrics else 0.0
    worst_ratio = (
        float(min(neighbor_metrics) / primary["metrics"]["calmar"])
        if neighbor_metrics else 1.0
    )
    plat = cfg["selection"]["plateau"]
    plateau_pass = bool(cv <= plat["cv_max"] and worst_ratio >= plat["worst_neighbor_ratio"])

    # DSR：用主规格 IS 日收益算（N = 全 trial 数）
    res = run_backtest(is_df, SignalParams(**primary["signal_params"]), setup)
    eq = np.asarray(res["equity"])
    rets = np.diff(eq) / eq[:-1]
    dsr_info = dsr(primary["metrics"]["sharpe"], rets, n_trials)

    # OOS：主规格只验证一次，不参与寻优
    oos = run_one(oos_df, SignalParams(**primary["signal_params"]), setup,
                  f"oos_{primary['specification']}")
    bh_oos = metrics((oos_df["close"] / oos_df["close"].iloc[0] * setup.capital).to_numpy())

    # OOS 按自然年分段：从同一条连续净值曲线切片，不重置建仓（保留路径依赖）
    oos_res = run_backtest(oos_df, SignalParams(**primary["signal_params"]), setup)
    oos_eq = np.asarray(oos_res["equity"])
    oos_years = pd.Series([d[:4] for d in oos_res["dates"]])
    yearly = {}
    for year, idx in oos_years.groupby(oos_years).groups.items():
        pos = list(idx)
        seg = oos_eq[pos]
        # 段内收益以上一年末权益为基准；首段以 OOS 首日权益为基准
        base = oos_eq[pos[0] - 1] if pos[0] > 0 else seg[0]
        bh = oos_df["close"].to_numpy()
        yearly[year] = {
            "grid_return": float(seg[-1] / base - 1),
            "buy_hold_return": float(bh[pos[-1]] / bh[pos[0] - 1] - 1) if pos[0] > 0
                               else float(bh[pos[-1]] / bh[pos[0]] - 1),
            "max_drawdown": metrics(seg)["max_drawdown"],
            "n_days": len(pos),
        }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_grid_study.py",
            "family": cfg["family"],
            "symbol": setup.symbol,
            "data": su["data"],
            "is": [setup.is_start, setup.is_end],
            "oos": [setup.oos_start, setup.oos_end],
            "n_trials": n_trials,
            "limit_mode": bool(args.limit),
        },
        "setup": su,
        "fixed": cfg["fixed"],
        "search": {k: cfg["search"][k] for k in cfg["search"]},
        "primary": primary,
        "plateau": {"cv": cv, "worst_neighbor_ratio": worst_ratio, "pass": plateau_pass,
                    "n_neighbors": len(neighbor_metrics)},
        "dsr": dsr_info,
        "oos": oos,
        "oos_buy_hold": bh_oos,
        "oos_yearly": yearly,
        "trials": is_results,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "n_trials": n_trials,
        "primary": primary["specification"],
        "is_calmar": round(primary["metrics"]["calmar"], 4),
        "is_return": round(primary["metrics"]["total_return"], 4),
        "plateau_pass": plateau_pass, "cv": round(cv, 4),
        "dsr": round(dsr_info["dsr"], 4),
        "oos_return": round(oos["metrics"]["total_return"], 4),
        "oos_calmar": round(oos["metrics"]["calmar"], 4),
        "out": str(OUT_PATH),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
