"""数据校验测试。"""

from __future__ import annotations

import pandas as pd

from optionlab.schema.validate import validate_frames


def test_valid_frames_pass(synthetic_option_data: tuple) -> None:
    etf, contracts, daily = synthetic_option_data
    report = validate_frames(etf, contracts, daily)
    assert report.ok
    assert report.row_counts["option_daily"] == 2


def test_duplicate_key_is_reported(synthetic_option_data: tuple) -> None:
    etf, contracts, daily = synthetic_option_data
    duplicated = pd.concat([daily, daily.iloc[[0]]], ignore_index=True)
    report = validate_frames(etf, contracts, duplicated)
    codes = {issue.code for issue in report.issues}
    assert "DUPLICATE_KEY" in codes


def test_unknown_contract_is_reported(synthetic_option_data: tuple) -> None:
    etf, contracts, daily = synthetic_option_data
    daily.loc[0, "ts_code"] = "UNKNOWN"
    report = validate_frames(etf, contracts, daily)
    codes = {issue.code for issue in report.issues}
    assert "UNKNOWN_CONTRACT" in codes


def test_missing_column_is_reported(synthetic_option_data: tuple) -> None:
    etf, contracts, daily = synthetic_option_data
    report = validate_frames(etf.drop(columns=["close"]), contracts, daily)
    codes = {issue.code for issue in report.issues}
    assert "MISSING_COLUMNS" in codes
