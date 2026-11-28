"""校验原始数据：字段完备性、主键唯一性、日期口径、跨表引用一致性。

校验只读取本地 CSV，不访问网络；缺失的记录会被明确列出，不做填补。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .fields import (
    DATE_COLUMNS,
    ETF_DAILY_COLUMNS,
    NUMERIC_COLUMNS,
    OPTION_CONTRACTS_COLUMNS,
    OPTION_DAILY_COLUMNS,
)


@dataclass(frozen=True)
class ValidationIssue:
    """单条校验问题。"""

    dataset: str
    code: str
    message: str
    sample: tuple[str, ...] = ()


@dataclass
class ValidationReport:
    """校验结果汇总。"""

    issues: list[ValidationIssue] = field(default_factory=list)
    row_counts: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """是否没有质量问题。"""
        return not self.issues

    def add(self, issue: ValidationIssue) -> None:
        self.issues.append(issue)

    def to_frame(self) -> pd.DataFrame:
        """转为便于落盘的表格。"""
        if not self.issues:
            return pd.DataFrame(columns=["dataset", "code", "message", "sample"])
        return pd.DataFrame(
            [
                {
                    "dataset": i.dataset,
                    "code": i.code,
                    "message": i.message,
                    "sample": "|".join(i.sample),
                }
                for i in self.issues
            ]
        )


def _check_columns(
    name: str, frame: pd.DataFrame, required: tuple[str, ...], report: ValidationReport
) -> None:
    missing = [col for col in required if col not in frame.columns]
    if missing:
        report.add(
            ValidationIssue(name, "MISSING_COLUMNS", f"缺失字段: {', '.join(missing)}")
        )


def _check_dates(
    name: str, frame: pd.DataFrame, report: ValidationReport
) -> None:
    for column in DATE_COLUMNS[name]:
        if column not in frame.columns:
            continue
        if not pd.api.types.is_datetime64_any_dtype(frame[column]):
            report.add(
                ValidationIssue(name, "DATE_NOT_NORMALIZED", f"日期字段未归一: {column}")
            )
        elif frame[column].isna().any():
            count = int(frame[column].isna().sum())
            report.add(
                ValidationIssue(
                    name, "DATE_NULL", f"日期字段存在 {count} 个空值: {column}"
                )
            )


def _check_numeric(
    name: str, frame: pd.DataFrame, report: ValidationReport
) -> None:
    for column in NUMERIC_COLUMNS[name]:
        if column not in frame.columns:
            continue
        if not pd.api.types.is_numeric_dtype(frame[column]):
            report.add(
                ValidationIssue(name, "NUMERIC_TYPE", f"数值字段非数值类型: {column}")
            )


def _check_duplicates(
    name: str, frame: pd.DataFrame, keys: tuple[str, ...], report: ValidationReport
) -> None:
    if any(key not in frame.columns for key in keys):
        return
    duplicated = frame.duplicated(subset=list(keys), keep=False)
    if duplicated.any():
        sample = frame.loc[duplicated, list(keys)].astype(str).head(5)
        tuples = tuple("+".join(row) for row in sample.itertuples(index=False, name=None))
        report.add(
            ValidationIssue(
                name,
                "DUPLICATE_KEY",
                f"主键 {keys} 存在 {int(duplicated.sum())} 行重复",
                tuples,
            )
        )


def validate_frames(
    etf_daily: pd.DataFrame,
    option_contracts: pd.DataFrame,
    option_daily: pd.DataFrame,
) -> ValidationReport:
    """校验三张表及其引用关系。

    Args:
        etf_daily: 标的 ETF 日线。
        option_contracts: 期权合约主表。
        option_daily: 期权日线。

    Returns:
        校验报告，包含全部问题，不因单个问题提前中断。
    """
    report = ValidationReport()
    frames = {
        "etf_daily": (etf_daily, ETF_DAILY_COLUMNS),
        "option_contracts": (option_contracts, OPTION_CONTRACTS_COLUMNS),
        "option_daily": (option_daily, OPTION_DAILY_COLUMNS),
    }
    for name, (frame, required) in frames.items():
        report.row_counts[name] = len(frame)
        _check_columns(name, frame, required, report)
        _check_dates(name, frame, report)
        _check_numeric(name, frame, report)

    _check_duplicates("etf_daily", etf_daily, ("ts_code", "date"), report)
    _check_duplicates("option_contracts", option_contracts, ("ts_code",), report)
    _check_duplicates("option_daily", option_daily, ("ts_code", "trade_date"), report)

    if "call_put" in option_contracts.columns:
        invalid = option_contracts.loc[
            ~option_contracts["call_put"].isin(["C", "P"]), "call_put"
        ]
        if not invalid.empty:
            report.add(
                ValidationIssue(
                    "option_contracts",
                    "INVALID_CALL_PUT",
                    f"call_put 仅允许 C/P，发现 {len(invalid)} 行异常",
                    tuple(sorted(set(invalid.dropna().astype(str)))[:5]),
                )
            )

    if "close" in option_daily.columns:
        negative = option_daily["close"].dropna().lt(0)
        if negative.any():
            report.add(
                ValidationIssue(
                    "option_daily",
                    "NEGATIVE_PRICE",
                    f"close 存在 {int(negative.sum())} 行负值",
                )
            )

    if {"ts_code"}.issubset(option_contracts.columns) and {
        "ts_code"
    }.issubset(option_daily.columns):
        known = set(option_contracts["ts_code"].dropna())
        unknown = set(option_daily["ts_code"].dropna()) - known
        if unknown:
            report.add(
                ValidationIssue(
                    "option_daily",
                    "UNKNOWN_CONTRACT",
                    f"日线中存在 {len(unknown)} 个合约主表未收录的 ts_code",
                    tuple(sorted(unknown)[:5]),
                )
            )

    if {"exercise_price"}.issubset(option_contracts.columns):
        nonpositive = option_contracts["exercise_price"].dropna().le(0)
        if nonpositive.any():
            report.add(
                ValidationIssue(
                    "option_contracts",
                    "NONPOSITIVE_STRIKE",
                    f"行权价存在 {int(nonpositive.sum())} 行非正值",
                )
            )

    return report
