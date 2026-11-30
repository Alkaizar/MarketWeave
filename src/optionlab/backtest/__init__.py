"""回测引擎与策略模块。

术语规范见 docs/options/glossary.md。核心概念：

- ATM / OTM / ITM：平值 / 虚值 / 实值
- Premium：权利金
- Roll Out：向后展期
- Net Credit Roll：净贷记滚仓
"""

from .config import BacktestConfig, load_backtest_config
from .contracts import Contract, is_standard, select_atm, select_roll
from .engine import prepare_data, run_backtest
from .metrics import Performance

__all__ = [
    "BacktestConfig",
    "Contract",
    "Performance",
    "is_standard",
    "load_backtest_config",
    "prepare_data",
    "run_backtest",
    "select_atm",
    "select_roll",
]
