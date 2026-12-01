# MarketWeave

面向 ETF 期权的量化研究工程：把数据核验、策略回测、参数平原检验与报告生成串成一条可复现的流水线。卖沽移仓策略覆盖五个标的，结论以可视化报告呈现。

**[在线报告 · GitHub Pages](https://zetaursae.github.io/MarketWeave/)** —— 无需 clone 或准备数据，直接查看最新回测结果。

## 快速开始

**看结论**：直接打开上面的在线报告，无需本地环境。

**本地跑**（需 Tushare 令牌）：

```bash
python -m venv .venv && source .venv/Scripts/activate   # Windows Git Bash
pip install -e ".[dev]"
export TUSHARE_TOKEN="你的令牌"
python scripts/options/fetch_all_etf_options.py --end 20261127
optionlab validate
optionlab chain --symbol 159915 --date 20260924
optionlab run --symbol 159915 --date 20260924
```

令牌只从环境变量读取，不写入任何文件、日志或提交信息。

## 核心口径

主方案按**绝对综合分** `g(r) × h(dd)` 选定，其中 `g(r) = 年化收益 / (年化收益 + 5%)`、`h(dd) = exp(−(|回撤|/0.55)^2.5)`。收益与回撤各进一次，任一项趋 0 总分趋 0。先经参数平原检验过滤孤峰，再在平原方案内按分数选主。报告中的"拟合分"即此分数。

## 文档地图

| 想了解什么 | 去哪 |
|---|---|
| 报告怎么生成、新增标的做回测的流程 | `docs/options/backtest_report.md` |
| 当前主方案、调参现状、DSR 与分段检验 | `docs/options/tuning_system.md` |
| 取数、增量补全、数据审计 | `docs/options/data_maintenance.md` |
| 公开源每日自动更新与建议链 | `docs/options/public_data_update.md` |
| 页面结构、怎么新增页面 | `docs/options/report_structure.md` |
| 模型假设、保证金公式、术语口径 | `docs/options/assumptions.md`、`glossary.md`、`data_dictionary.md` |
| 工程缺陷修复记录 | `docs/options/engineering_notes.md` |
| 原始文件字段说明 | `data/README.md` |
| 研究发现登记规范 | `research/README.md` |

## 约定

- 原始 CSV 不入库；公开源增量 `data/github_feed/` 入库；报告 HTML 由 Actions 从入库 JSON 重建。
- 每条研究发现写入 `research/findings/`，在 `research/registry.csv` 登记数据指纹与复现命令。
- 提交信息用 Conventional Commits 中文正文；main 稳定，功能开发走 feature 分支。

MIT License，详见 `LICENSE`。
