# MarketWeave

面向资本市场行情数据的本地量化研究工程，把数据核验、衍生品分析、策略回测与报告生成串成一条可复现的流水线。当前以 ETF 期权为主，模块化架构支持扩展至其他标的与策略类型。

名字取 Market（市场）与 Weave（编织）——把分散的行情、合约、策略与结论织成一条完整链路。

**[在线报告 · GitHub Pages](https://zetaursae.github.io/MarketWeave/)** —— 无需 clone 或准备数据，直接查看最新回测结果。

## 目录结构

```text
MarketWeave/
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
├─ outputs/paper_ready/      # 导出素材：矢量图、统计 JSON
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

## 数据获取

原始数据来自 Tushare Pro 官方 REST API，不随仓库分发（体积与授权限制），但只需一个令牌即可从零重建全部数据，流程已脚本化：

```bash
export TUSHARE_TOKEN="你的令牌"          # 从 tushare.pro 注册获取
python scripts/fetch_all_etf_options.py --end 20261127
python scripts/audit_data.py --symbols 510300 510500 159915
```

`--end` 按需改为目标日期；标的清单在 `config/etf_universe.yaml`。增量补全、新增标的与重建流程见 `docs/data_maintenance.md`。令牌 `TUSHARE_TOKEN` 只从环境变量读取，不写入任何文件、提交信息或日志。

## 快速开始

只想看成果可直接访问 [在线报告](https://zetaursae.github.io/MarketWeave/)，无需 clone 或准备数据。

本地运行前需先完成上节的数据获取。就绪后：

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

**主方案选优方法**（2026-11-29 定稿，`scripts/select_primary.py`）：先用参数平原法过滤孤峰防过拟合——优先用调参局部 CV（`outputs/backtest/tuning_{symbol}.json`，真正衡量参数邻域稳定性），无调参证据时退回族内方案间 CV（代理指标）；再在最稳定族内按**绝对综合分**选主方案：

```
g(r) = max(0, 年化收益) / (max(0, 年化收益) + 0.05)
f(c) = 卡玛 / (卡玛 + 1)
score = √[ g(r) × f(c) ]                     几何平均
```

两个 Hill 函数把收益与卡玛映射到 [0,1]，**无归一化**——分数是绝对水平，可跨标的/跨时间比较。参考点：年化 5% 为合格线（得 0.5 分）、卡玛 1（收益覆盖最大回撤）得 0.5 分。**几何平均让短板自动获更高边际权重**：卡玛低时（如 0.14）卡玛的边际权重约为收益的 4 倍，自动偏向控风险；卡玛 >1 后收益变短板、权重反超——连续、无需分段。任一项为 0（负收益或负卡玛）总分 0。首页 KPI 也用同一公式选取最优标的。

### 工程能力

- **数据分析**：期权链构建、定价与 Greeks、隐含波动率曲面、统计检验；缺数据时指标留空，不用估计值填充。
- **策略回测**：卖沽三标的独立回测、参数平原复核与动态保证金档位；卖宽跨暂隐（口径待复核，脚本与数据保留，恢复见 `config/report_categories.yaml`）。引擎支持任意多腿组合。
- **报告生成**：配置驱动的导航与页面结构，新增策略大类只改配置、不改导航代码；所有页面数字从回测数据自动读取。结构与扩展流程见 `docs/report_structure.md`。
- **研究登记**：每条发现记录数据指纹、参数、假设与结果，登记入 `research/registry.csv`。

回测口径与已知边界见 `docs/engineering_notes.md`；具体结果与结论以 `outputs/backtest/report.html` 及各策略页为准，README 不复述数字。

### 在线报告

**https://zetaursae.github.io/MarketWeave/**

回测结果 JSON 入库（约 3.6 MB，含暂隐的卖宽跨数据），HTML 报告由 GitHub Actions 用这些 JSON 重新生成并发布到 Pages——不接触原始数据或 API token；卖宽跨页面暂不生成（口径待复核）。仓库根目录 `index.html` 跳转到报告首页；数据或代码更新后 push 即自动重建报告。`outputs/backtest/report.md` 为过期文本版，勿引用。

### 每日自动更新

另有一个独立于 Tushare 的定时任务：每交易日 UTC 18:18（周一至周五）从公开行情源抓取增量，累积到仓库 `data/github_feed/`，并测算首页的「当前开仓建议」（`outputs/backtest/advice.json`），随后自动重建 Pages。该数据源与本地 Tushare 数据隔离，无需本地推送，也不使用令牌。运行机制与字段口径见 `docs/public_data_update.md`。

## 可复现约定

- 原始 CSV 不入库；以 `metadata.json` 中的接口、日期范围与行数，配合 `scripts/fetch_all_etf_options.py` 重建（见 `docs/data_maintenance.md`）。
- 每条研究发现写入 `research/findings/`，并在 `research/registry.csv` 登记：数据 SHA256、截止日期、代码 commit、配置摘要、生成命令。
- 提交信息用 Conventional Commits 中文正文；main 稳定，功能开发走 feature 分支；令牌仅用于 git 认证，不出现在输出、日志或提交信息中。

## 许可证

MIT License，详见 `LICENSE`。原始数据不随仓库分发。
