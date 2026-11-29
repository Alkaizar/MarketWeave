# ETF 期权分析工程

面向 ETF 期权历史行情的本地分析工程，覆盖数据核验、期权链构建、隐含波动率与 Greeks 计算、策略收益分析，以及面向论文的研究登记与图表素材导出。

原始数据来自 Tushare Pro 官方 REST API，令牌 `TUSHARE_TOKEN` 只从环境变量读取，不写入任何文件、提交信息或日志。

## 目录结构

```text
Option/
├─ pyproject.toml            # 依赖、ruff、pytest 配置
├─ config/default.yaml       # 标的、分析参数、路径配置
├─ data/                     # 原始数据（不入库，README 与审计摘要入库）
├─ derived/                  # 清洗缓存 parquet（不入库）
├─ src/optionlab/
│  ├─ config.py              # 配置加载与校验
│  ├─ io/                    # CSV 读取、日期归一、缓存读写
│  ├─ schema/                # 字段定义与数据校验
│  ├─ analytics/             # 期权链、定价、IV、Greeks、曲面、统计
│  ├─ strategy/              # 组合构建与收益风险
│  ├─ pipeline.py            # load → validate → analyze → export
│  └─ cli.py                 # 命令行入口
├─ research/
│  ├─ registry.csv           # 研究发现索引
│  └─ findings/              # 逐条发现记录（假设、数据指纹、参数、结果）
├─ outputs/paper_ready/      # 论文素材：矢量图、LaTeX 表、统计 JSON
├─ notebooks/                # 探索性分析，稳定后迁入 src
├─ scripts/                  # fetch_data.py、audit_data.py
├─ tests/                    # 单测，使用合成数据，不依赖原始 CSV
└─ docs/                     # 数据字典、模型假设、账户口径与工程缺陷记录
```

## 环境

Python 3.11+。在项目根目录执行：

```bash
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash
pip install -e ".[dev]"
```

## 快速开始

```bash
optionlab validate                       # 校验 data/ 下原始数据的主键与覆盖
optionlab chain --symbol 159915 --date 20260924   # 构建某日期权链
optionlab run --symbol 159915 --date 20260924     # 跑通分析并导出产物
```

`run` 默认不计算 IV 与 Greeks：无风险利率与分红率在 `config/default.yaml` 中默认为空，缺数据时指标留空，不用估计值填充。若已取得可信的利率与分红数据，可通过配置或命令行显式提供。

## 数据口径

字段含义、日期格式差异（`etf_daily.csv` 用 `YYYY-MM-DD`，`option_daily.csv` 用 `YYYYMMDD`）、BOM 与合约乘数等见 `docs/data_dictionary.md` 与 `data/README.md`。完整性审计口径见 `data/data_audit.json`。

增量补全、新增标的与重建流程见 `docs/data_maintenance.md`；标的清单在 `config/etf_universe.yaml`，新增标的只需改配置、无需改脚本。

回测报告的方案注册、参数调参与生成流程见 `docs/backtest_report.md`；策略族与参数组集中在 `config/strategy_registry.yaml`，调参只改配置。新增标的做卖沽回测前**必读**该文档的「新增标的 SOP」——绝对价格档位不可跨标的直接套用。探索性实验走 `scripts/experiments/strategy_experiments.py`，记录见 `research/experiments/`。

### 当前状态速查（2022-09~2026-11）

- **主方案三标的**（参数平原法选取，见 `scripts/select_primary.py`）：159915 动态20%→0% +22.49%/−4.85%/卡玛 1.02；510300 动态24%→0% +26.18%/−0.78%/4.35；510500 动态20%→0% +31.35%/−2.73%/2.46。三标的均为正收益、低回撤，稳健性验证通过。选参先排除参数孤峰、再在稳定族内两阶段筛选，避免单一样本内过拟合。
- **组合**（共享资金池、共同区间、总担保≤80% 且单标的≤30%）：+20.94%/−9.03%/卡玛 0.51。标的数不硬编码，注册表加标的即自动纳入。
- **探索性实验**：6 组（价格分位 3 + 趋势过滤 3）均未超越基准；回撤自适应因设计死锁已撤下。
- **卖宽跨**（参数扫描 + 动态比例）：三标的静态双卖在 510300/510500 有正卡玛；动态比例（低位多卖沽、高位收窄）在三标的均优于静态 1:1，反向方案最差。共享池组合 +157.10%/−35.48%/卡玛 0.71。
- **回测边界**：权益 = cash + 担保 + 多腿市值 − 空腿市值；空腿按结算价计为可买回义务。成交价用结算价代理、滑点 0，未模拟维持保证金动态变化。详见 `docs/engineering_notes.md`。
- **多策略横向回测（暂时停用）**：早期口径的六策略对照数据待复核，页面不再生成；脚本 `scripts/generate_multileg_report.py` 与数据保留，复核后再恢复。
- **主交付**：`outputs/backtest/report.html`（研究首页，导航分策略大类）；卖沽、卖宽跨各 6 页（总览/组合/三标的/专项扫描），结构与生成流程见 `docs/report_structure.md`。`report.md` 为过期文本版，勿引用。

## 可复现约定

- 原始 CSV 不入库；以 `metadata.json` 中的接口、日期范围与行数，配合 `scripts/fetch_all_etf_options.py` 重建（见 `docs/data_maintenance.md`）。
- 每条研究发现写入 `research/findings/`，并在 `research/registry.csv` 登记：数据 SHA256、截止日期、代码 commit、配置摘要、生成命令。
- 论文素材统一导出到 `outputs/paper_ready/`，图像为 PDF/SVG 矢量格式，表格为 LaTeX。
- 提交信息用 Conventional Commits 中文正文；main 稳定，功能开发走 feature 分支；令牌仅用于 git 认证，不出现在输出、日志或提交信息中。

## 许可证

`LICENSE` 目前为 MIT 草案，公开仓库前请确认是否改为 Apache-2.0。原始数据不随仓库分发。
