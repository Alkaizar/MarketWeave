"""ETF 趋势跟踪 walk-forward study 入口（510300）。

流程：读 config → 6 段滚动（IS 5 年调参 / OOS 5 年验证）→
每段 IS 跑 9 组合按卡玛选主 → 平原检验 + DSR → OOS 只验证一次 →
锁定首段规格做对照 → 写 outputs/etf/trend_510300_wf.json。

用法：
    python scripts/etf/etf_trend_study.py
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for sub in ("", "src", "scripts/etf", "scripts/shared"):
    p = PROJECT_ROOT / sub
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from optionlab.etf.trend import (  # noqa: E402
    Setup,
    SignalParams,
    load_daily,
    metrics,
    run_backtest,
)

CFG_PATH = PROJECT_ROOT / "config" / "etf" / "trend_510300.yaml"
OUT_PATH = PROJECT_ROOT / "outputs" / "etf" / "trend_510300_wf.json"


def build_specs(cfg: dict) -> list[SignalParams]:
    """展开 MA fast/slow 搜索空间为 9 个规格。"""
    s = cfg["search"]
    specs = []
    for fast, slow in itertools.product(s["fast"], s["slow"]):
        if fast >= slow:
            continue
        specs.append(SignalParams(fast=fast, slow=slow))
    return specs


def dsr(sharpe: float, rets: np.ndarray, n_trials: int) -> dict:
    """Deflated Sharpe Ratio（Bailey & López de Prado）。"""
    t = len(rets)
    if t < 3 or n_trials < 2:
        return {"dsr": 1.0 if sharpe > 0 else 0.0, "sr0": 0.0, "n_trials": n_trials}
    g3 = _skew(rets)
    g4 = _kurt(rets) + 3.0
    denom = (1 - sharpe * g3 + ((g4 - 1) / 4) * sharpe**2) / (t - 1)
    sigma_sr = math.sqrt(max(denom, 1e-12))
    euler = 0.5772156649
    nd = NormalDist()
    sr0 = sigma_sr * (
        (1 - euler) * nd.inv_cdf(1 - 1 / n_trials)
        + euler * nd.inv_cdf(1 - 1 / (n_trials * math.e))
    )
    value = float(nd.cdf((sharpe - sr0) / sigma_sr))
    return {
        "dsr": value,
        "sr0": float(sr0),
        "n_trials": n_trials,
        "sigma_sr": float(sigma_sr),
    }


def _skew(x: np.ndarray) -> float:
    m = x.mean()
    s = x.std(ddof=0)
    return float(((x - m) ** 3).mean() / s**3) if s > 0 else 0.0


def _kurt(x: np.ndarray) -> float:
    m = x.mean()
    s = x.std(ddof=0)
    return float(((x - m) ** 4).mean() / s**4 - 3) if s > 0 else 0.0


def run_spec(df: pd.DataFrame, spec: SignalParams, setup: Setup) -> dict:
    """跑单规格，返回精简 candidate。"""
    res = run_backtest(df, spec, setup)
    return {
        "spec": {"fast": spec.fast, "slow": spec.slow},
        "metrics": metrics(res["equity"]),
        "n_trades": len(res["trades"]),
        "equity": res["equity"],
        "dates": res["dates"],
    }


def yearly_breakdown(res: dict, df: pd.DataFrame) -> dict:
    """从同一条连续净值按自然年切片，不重新建仓。"""
    eq = np.asarray(res["equity"])
    years = pd.Series([d[:4] for d in res["dates"]])
    close = df["close"].to_numpy()
    out: dict[str, dict] = {}
    for year, idx in years.groupby(years).groups.items():
        pos = list(idx)
        base = eq[pos[0] - 1] if pos[0] > 0 else eq[pos[0]]
        bh_base = close[pos[0] - 1] if pos[0] > 0 else close[pos[0]]
        key = str(year)
        out[key] = {
            "trend_return": float(eq[pos[-1]] / base - 1),
            "buy_hold_return": float(close[pos[-1]] / bh_base - 1),
            "max_drawdown": metrics(eq[pos])["max_drawdown"],
            "n_days": len(pos),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="仅跑前 N 段（冒烟测试）")
    ap.add_argument("--symbol", default=None, help="标的，默认读配置；如 510050")
    args = ap.parse_args()

    cfg_path = CFG_PATH
    out_path = OUT_PATH
    if args.symbol:
        cfg_path = PROJECT_ROOT / "config" / "etf" / f"trend_{args.symbol}.yaml"
        out_path = PROJECT_ROOT / "outputs" / "etf" / f"trend_{args.symbol}_wf.json"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    su = cfg["setup"]
    setup = Setup(
        symbol=su["symbol"],
        capital=su["capital"],
        commission=su["commission"],
        min_commission=su["min_commission"],
        slippage=su["slippage"],
        stamp_tax=su["stamp_tax"],
    )
    data_path = PROJECT_ROOT / su["data"]
    specs = build_specs(cfg)
    segments_cfg = cfg["walk_forward"]["segments"]
    if args.limit:
        segments_cfg = segments_cfg[: args.limit]

    all_segments: list[dict] = []
    locked_spec: SignalParams | None = None

    for seg_idx, seg_cfg in enumerate(segments_cfg):
        is_a, is_b = seg_cfg["is"]
        oos_a, oos_b = seg_cfg["oos"]
        is_df = load_daily(data_path, is_a, is_b)
        oos_df = load_daily(data_path, oos_a, oos_b)

        # IS：9 组合选主
        is_results = []
        for spec in specs:
            r = run_spec(is_df, spec, setup)
            is_results.append(
                {
                    "spec": r["spec"],
                    "metrics": r["metrics"],
                    "n_trades": r["n_trades"],
                }
            )
        primary = max(is_results, key=lambda r: r["metrics"]["calmar"])
        chosen = SignalParams(
            fast=primary["spec"]["fast"], slow=primary["spec"]["slow"]
        )
        if seg_idx == cfg["locked_baseline"]["from_segment"]:
            locked_spec = chosen

        # 平原检验：fast/slow 相邻值组合
        f_vals = cfg["search"]["fast"]
        s_vals = cfg["search"]["slow"]
        fi = f_vals.index(chosen.fast)
        si = s_vals.index(chosen.slow)
        neighbor_calmars = []
        for nf, ns in [
            (fi - 1, si), (fi + 1, si), (fi, si - 1), (fi, si + 1)
        ]:
            if 0 <= nf < len(f_vals) and 0 <= ns < len(s_vals):
                alt = SignalParams(fast=f_vals[nf], slow=s_vals[ns])
                nr = run_spec(is_df, alt, setup)
                neighbor_calmars.append(nr["metrics"]["calmar"])
        cv = (
            float(np.std(neighbor_calmars) / np.mean(neighbor_calmars))
            if neighbor_calmars else 0.0
        )
        worst_ratio = (
            float(min(neighbor_calmars) / primary["metrics"]["calmar"])
            if neighbor_calmars else 1.0
        )
        plat = cfg["selection"]["plateau"]
        plateau_pass = bool(
            cv <= plat["cv_max"] and worst_ratio >= plat["worst_neighbor_ratio"]
        )

        # DSR：用主规格 IS 日收益
        is_res = run_spec(is_df, chosen, setup)
        eq = np.asarray(is_res["equity"])
        rets = np.diff(eq) / eq[:-1]
        dsr_info = dsr(
            primary["metrics"]["sharpe"],
            rets,
            cfg["selection"]["dsr"]["n_trials"],
        )

        # OOS：主规格只验证一次
        oos_res = run_spec(oos_df, chosen, setup)
        bh = metrics(
            (oos_df["close"] / oos_df["close"].iloc[0] * setup.capital).to_numpy()
        )

        all_segments.append(
            {
                "segment": seg_idx + 1,
                "is": [is_a, is_b],
                "oos": [oos_a, oos_b],
                "is_rows": len(is_df),
                "oos_rows": len(oos_df),
                "selected": primary["spec"],
                "is_metrics": primary["metrics"],
                "is_trials": is_results,
                "plateau": {
                    "cv": cv,
                    "worst_neighbor_ratio": worst_ratio,
                    "pass": plateau_pass,
                    "n_neighbors": len(neighbor_calmars),
                },
                "dsr": dsr_info,
                "oos_metrics": oos_res["metrics"],
                "oos_trades": oos_res["n_trades"],
                "oos_buy_hold": bh,
                "oos_yearly": yearly_breakdown(oos_res, oos_df),
            }
        )
        print(
            f"seg {seg_idx + 1}/{len(segments_cfg)} "
            f"IS {primary['spec']['fast']}/{primary['spec']['slow']} "
            f"calmar={primary['metrics']['calmar']:.3f} "
            f"OOS={oos_res['metrics']['total_return']:+.1%}",
            flush=True,
        )

    # 锁定对照：首段规格在所有 OOS 段上不重校准
    locked_cmp: list[dict] = []
    if locked_spec is not None and cfg["locked_baseline"]["enabled"]:
        for seg in all_segments:
            oos_a, oos_b = seg["oos"]
            oos_df = load_daily(data_path, oos_a, oos_b)
            lr = run_spec(oos_df, locked_spec, setup)
            locked_cmp.append(
                {
                    "segment": seg["segment"],
                    "spec": {"fast": locked_spec.fast, "slow": locked_spec.slow},
                    "oos_metrics": lr["metrics"],
                    "rolling_oos_return": seg["oos_metrics"]["total_return"],
                }
            )

    rolling_rets = [s["oos_metrics"]["total_return"] for s in all_segments]
    locked_rets = [r["oos_metrics"]["total_return"] for r in locked_cmp]
    summary = {
        "n_segments": len(all_segments),
        "oos_mean": float(np.mean(rolling_rets)) if rolling_rets else 0.0,
        "oos_median": float(np.median(rolling_rets)) if rolling_rets else 0.0,
        "oos_worst": float(min(rolling_rets)) if rolling_rets else 0.0,
        "oos_win_rate": float(np.mean([r > 0 for r in rolling_rets]))
        if rolling_rets else 0.0,
        "plateau_pass_count": sum(1 for s in all_segments if s["plateau"]["pass"]),
        "note": (
            "OOS 段间重叠 4 年，非独立样本；仅报描述统计，不做显著性推断。"
            "首段 IS 实际起点受数据限制（2012-05-28），MA250 需 250 日预热。"
        ),
    }
    recal = {
        "rolling_mean": summary["oos_mean"],
        "locked_mean": float(np.mean(locked_rets)) if locked_rets else 0.0,
        "gain": (
            float(np.mean(rolling_rets) - np.mean(locked_rets))
            if locked_rets else 0.0
        ),
    }

    payload = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": "scripts/etf/etf_trend_study.py",
            "family": cfg["family"],
            "symbol": setup.symbol,
            "data": su["data"],
            "wf": cfg["walk_forward"],
            "search": cfg["search"],
            "limit_mode": bool(args.limit),
        },
        "setup": su,
        "fixed": cfg["fixed"],
        "summary": summary,
        "recalibration": recal,
        "locked_baseline": locked_cmp,
        "segments": all_segments,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "n_segments": summary["n_segments"],
                "oos_mean": round(summary["oos_mean"], 4),
                "oos_worst": round(summary["oos_worst"], 4),
                "win_rate": round(summary["oos_win_rate"], 4),
                "recalibration_gain": round(recal["gain"], 4),
                "out": str(out_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
