"""回测配置加载与校验。"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from optionlab.config import PROJECT_ROOT

DEFAULT_BACKTEST_CONFIG = PROJECT_ROOT / "config" / "options" / "backtest.yaml"


class BacktestParams(BaseModel):
    """回测基本参数。"""

    model_config = ConfigDict(extra="forbid")

    capital: float = Field(gt=0)
    symbol: str = Field(pattern=r"^\d{6}$")
    start: str | None = None
    end: str | None = None


class BandParams(BaseModel):
    """价格区间下限档位：价格 < upper 时取 ratio。"""

    model_config = ConfigDict(extra="forbid")

    upper: float = Field(gt=0)
    ratio: float = Field(ge=0, le=1)


class DynamicFloorParams(BaseModel):
    """动态下限参数：标的价格越高，下限越低。

    band 模式：按价格区间查表（含冗余档位）。
    formula 模式：单一表达式函数，x = 现价 / 参考价（归一化后跨标的可比）。
      支持 constant / reciprocal / rational / exponential / power / logistic，
      全部单调递减、无分段、无截断。默认 reciprocal 保持旧 formula_k 行为。
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    mode: str = Field(default="band", pattern=r"^(band|formula)$")
    bands: list[BandParams] = Field(default_factory=list)
    bands_step10: list[BandParams] = Field(default_factory=list)  # 对照用备选档位
    # 旧反比例参数（formula_type=reciprocal 时使用）
    formula_k: float = Field(default=0.5, gt=0)
    # 函数族参数（mode=formula 时按 formula_type 选用）
    formula_type: str = Field(
        default="reciprocal",
        pattern=(
            r"^(reciprocal|constant|rational|exponential|power|logistic|"
            r"gompertz|probit)$"
        ),
    )
    formula_ref: float = Field(default=1.0, gt=0)  # 参考价：x = spot / formula_ref
    formula_ref_source: str = Field(default="")  # 来源声明，如 median_full_sample；
                                                  # 仅审计用，不参与计算
    formula_c: float = Field(default=0.2, gt=0)  # 上限/尺度
    formula_lambda: float = Field(default=1.0, gt=0)  # 衰减率
    formula_alpha: float = Field(default=1.0, gt=0)  # 幂指数
    formula_x0: float = Field(default=1.0, gt=0)  # logistic/gompertz/probit 拐点
    formula_b: float = Field(default=1.0, gt=0)  # gompertz 内层尺度

    @field_validator("bands")
    @classmethod
    def _bands_sorted(cls, value: list[BandParams]) -> list[BandParams]:
        """档位必须按 upper 升序，便于区间查找。"""
        uppers = [b.upper for b in value]
        if uppers != sorted(uppers):
            raise ValueError("bands 必须按 upper 升序排列")
        return value


class CountBandParams(BaseModel):
    """价格区间张数档位：价格 < upper 时取 count 张。"""

    model_config = ConfigDict(extra="forbid")

    upper: float = Field(gt=0)
    count: int = Field(ge=0)


class VolFilterParams(BaseModel):
    """波动率开关（检索到的中金状态机思路）：RV 高于分位才开仓。

    enabled: 是否启用
    window: 已实现波动率窗口（交易日）
    min_percentile: RV 60 日滚动分位下限，低于则不卖 Put
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    window: int = Field(default=20, ge=5, le=120)
    min_percentile: float = Field(default=0.5, ge=0, le=1)


class ExitRulesParams(BaseModel):
    """检索到的卖方风控规则（默认关闭，不影响基准回测）。

    max_rolls: 同一仓位最多滚动次数，超过则平仓离场（防"越救越深"）。
    stop_loss_premium_multiple: 浮亏达初始权利金的 N 倍时平仓离场。
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    max_rolls: int | None = Field(default=None, ge=1, le=20)
    stop_loss_premium_multiple: float | None = Field(default=None, gt=0, le=20)


class CountByPriceParams(BaseModel):
    """按标的价格区间直接指定张数（替代资金比例计算）。

    张数固定，不随权益变化，更直观。需按 upper 升序排列。
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    bands: list[CountBandParams] = Field(default_factory=list)

    @field_validator("bands")
    @classmethod
    def _bands_sorted(cls, value: list[CountBandParams]) -> list[CountBandParams]:
        uppers = [b.upper for b in value]
        if uppers != sorted(uppers):
            raise ValueError("count bands 必须按 upper 升序排列")
        return value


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
    max_contracts: int | None = Field(default=None, gt=0)  # 绝对张数上限（None=不限制，对照实验用）
    margin_buffer: float = Field(default=0.0, ge=0, le=2)  # 券商保证金上浮（0.2=上浮20%）
    dynamic_floor: DynamicFloorParams = Field(default_factory=DynamicFloorParams)
    count_by_price: CountByPriceParams = Field(default_factory=CountByPriceParams)
    entry_moneyness: str = Field(pattern=r"^atm$")
    tie_break: str = Field(pattern=r"^(otm|itm)$")
    strike_offset: int = Field(default=0, ge=0, le=5)  # 虚值档数偏移（0=严格ATM）
    roll_days_before_expiry: int = Field(gt=0, le=30)
    target_month: str = Field(pattern=r"^next$")
    allow_quarterly_fallback: bool = True
    prefer_standard_contract: bool = True
    hold_through_dividend: bool = True
    net_credit_roll: NetCreditParams = Field(default_factory=NetCreditParams)
    exit_rules: ExitRulesParams = Field(default_factory=ExitRulesParams)
    vol_filter: VolFilterParams = Field(default_factory=VolFilterParams)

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
