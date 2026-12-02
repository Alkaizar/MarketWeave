"""股债平衡 9 标的扩展脚本测试：合成数据，不读 data/ 原始 CSV。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "etf"))

SU = {
    "capital": 1_000_000, "commission": 0.0001, "min_commission": 0,
    "rebalance": "quarterly",
}


def make_df(n: int = 600) -> pd.DataFrame:
    dates = pd.bdate_range("2018-01-01", periods=n)
    x = np.linspace(0, 16 * np.pi, n)
    close = 4.0 + 0.4 * np.sin(x) + 0.003 * x
    return pd.DataFrame(
        {"date": dates, "open": close, "high": close * 1.01,
         "low": close * 0.99, "close": close}
    )


def test_universe_config_shape():
    import yaml
    cfg = yaml.safe_load(
        (PROJECT_ROOT / "config" / "etf" / "balanced_universe.yaml")
        .read_text(encoding="utf-8")
    )
    assert len(cfg["symbols"]) == 9
    assert len(cfg["stock_ratios"]) == 3
    assert len(cfg["cash_rates"]) == 3
    assert cfg["cash_rates"] == [0.01, 0.02, 0.03]
    assert cfg["setup"]["rebalance_options"] == ["quarterly", "monthly"]


def test_cell_decomposition():
    from etf_balanced_universe import cell
    df = make_df()
    r = cell(df, 0.5, 0.02, "quarterly", SU)
    assert r["contribution"] == r["return"] - r["hold_return"]
    assert r["dd_advantage"] >= 0  # 再平衡组合回撤不深于满仓股票


def test_rate_variants_run():
    from etf_balanced_universe import cell
    df = make_df()
    for rate in (0.01, 0.02, 0.03):
        r = cell(df, 0.5, rate, "quarterly", SU)
        assert np.isfinite(r["contribution"])
        assert r["n_rebalances"] > 0


def test_output_matrix_covers_all():
    import json
    p = json.loads(
        (PROJECT_ROOT / "outputs" / "etf" / "balanced_universe.json")
        .read_text(encoding="utf-8")
    )
    assert len(p["matrix"]) == 9
    assert all(len(v["cells"]) == 18 for v in p["matrix"].values())
