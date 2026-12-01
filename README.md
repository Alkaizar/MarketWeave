# MarketWeave

面向资本市场行情数据的本地量化研究工程，把数据核验、衍生品分析、策略回测与报告生成串成一条可复现的流水线。当前以 ETF 期权为主，模块化架构支持扩展至其他标的与策略类型。

名字取 Market（市场）与 Weave（编织）——把分散的行情、合约、策略与结论织成一条完整链路。

**[在线报告 · GitHub Pages](https://zetaursae.github.io/MarketWeave/)** —— 无需 clone 或准备数据，直接查看最新回测结果。

## 目录结构

```text
MarketWeave/
├─ pyproject.toml            # 依赖、ruff、pytest 配置
├─ config/
│  ├─ options/               # 期权配置（标的清单、回测参数、策略注册表）
│  ├─ shared/                # 跨窗口配置（导航 report_categories.yaml、展示顺序 display_order.yaml）
│  └─ etf/                   # ETF 现货策略配置（预留）
├─ data/                     # 原始数据（{symbol}/ 不入库；github_feed/ 公开源数据入库）
├─ derived/                  # 期权预处理缓存 parquet（不入库）
├─ src/optionlab/
│  ├─ config.py              # 配置加载与校验
│  ├─ io/                    # CSV 读取、日期归一、缓存读写
│  ├─ schema/                # 字段定义与数据校验
│  ├─ analytics/             # 期权链、定价、IV、Greeks、曲面、统计
│  ├─ strategy/              # 组合构建与收益风险
│  ├─ backtest/              # 期权回测引擎与策略
│  ├─ pipeline.py            # load → validate → analyze → export
│  └─ cli.py                 # 命令行入口
├─ research/
│  ├─ registry.csv           # 研究发现索引
│  ├─ findings/              # 逐条发现记录
│  └─ experiments/           # 探索性研究记录
├─ outputs/
│  ├─ backtest/              # 期权回测 JSON 与报告 HTML
│  ├─ etf/                   # ETF 现货策略产物（预留）
│  └─ paper_ready/           # 导出素材：矢量图、统计 JSON
├─ notebooks/                # 探索性分析，稳定后迁入 src
├─ scripts/                  # 按窗口分层
│  ├─ options/               # 期权取数/调参/回测/扫描脚本
│  ├─ web/                   # 页面生成器
│  ├─ shared/                # 共享内核（标的清单、路径、导航样式）
│  └─ etf/                   # ETF 现货策略脚本（预留）
├─ tests/
│  ├─ options/               # 期权测试
│  ├─ etf/                   # ETF 现货测试（预留）
│  └─ shared/                # 共用测试
└─ docs/
   ├─ options/               # 期权方法、口径、工程笔记
   └─ etf_spot/              # ETF 现货策略文档（预留）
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
python scripts/options/fetch_all_etf_options.py --end 20261127
python scripts/options/audit_data.py --symbols 510050 510300 510500 159915 588000
```

`--end` 按需改为目标日期；标的清单在 `config/options/etf_universe.yaml`。增量补全、新增标的与重建流程见 `docs/options/data_maintenance.md`。令牌 `TUSHARE_TOKEN` 只从环境变量读取，不写入任何文件、提交信息或日志。

## 快速开始

只想看成果可直接访问 [在线报告](https://zetaursae.github.io/MarketWeave/)，无需 clone 或准备数据。

本地运行前需先完成上节的数据获取。就绪后：

```bash
optionlab validate                       # 校验 data/ 下原始数据的主键与覆盖
optionlab chain --symbol 159915 --date 20260924   # 构建某日期权链
optionlab run --symbol 159915 --date 20260924     # 跑通分析并导出产物
```

`run` 默认不计算 IV 与 Greeks：无风险利率与分红率在 `config/options/default.yaml` 中默认为空，缺数据时指标留空，不用估计值填充。若已取得可信的利率与分红数据，可通过配置或命令行显式提供。

## 数据口径

字段含义、日期格式差异（`etf_daily.csv` 用 `YYYY-MM-DD`，`option_daily.csv` 用 `YYYYMMDD`）、BOM 与合约乘数等见 `docs/options/data_dictionary.md` 与 `data/README.md`。完整性审计口径见 `data/data_audit.json`。

增量补全、新增标的与重建流程见 `docs/options/data_maintenance.md`；标的清单在 `config/options/etf_universe.yaml`，新增标的只需改配置、无需改脚本。

回测报告的方案注册、参数调参与生成流程见 `docs/options/backtest_report.md`；策略族与参数组集中在 `config/options/strategy_registry.yaml`。新增标的做卖沽回测前**必读**该文档的「新增标的 SOP」——函数化是标准化的必经之路，新标的直接走连续函数调参，不再设计离散档位。探索性研究资产在 `scripts/options/` 与 `research/experiments/`。

**主方案选优方法**（2026-11-30 定稿，`scripts/options/select_primary.py`）：先用平原检验过滤孤峰防过拟合——优先用函数邻域 CV（证据在 `outputs/backtest/function_tuning_{symbol}.json`），再按**绝对综合分**在函数方案内选主；离散档位方案已全面移除，函数化优先于样本内最高分。评分：

```
g(r)  = max(0, 年化收益) / (max(0, 年化收益) + 0.05)
h(dd) = exp(−(dd / 0.55)^2.5)              dd = |最大回撤|，Weibull 型
score = g(r) × h(dd)                       乘法，无根号
```

收益与回撤各进一次，消除旧公式 `√[g(r)×f(c)]`（`c=r/|dd|`）中"收益拿两票、回撤可以买"的耦合。参考点：年化 5% 得 0.5 分；0~10% 回撤几乎不扣分、40% 后加速重罚。**乘法让任一项趋 0 时总分趋 0**（两项都是必要条件），短板自动获高权重，无需人为定权重魔数。任一项为 0 总分 0。首页 KPI 也用同一公式选取最优标的。

### 工程能力

- **数据分析**：期权链构建、定价与 Greeks、隐含波动率曲面、统计检验；缺数据时指标留空，不用估计值填充。
- **策略回测**：卖沽五标的独立回测（510050/510300/510500/159915/588000）、连续函数拟合（8 函数族）与平原检验；卖宽跨暂隐（口径待复核，脚本与数据保留，恢复见 `config/shared/report_categories.yaml`）。引擎支持任意多腿组合。
- **报告生成**：配置驱动的导航与页面结构，新增策略大类只改配置、不改导航代码；所有页面数字从回测数据自动读取。当前卖沽族 8 页：总览 + 五标的详情 + 方法 + Alpha（受控对照实验，剔除标的 beta 后比较策略本身）。标的展示顺序由 `config/shared/display_order.yaml` 统一决定（波动率从低到高），一处改动全站生效。仓位图按连续函数真值采样绘制。结构与扩展流程见 `docs/options/report_structure.md`。
- **研究登记**：每条发现记录数据指纹、参数、假设与结果，登记入 `research/registry.csv`。

回测口径与已知边界见 `docs/options/engineering_notes.md`；具体结果与结论以 `outputs/backtest/report.html` 及各策略页为准，README 不复述数字。

### 在线报告

**https://zetaursae.github.io/MarketWeave/**

回测结果 JSON 入库（含暂隐的卖宽跨数据），HTML 报告由 GitHub Actions 用这些 JSON 重新生成并发布到 Pages——不接触原始数据或 API token；卖宽跨页面暂不生成（口径待复核）。仓库根目录 `index.html` 跳转到报告首页；数据或代码更新后 push 即自动重建报告。`outputs/backtest/report.md` 为过期文本版，勿引用。

### 每日自动更新

另有一个独立于 Tushare 的定时任务（`daily_update.yml`）：配置为每交易日 UTC 18:18（周一至周五）从公开行情源抓取增量，累积到仓库 `data/github_feed/`，并测算首页的「当前开仓建议」（`outputs/backtest/advice.json`），随后自动重建 Pages。该数据源与本地 Tushare 数据隔离，无需本地推送，也不使用令牌。

**调度状态（2026-12-01）**：workflow 已启用，手动触发与 schedule 自动触发均已验证成功——首次自动运行发生在 2026-12-01 08:33 UTC（晚于 cron 设定的 18:18 UTC，属 GitHub 调度延迟），12 个步骤全部 success。数据链完整：五标的（含 588000）都能抓取、入库并生成建议。若当日数据与仓库已有内容一致，提交步骤会走「建议无变化，跳过提交」分支，不产生新 commit——这是预期行为。运行机制与字段口径见 `docs/options/public_data_update.md`。

## 可复现约定

- 原始 CSV 不入库；以 `metadata.json` 中的接口、日期范围与行数，配合 `scripts/options/fetch_all_etf_options.py` 重建（见 `docs/options/data_maintenance.md`）。
- 每条研究发现写入 `research/findings/`，并在 `research/registry.csv` 登记：数据 SHA256、截止日期、代码 commit、配置摘要、生成命令。
- 提交信息用 Conventional Commits 中文正文；main 稳定，功能开发走 feature 分支；令牌仅用于 git 认证，不出现在输出、日志或提交信息中。

## 许可证

MIT License，详见 `LICENSE`。原始数据不随仓库分发。
