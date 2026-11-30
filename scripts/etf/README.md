# ETF 现货策略脚本

网格交易、趋势交易等 **ETF 现货** 回测脚本放这里，不涉及期权。

命名：`etf_<strategy>_*.py`，例如 `etf_grid_backtest.py`、`etf_trend_backtest.py`。

配置读取：
- `config/etf/universe.yaml` — ETF 现货标的清单（待策略方案确定后建）；
  与期权标的清单 `config/options/etf_universe.yaml` 各管各的，互不引用
- `scripts/shared/paths.py` 的 `ETF_OUT` — 输出目录常量

约定：
- 产物写 `outputs/etf/`，不碰 `outputs/backtest/`（期权窗口的）
- 只读 `data/{symbol}/etf_daily.csv`，不需要期权 derived 缓存
- 不修改 `data/` 原始行情（取数归期权窗口）
