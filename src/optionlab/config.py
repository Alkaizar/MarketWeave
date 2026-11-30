"""配置加载与校验。

配置文件只保存路径、标的和参数，不保存任何令牌或凭据。
令牌一律从环境变量读取，见 scripts/options/fetch_data.py。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "options" / "default.yaml"


class DataConfig(BaseModel):
    """原始数据文件约定。"""

    model_config = ConfigDict(extra="forbid")

    root: str = "data"
    derived_dir: str = "derived"
    etf_daily: str = "etf_daily.csv"
    option_contracts: str = "option_contracts.csv"
    option_daily: str = "option_daily.csv"


class UnderlyingConfig(BaseModel):
    """单个 ETF 标的配置。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class AnalysisConfig(BaseModel):
    """分析参数。

    risk_free_rate 与 dividend_yield 允许为空：缺失时相关指标留空，
    不使用估计值填充。
    """

    model_config = ConfigDict(extra="forbid")

    risk_free_rate: float | None = None
    dividend_yield: float | None = None
    day_count_basis: int = Field(default=365, gt=0)
    price_field: str = Field(default="settle", pattern=r"^(settle|close)$")
    min_volume: float = Field(default=1, ge=0)
    min_open_interest: float = Field(default=1, ge=0)
    max_iv: float = Field(default=5.0, gt=0)
    iv_tolerance: float = Field(default=1e-8, gt=0)


class ResearchConfig(BaseModel):
    """研究登记与论文素材路径。"""

    model_config = ConfigDict(extra="forbid")

    registry: str = "research/registry.csv"
    findings_dir: str = "research/findings"
    paper_ready_dir: str = "outputs/paper_ready"


class ProjectConfig(BaseModel):
    """项目配置。"""

    model_config = ConfigDict(extra="forbid")

    project: dict[str, Any] = Field(default_factory=dict)
    data: DataConfig = Field(default_factory=DataConfig)
    underlyings: list[UnderlyingConfig] = Field(min_length=1)
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    research: ResearchConfig = Field(default_factory=ResearchConfig)

    @field_validator("underlyings")
    @classmethod
    def _unique_symbols(cls, value: list[UnderlyingConfig]) -> list[UnderlyingConfig]:
        symbols = [item.symbol for item in value]
        if len(symbols) != len(set(symbols)):
            raise ValueError("underlyings 中存在重复 symbol")
        return value

    def resolve(self, relative_path: str) -> Path:
        """把相对路径解析为绝对路径，拒绝逃出项目根目录的路径。"""
        candidate = (PROJECT_ROOT / relative_path).resolve()
        if not candidate.is_relative_to(PROJECT_ROOT):
            raise ValueError(f"路径越出项目根目录: {relative_path}")
        return candidate

    @property
    def data_root(self) -> Path:
        return self.resolve(self.data.root)

    @property
    def derived_dir(self) -> Path:
        return self.resolve(self.data.derived_dir)

    @property
    def paper_ready_dir(self) -> Path:
        return self.resolve(self.research.paper_ready_dir)


def load_config(path: Path | str | None = None) -> ProjectConfig:
    """从 YAML 文件加载配置。

    Args:
        path: 配置文件路径；为空时使用 config/options/default.yaml。

    Returns:
        校验后的项目配置。

    Raises:
        FileNotFoundError: 配置文件不存在。
        ValueError: YAML 不是映射结构。
    """
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.is_file():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")
    with config_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ValueError(f"配置文件顶层必须是映射: {config_path}")
    return ProjectConfig.model_validate(raw)
