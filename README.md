# MarketWeave

面向 ETF 期权的量化研究工程：以可复现的流水线完成数据核验、策略回测与报告生成，当前聚焦五个 ETF 标的的卖沽移仓策略。

**[在线报告 · GitHub Pages](https://alkaizar.github.io/MarketWeave/)** —— 无需 clone 或准备数据，直接查看最新回测结果。

报告由 GitHub Actions 每日自动更新：`Daily Portfolio Advice` 定时任务按 UTC 18:18（北京时间次日 02:18）**每天**抓取公开行情、合并增量并重新测算建议，随后触发 Pages 重建发布。周末接口返回最后交易日快照，数据合并与建议时间戳均幂等，不产生空提交。

## 报告内容概览

报告体系由五类页面构成：

- **首页 · 开仓测算**：以最新公开行情为输入，按各标的回测定稿方案给出建议张数、当前仓位比例与 ATM 合约，附仓位函数曲线。行情基准日随每日自动更新推进。
- **多标的回测总览**：核心发现、五标的绩效对比、函数横向矩阵——结论前置，证据在后。
- **标的详情（五页）**：每个标的的回测结论、风险收益画像、仓位函数、权益曲线、策略规则与逐日明细，并标明方法边界。
- **方法页**：仓位函数的定义与调参方法、各标的当前方案，以及参数平原、多重检验校正（DSR）、方向对照等稳健性证据。
- **Alpha 页**：受控对照实验——把四标的放到同一起跑线（价格首尾差 ≤±2% 的区间）重新调参，剔除标的净涨跌后比较策略本身的表现。

所有页面数字从回测数据自动生成，导航与标的顺序由配置统一驱动。

## 核心口径

主方案按**综合评分** `g(r) × h(dd)` 选定，其中 `g(r) = 年化收益 / (年化收益 + 5%)`、`h(dd) = exp(−(|回撤|/0.55)^2.5)`。收益与回撤各进一次，任一项趋 0 总分趋 0。先经参数平原检验过滤孤峰，再在平原方案内按分数选主。报告中标示的"综合评分"即此分数。

## 运行环境

Python 3.15 + uv。装依赖 `uv sync --locked --all-extras --dev`，跑脚本一律 `uv run python scripts/...`（或 `uv run pytest` / `uv run ruff`）。
版本与依赖由 `pyproject.toml`（`requires-python >=3.15`）和 `uv.lock` 锁定，本地与 CI 一致。若未安装 uv，按[官方安装方式](https://docs.astral.sh/uv/getting-started/installation/)装好即可，项目不依赖全局 Python 环境。

## 文档地图

| 主题 | 文档 |
|---|---|
| 报告怎么生成、新增标的做回测的流程 | `docs/options/backtest_report.md` |
| 当前主方案、调参现状、DSR 与分段检验 | `docs/options/tuning_system.md` |
| 本地环境、取数、增量补全、数据审计 | `docs/options/data_maintenance.md` |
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
