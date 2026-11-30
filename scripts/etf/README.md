# ETF 现货策略脚本

网格交易、趋势交易等 **ETF 现货** 回测脚本放这里，不涉及期权。

命名：`etf_<strategy>_*.py`，例如 `etf_grid_backtest.py`、`etf_trend_backtest.py`。

共用内核从 `scripts/shared/` 读：
- `universe.py` — 标的清单。ETF 现货标的需在 `config/options/etf_universe.yaml`
  中给条目加 `strategy: spot`（或 `both`），然后用 `symbols("spot")` 取；
  当前 9 个标的均为默认 options，新增现货标的后再调该接口
- `paths.py` — 输出目录 `ETF_OUT`

约定：
- 产物写 `outputs/etf/`，不碰 `outputs/backtest/`（期权窗口的）
- 只读 `data/{symbol}/etf_daily.csv`，不需要期权 derived 缓存
- 不修改 `data/` 原始行情（取数归期权窗口）
