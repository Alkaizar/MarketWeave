"""固定起点网格稳健性脚本测试：合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "etf"))

from optionlab.etf.grid_extreme import Setup  # noqa: E402

SETUP = Setup(
    symbol="TEST", capital=1_000_000, commission=0.0001,
    min_commission=0, slippage=0, stamp_tax=0, cash_interest=0.02,
)
FIXED = {"lookback": 100, "grids": 20, "sizing": "equal_amount", "init_position": 0.5}


def make_data(n: int = 400) -> tuple[pd.DataFrame, pd.DataFrame]:
    dates = pd.bdate_range("2020-01-01", periods=n)
    x = np.linspace(0, 14 * np.pi, n)
    close = 4.0 + 0.4 * np.sin(x) + 0.004 * x
    full = pd.DataFrame(
        {"date": dates, "open": close, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )
    start = "2021-01-04"
    df = full[full["date"] >= pd.Timestamp(start)].reset_index(drop=True)
    return full, df


def test_alpha_decomposition():
    from etf_grid_robustness import cell
    full, df = make_data()
    r = cell(full, df, 20, SETUP, FIXED, "2021-01-04")
    assert r["grid_alpha"] == r["return"] - r["hold_half_return"]
    assert r["excess"] == r["return"] - r["benchmark_return"]


def test_grid_variants_run():
    from etf_grid_robustness import cell
    full, df = make_data()
    for g in (15, 20, 25):
        r = cell(full, df, g, SETUP, FIXED, "2021-01-04")
        assert np.isfinite(r["grid_alpha"])
        assert r["trades"] > 0


def test_matrix_shape():
    import yaml
    cfg = yaml.safe_load(
        (PROJECT_ROOT / "config" / "etf" / "grid_robustness.yaml")
        .read_text(encoding="utf-8")
    )
    assert len(cfg["setup"]["symbols"]) == 2
    assert len(cfg["intervals"]) == 3
    assert len(cfg["fixed"]["grids"]) == 3


def test_more_grids_more_trades():
    from etf_grid_robustness import cell
    full, df = make_data()
    r15 = cell(full, df, 15, SETUP, FIXED, "2021-01-04")
    r25 = cell(full, df, 25, SETUP, FIXED, "2021-01-04")
    assert r25["trades"] >= r15["trades"]
