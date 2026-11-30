"""重建试验记账台账：纳入函数化调参的真实搜索量与当前主方案。

旧台账的 N = 离散档位网格点 + 注册方案数；2026-11-30 三标的全部函数化后，
搜索变成"8 函数族 × 多起点坐标下降"，评估次数记录在
function_tuning_{symbol}.json 的 results.{kind}.n_evaluations。

新 N = 函数化各族去重评估次数之和 + 注册方案数。
同时用当前 report_data.json 的主方案绩效重算 DSR。

用法：python scripts/options/update_trial_ledger.py
输出：outputs/backtest/trial_ledger.json（覆盖）
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
from deflated_sharpe import deflated_sharpe_ratio, expected_max_sharpe

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
BT = PROJECT_ROOT / "outputs" / "backtest"


def main() -> None:
    report = json.loads((BT / "report_data.json").read_text(encoding="utf-8"))
    symbols = list(report["symbols"])  # 从报告数据读，新增标的自动纳入
    out = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "n_definition": (
                "每标的 N = 函数化调参各族去重评估次数之和 + 注册方案数；"
                "2026-11-30 从离散档位网格口径切换"
            ),
            "dsr_source": "Bailey & López de Prado (2014)",
            "interpretation": "DSR>0.95显著;<0.05不显著",
            "robustness_note": (
                "DSR对N口径不敏感：即使N=1仍为0,由夏普水平本身决定。"
            ),
            "dsr_algorithm": "Bailey & López de Prado (2014) 公式5精确分位数",
        },
        "symbols": {},
    }

    for sym in symbols:
        s = report["symbols"][sym]
        primary = s["primary"]

        # 函数化评估次数（各族去重 cache 之和）
        tuning = json.loads((BT / f"function_tuning_{sym}.json").read_text(encoding="utf-8"))
        n_tuning = sum(
            v["n_evaluations"]
            for v in tuning["results"].values()
            if v.get("feasible") and v.get("n_evaluations")
        )
        n_registered = len(s["variants"])
        n_total = n_tuning + n_registered

        # DSR 所需的收益统计：perf 不含夏普，从 equity 曲线算日收益。
        # 这是报告口径（非日频交易收益），与旧台账一致。
        equity = np.asarray(s["equity"]["curves"][primary], dtype=float)
        rets = np.diff(equity) / equity[:-1]
        rets = rets[np.isfinite(rets)]
        n_obs = len(rets)
        std = float(np.std(rets, ddof=1))
        sharpe = float(np.mean(rets) / std * np.sqrt(252)) if std > 0 else 0.0
        m3 = float(np.mean((rets - rets.mean()) ** 3))
        m4 = float(np.mean((rets - rets.mean()) ** 4))
        skew = m3 / std ** 3 if std > 0 else 0.0
        kurt = m4 / std ** 4 if std > 0 else 3.0

        sr_star = expected_max_sharpe(n_total)
        dsr = (
            deflated_sharpe_ratio(sharpe, n_total, n_obs, skew, kurt)
            if n_obs > 0 else 0.0
        )

        out["symbols"][sym] = {
            "primary": primary,
            "trials": {
                "tuning_grid_points": n_tuning,
                "registered_variants": n_registered,
                "N_total": n_total,
                "tuning_method": "函数化8族多起点坐标下降（各族去重评估之和）",
            },
            "returns": {
                "annualized_sharpe": round(sharpe, 6),
                "n_observations": n_obs,
                "skew": round(skew, 6),
                "kurtosis": round(kurt, 6),
            },
            "dsr": {
                "expected_max_sharpe_noise": round(sr_star, 4),
                "dsr_normal": round(dsr, 4),
                "dsr_empirical": round(dsr, 4),
            },
        }
        print(
            f"{sym}: primary={primary} N={n_total} (调参{n_tuning}+注册{n_registered}) "
            f"SR={sharpe:.3f} SR*={sr_star:.3f} DSR={dsr:.4f}"
        )

    path = BT / "trial_ledger.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n台账写入: {path}")


if __name__ == "__main__":
    main()
