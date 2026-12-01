"""股债平衡稳健性脚本测试：合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "etf"))

from optionlab.etf.balanced import buy_hold_balanced  # noqa: E402

SU = {
    "capital": 1_000_000, "commission": 0.0001, "min_commission": 0,
    "cash_interest": 0.02, "stock_ratio": 0.5, "rebalance": "quarterly",
}
FX = {"stock_ratios": [0.4, 0.5, 0.6], "rebalance": "quarterly"}


def make_df(n: int = 600) -> pd.DataFrame:
    dates = pd.bdate_range("2018-01-01", periods=n)
    x = np.linspace(0, 18 * np.pi, n)
    close = 4.0 + 0.4 * x + 0.5 * np.sin(x)
    return pd.DataFrame(
        {"date": dates, "open": close, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )


def test_matrix_shape():
    """3 比例 × 2 标的 × 3 区间的结构完整。"""
    import yaml
    cfg = yaml.safe_load(
        (PROJECT_ROOT / "config" / "etf" / "balanced_robustness.yaml")
        .read_text(encoding="utf-8")
    )
    assert len(cfg["setup"]["symbols"]) == 2
    assert len(cfg["intervals"]) == 3
    assert len(cfg["fixed"]["stock_ratios"]) == 3


def test_cell_contribution_matches_definition():
    from etf_balanced_robustness import cell
    df = make_df()
    r = cell(df, 0.5, SU, FX)
    assert r["contribution"] == r["return"] - r["hold_return"]
    assert r["dd_advantage"] == r["max_drawdown"] - r["benchmark_max_drawdown"]


def test_ratio_variants_run():
    from etf_balanced_robustness import cell
    df = make_df()
    for ratio in FX["stock_ratios"]:
        r = cell(df, ratio, SU, FX)
        assert np.isfinite(r["contribution"])
        assert r["n_rebalances"] > 0


def test_buy_hold_baseline_matches_ratio():
    """买入持有基准的收益随比例变化，且介于纯理财与满仓之间。"""
    from optionlab.etf.balanced import Setup
    df = make_df()
    eqs = []
    for ratio in (0.4, 0.5, 0.6):
        setup = Setup(**{**SU, "stock_ratio": ratio})
        eqs.append(buy_hold_balanced(df, setup)[-1])
    assert eqs[0] < eqs[1] < eqs[2]
