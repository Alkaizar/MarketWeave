"""回测配置加载与校验。"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from optionlab.config import PROJECT_ROOT

DEFAULT_BACKTEST_CONFIG = PROJECT_ROOT / "config" / "backtest.yaml"


class BacktestParams(BaseModel):
    """回测基本参数。"""

    model_config = ConfigDict(extra="forbid")

    capital: float = Field(gt=0)
    symbol: str = Field(pattern=r"^\d{6}$")
    start: str | None = None
    end: str | None = None


class NetCreditParams(BaseModel):
    """净贷记滚仓参数。"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    buffer: float = Field(ge=0, le=1)
    max_strike_steps: int = Field(gt=0, le=50)


class StrategyParams(BaseModel):
    """卖沽移仓策略参数。

    术语：ATM=平值，OTM=虚值，Roll Out=向后展期，
    Net Credit Roll=净贷记滚仓，Cash-Secured=现金担保。
    """

    model_config = ConfigDict(extra="forbid")

    collateral_ratio: float = Field(gt=0, le=1)  # 下限（保底仓位）
    max_collateral_ratio: float = Field(gt=0, le=1)  # 上限（张数硬顶）
    entry_moneyness: str = Field(pattern=r"^atm$")
    tie_break: str = Field(pattern=r"^(otm|itm)$")
    roll_days_before_expiry: int = Field(gt=0, le=30)
    target_month: str = Field(pattern=r"^next$")
    allow_quarterly_fallback: bool = True
    prefer_standard_contract: bool = True
    hold_through_dividend: bool = True
    net_credit_roll: NetCreditParams = Field(default_factory=NetCreditParams)

    @field_validator("max_collateral_ratio")
    @classmethod
    def _max_ge_min(cls, value: float, info: ValidationInfo) -> float:
        """上限不得低于下限。"""
        lower = info.data.get("collateral_ratio")
        if lower is not None and value < lower:
            raise ValueError("max_collateral_ratio 不得低于 collateral_ratio")
        return value


class CostParams(BaseModel):
    """交易成本参数。"""

    model_config = ConfigDict(extra="forbid")

    fee_per_contract: float = Field(ge=0)
    slippage_pct: float = Field(ge=0, le=0.1)


class FilterParams(BaseModel):
    """流动性过滤参数。"""

    model_config = ConfigDict(extra="forbid")

    min_settle: float = Field(ge=0)
    min_volume: float = Field(ge=0)
    min_open_interest: float = Field(ge=0)


class OutputParams(BaseModel):
    """输出路径配置。"""

    model_config = ConfigDict(extra="forbid")

    trades: str
    equity: str
    rolls: str
    report: str
    figure: str


class BacktestConfig(BaseModel):
    """回测总配置。"""

    model_config = ConfigDict(extra="forbid")

    backtest: BacktestParams
    strategy: StrategyParams
    costs: CostParams
    filters: FilterParams
    output: OutputParams

    def resolve(self, relative_path: str) -> Path:
        """解析相对路径为项目根目录下的绝对路径。"""
        candidate = (PROJECT_ROOT / relative_path).resolve()
        if not candidate.is_relative_to(PROJECT_ROOT):
            raise ValueError(f"路径越出项目根目录: {relative_path}")
        return candidate


def load_backtest_config(path: Path | str | None = None) -> BacktestConfig:
    """从 YAML 加载回测配置。

    Args:
        path: 配置文件路径，为空时使用默认路径。

    Returns:
        校验后的回测配置。
    """
    config_path = Path(path) if path is not None else DEFAULT_BACKTEST_CONFIG
    if not config_path.is_file():
        raise FileNotFoundError(f"回测配置文件不存在: {config_path}")
    with config_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ValueError(f"配置文件顶层必须是映射: {config_path}")
    return BacktestConfig.model_validate(raw)
