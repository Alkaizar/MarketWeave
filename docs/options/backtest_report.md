# 回测报告与方案管理

本文是**卖沽回测的权威流程文档**（怎么做）。创业板（159915）已按此流程完成，其他标的照此办理。
**调参现状**（当前主方案、已验证结论、讨论中的框架、检验覆盖范围与耗时）见 `docs/options/tuning_system.md`——调参前先读它了解现状，避免重复试错。通用方法论见 Skill `backtest-methodology`。
数据取数见 `docs/options/data_maintenance.md`，口径与命名见 `docs/options/assumptions.md`。
卖宽跨流程见本文后半部分（**暂隐，口径待复核，不生成页面**）；页面结构与扩展流程见 `docs/options/report_structure.md`。

## 卖沽架构

```
config/options/strategy_registry.yaml   ← 方案注册（symbols.标的.策略族/参数组 + 调参记录）
        ↓
scripts/options/build_report_data.py    ← 按注册表跑回测 + 跑实验，产出 JSON
        ↓
outputs/backtest/report_data.json  ← 统一 schema（meta + symbols + experiments）
        ↓
scripts/options/tune_function.py         ← 函数化调参（当前）：8 函数族 × 新评分 × 回撤缓冲带 × 平原检验
        ↓（写入 function_tuning_{symbol}.json，平原检验后决定是否换 primary）
scripts/options/optimize_bands.py        ← 历史：多轮坐标下降优化离散档位（避免网格边界假终点）
        ↓（写入 band_optimization.json，离散时期方法沿革）
scripts/options/scan_direction_controls.py ← 历史：方向性对照（pyramid/procycle/constant/u_shape）
        ↓（写入 direction_controls.json，供拟合页「拟合验证」节展示）
        ↓
scripts/web/generate_report.py      ← 渲染 4 页（总览 + 三标的详情）
        ↓
scripts/web/generate_shortput_scan.py ← 拟合页 report_fit.html（函数定义/选择/验证）
        ↓
outputs/backtest/report_shortput*.html + report_{symbol}.html
```

数据与展示分离：加参数组只改注册表，不改渲染代码；加标的在 `symbols` 下加一段配置。

## 卖宽跨架构

```
scripts/options/scan_strangle.py         ← 跨度×比例×价格调整四组正交扫描
scripts/options/scan_dynamic_ratio.py    ← 动态比例（低位多卖沽/高位收窄）验证
        ↓
outputs/backtest/{strangle_scan,dynamic_ratio}.json
        ↓
scripts/web/generate_strangle_report.py ← 渲染 5 页（总览/三标的/稳健性复核）
        ↓
outputs/backtest/report_strangle*.html
```

多腿引擎 `src/optionlab/backtest/multileg_engine.py` 负责选腿、保证金与现金流（其页面暂隐、口径待复核）。导航由 `config/shared/report_categories.yaml` 统一配置。

## 生成命令

```bash
# === 卖沽 ===
python scripts/options/build_report_data.py              # 三标的回测 + 实验（可 --symbols 指定单标的）
python scripts/web/generate_report.py                # 总览 + 三标的详情
python scripts/web/generate_shortput_scan.py         # 拟合页（函数定义/选择/验证）

# === 卖宽跨（暂隐：口径待复核，以下命令仅维护用，不生成页面） ===
python scripts/options/scan_strangle.py                  # 跨度×比例×价格调整四组扫描
python scripts/options/scan_dynamic_ratio.py             # 动态比例验证（须在 scan_strangle 之后）
python scripts/web/generate_strangle_report.py       # 总览 + 三标的详情 + 稳健性复核

# === 研究首页 ===
python scripts/web/generate_home.py                  # report.html（须在上述数据生成后运行）
```

脚本按依赖顺序执行。`build_report_data.py` 会多跑一遍实验（约 1–2 分钟）。生成后脚本抽取内联 JS 到 `_check_*.js`，`node --check` 校验后删除。

## 方案注册表

`config/options/strategy_registry.yaml` 是方案的唯一来源，顶层结构为 `symbols: {标的: {...}}` + 全局 `benchmarks`：

- **symbols.标的**：每套有独立的 `primary` / `report_variants` / `families`。**函数参数不可跨标的复用**——三标的各自选出不同函数与参数，绝对价格档位时代已结束（见「新增标的 SOP」）。
- **策略族 families**：一种策略逻辑，如动态保证金率、倒金字塔分档、固定比例。命名遵循期权卖方实务习惯，非监管标准术语（见 `docs/options/assumptions.md`）。
- **参数组 variants**：族内具体参数，带 `key` / `label` / `role` / `note` / `params`。
  - `role: primary` 主方案（全表唯一）
  - `role: peer` 跨策略族对照（族代表进主表）
  - `role: sensitivity` 同族参数对照（进参数矩阵或折叠区）
- **调参记录 note**：写清为什么试这组，历史参数组保留不删。
- **report_variants**：控制报告展示哪些组（当前 5 组），其余留在注册表供回溯。

### 新增参数组

在对应族下追加，然后重跑两条命令。`note` 必填。参数路径要带 `strategy.` 前缀：

```yaml
- key: dyn_pyramid_18_04
  label: 动态保证金率 18%→0%（衰减0.4）
  role: sensitivity
  note: 底档18%，验证比例敏感性
  params:
    strategy.dynamic_floor.enabled: true
    strategy.dynamic_floor.mode: band
    strategy.dynamic_floor.bands:
      - {upper: 1.0, ratio: 0.18}
      ...
```

### 新增策略族

加一个 `families` 项，填 `key`/`label`/`description`，其下挂参数组。要进主表就把代表组的 `role` 设为 `peer`。引擎需支持该策略的参数字段（见 `src/optionlab/backtest/config.py`）。

## 新增标的 SOP（重要）

**函数化是标准化的必经之路**：新标的直接走连续函数调参，不再设计离散档位。参数不可跨标的套用——三标的已各自选出不同函数（logistic/probit/gompertz），印证这一点。

按以下步骤做新标的：

1. **准备数据**：在 `config/options/etf_universe.yaml` 加标的，按 `docs/options/data_maintenance.md` 取数。确认 `data/<代码>/` 下有 `etf_daily.csv`、`option_daily.csv`、`option_contracts.csv`。
2. **算参考价**：按调参区间取 ETF 收盘价中位数（见 `ref_for()`）；注册表存 `formula_ref_source`——159915/510500 为 `median_full_sample`，510300 为 `median_tuning_window`（共同区间，ref=4.004）。
3. **函数化调参**：`python scripts/options/tune_function.py --symbols <代码>`——8 函数族 × 多起点坐标下降 × 新评分 `g(r)×h(dd)` × 回撤缓冲带 × 平原检验。产出 `function_tuning_<代码>.json`。
4. **不够用就探索**：若平原合格的函数太少（如 159915 最初仅 1 个），用 `scripts/options/explore_functions.py --symbol <代码>` 扩大 c/λ/x₀ 网格，找到新平原解后回填正式网格。
5. **选主**：`python scripts/options/select_primary.py` 核对选出的 primary；确认后加 `--apply`。函数优先于分数（规范化优先的既定决策）。
6. **写进注册表**：`python scripts/options/clean_registry.py --write` 把所有平原合格的函数生成为变体（primary + peer 对照），离散方案不再注册。
7. **出报告**：依次跑 `build_report_data.py` → `generate_report.py` / `generate_shortput_scan.py` / `generate_home.py`，核对详情页「函数对照」表。

历史档位草案（离散时期，已废弃，仅作方法论对照）：510300 价格带 3.19–5.09、510500 价格带 4.52–9.19，曾按 0.5 级差分 6–7 档。**新标的一律不再走这条路。**

## 报告结构（决策漏斗）

**页面组织**：3 个详情页（159915/510300/510500）+ 1 个封面式汇总页 `report.html`。

- **统一视觉**：各页（三个标的 / 多策略 / 总览）统一 Economist 数据新闻风格——暖米白纸面、衬线标题、砖红单色强调、hairline 细线、表格去竖线。涨红跌绿语义色保留。
- **首页**：`report.html` 是全站默认页，由 `scripts/web/generate_home.py` 生成，现为**卖沽专属总览**——三标的行情与决策指标（建议张数/权利金/保证金/仓位比例/拟合分）+ 最优拟合分与平均收益汇总，以及卖沽研究入口。卖宽跨暂隐（2026-11-29，口径待复核）：页面不生成、不入导航；脚本与数据 JSON 保留，恢复见 `config/shared/report_categories.yaml` 注释。横向研究页 `report_multileg.html` 亦暂停用，同口径处理。
- **多标的组合已删除**（2026-11-29）：共享资金池的保证金按开仓锁定、未模拟维持保证金活变化与追保强平，口径易错。两个组合引擎、构建脚本、组合页、组合数据、相关测试及 `short_put.py` 中的组合钩子（`CashPool`/`external_budget`）均已删除；只保留三标的独立回测。
- **下拉式导航**：导航由 `config/shared/report_categories.yaml` 配置驱动，**新增策略大类或页面只改配置、不改代码**。当前结构为「首页入口 + 卖沽一个大类（5 页：总览/三标的详情/拟合）」，自动生成 hover 下拉；PC 端 hover 展开，触屏点击展开。卖宽跨大类已注释暂隐（key 仍为 `strangle_*`，恢复时取消注释即可）。页面 key 全表唯一，order 控制大类排序。
- 报头为纯品牌展示（左品牌、右日期）；导航 sticky 贴顶。CSS 抽为共享常量 `NAV_CSS`（`scripts/web/generate_report.py`），四个生成脚本统一引用。扩展测试见 `tests/options/test_report_categories.py`（含"只改配置即新增多页大类并自动带下拉"的验证）。
- **总览页**：研究报头 + kicker + 大标题 + KPI + **核心发现（前置）** + 标的概览表（共用表头：排名/标的/主方案/拟合分/收益/回撤/详情，每标的一行）+ 稳健性矩阵 + 目录锚点。卖沽总览页 `report_shortput.html` 的四栏 KPI 展示同一整体最优方案（按 2026-11-30 定稿评分 `g(r)×h(dd)`，与 `select_primary.py` 同公式）的四项画像——标的/收益率/拟合分/最大回撤；不用平均值，不混搭不同标的的最优值。首页 `report.html` 的汇总区为最优拟合分/平均收益与标的-收益-拟合分表（非四栏 KPI）。
- **详情页**：研报正文结构（回测结论 / 风险收益 / 函数对照 / 权益曲线 / 策略规则 / 逐日明细 / 方法边界），交互控件沿用同一砖红强调色。
- **移动端适配**：PC 端布局完全不变；≤900px 标签条横向可滚动；≤640px 走精简版——详情页只保留回测结论、风险收益、权益曲线，隐藏函数对照/策略规则/方法边界/逐日明细；总览页隐藏稳健性矩阵宽表，保留核心发现/标的概览。核心数字与图表在手机端完整可读。

详情页章节按决策漏斗排列：

1. **回测结论 Backtest Conclusion** — h2 标题在框外，框内两层：① 整体思路（现金担保卖沽 + 滚动移仓赚时间价值）；② 主方案介绍（函数类型与机制 + 收益/回撤/卡玛数字）与买入持有对比；③ 净贷记与风险提示。配 4 个关键数字卡。机制描述按 `formula_type` 动态生成，不再假设"分档"。
2. **风险收益 Risk–Return** — 注册表全部函数方案（按拟合分降序）+ 2 个基准。回答"做哪种策略"
3. **函数对照 Function Comparison** — 表：方案 / 函数类型 / 公式 / 参数 / 角色。回答"用什么函数"
4. **权益曲线** — 主方案 + 全部函数对照 + 2 基准，peer 用轮转色区分
5. **策略规则**
6. **逐日移仓明细** — 默认折叠：主方案 / 全部函数对照 / ATM 基准
7. **方法边界**

两表分工：**风险收益放结果，函数对照放定义**，列完全不同，避免重复。

**主表筛选规则（2026-11-30 标准化，`generate_report.py`）**：注册表 `report_variants` 的**全部函数方案 + 2 个基准**，按 `fit.score` 降序（从 `function_tuning_{symbol}.json` 读取，经 `build_report_data.py` 写入变体）。**注册表是唯一真相源**——新增/删除方案只改注册表，三标的表自动一致；不再有隐式挑选（旧的 calmar/return/族代表逻辑是离散多族时代的产物，已废弃）。各标的函数数量由平原检验与回撤约束筛出，数量不同是数据的如实呈现，不做截断补齐。

卡玛比率 = 年化收益 ÷ |最大回撤|（简化口径，Rf=0），在 `metrics.py` 计算。不计算 Sharpe——虽已改为市值口径（见下），卖沽的权益波动仍以阶跃/事件驱动为主，日收益分布非正态，Sharpe 意义有限。

**权益曲线口径（2026-11-29 重大修正，仅卖沽）**：旧口径 `equity = 现金 + 冻结担保` 漏计卖方持仓的负债市值，曲线呈无回撤台阶，与逐日明细对不上。新口径：
```
持仓市值 = −结算价 × 合约乘数 × 张数        （卖方义务，记为负值）
净资产   = 本金 + 累计现金流 + 持仓市值
累计现金流 = 开仓日(权利金−开仓费) + 各移仓/平仓日(net_roll_cash_flow−双边手续费)
当期损益   = 开仓价 − 平仓价 − 该头寸开仓费 − 该头寸平仓费（不含开新仓费）
```
曲线用 `equity_mtm`（净资产），回撤/卡玛均从它计算——真实反映浮亏（159915 最大回撤由 −4.85% 修正为 −41.47%）。引擎 `equity_curve` 同时保留旧口径 `equity`（已实现）供核对；`report_data.json` 的 `equity.curves` 为唯一的市值口径曲线（历史上重复的 `values`/`market_values`/`realized_values` 字段已删），perf 与曲线同源。逐日明细表新增「累计现金流」列，满足 `本金 + 累计现金流 + 持仓市值 = 净资产` 的逐日对账；离场后隔日重新入场会补「重新开仓」行，保证开平仓链完整。宽跨/多腿引擎口径尚未复核，其页面暂隐。

## 探索性实验

新想法先用 `scripts/options/experiment_strategy.py` 的 monkey-patch 框架验证，**不改引擎、不进注册表**；超越基准再考虑固化。

`collect_experiments()` 输出标准化数据（label / param 简短标识 / group_detail 组级说明 / perf / trades），由 `build_report_data.py` 写进 JSON。报告折叠区以"实验·"行复用方案表头；表下文字用 group_detail 按组去重。当前 6 组实验（A 价格分位 3 组 + D 趋势过滤 3 组）均未超越基准；明细按钮取各组中最具代表性的价格分位 500 日与趋势过滤 MA20。回撤自适应实验因设计死锁已撤下（见实验记录）。

两个坑：
- patch `_floor_ratio` 时须同时 patch `open_position` 和 `roll_position` 注入日期，否则移仓日用旧日期算出的结果虚高。
- 实验逐笔记录全量落盘（6 组约 130KB），换标的后需重跑。

**引擎缺陷**：2026-11-28 修复 8 项（选约不过滤移仓日、担保 double-release、开仓成本未计入 pnl 等），诊断确认 8 个正式方案均只开仓 1 次，全部修复零影响，主方案 +22.49% 不变。清单与账户层指标口径见 `docs/options/engineering_notes.md`；回归测试在 `tests/options/test_state_consistency.py`。

实验记录与结论写进 `research/experiments/2026-11-28_filters.md`，新实验追加新文件。

## 新标的参数探索（2026-11-28）

**2026-11-29 口径修正后调参重做（仅 159915）**：权益曲线改市值口径后，回撤/卡玛全部重算，旧结论（卡玛 1.02）失效。用 `scan_local_perturbation.py --symbols 159915` 重扫 5×5 局部扰动，按平原法判定：

- **第一轮**：`scale=1.15, offset=0`——底档 20%→23%，综合分 0.330，加入 `dyn_pyramid_23_04`。
- **精细调参（加密扫描，历史工具 `tune_symbol.py`，2026-11-30 已删除）**：23% 基础上加密 scale/offset 网格，找到**底档 24%** 为最优稳定点——综合分 0.3377、年化 +6.12%、回撤 −42.87%、卡玛 0.1428，**收益与回撤同时改善**。位于 23.25~24% 连续高原顶点，邻域无崩点；当时加入 `dyn_pyramid_24_04` 并设为 primary（离散方案现已全部移除）。方法沿革保留，工具与产物 `tuning*.json` 已从仓库删除，git 历史可回溯。
- **排除的孤峰**：`scale=1.15, offset=0.05` 综合分最高（0.332）但邻域 CV 1.002——参数微调即崩（累计 −17%、卡玛负），典型过拟合，按平原法排除。
- **count_by_price 族**：中心点即最优（0.301），不改。
- **param_grid 未重跑**：其参数化方式与预设方案不同质，文档早已注明其结论无效，以 local_perturbation 为准。

510300/510500 不是简单平移 159915 档位——做了网格与局部扰动扫描（以下卡玛为旧口径，新口径数字见报告）：

- **510300**：底档比例×1.2 更优（+26.18%/卡玛 4.35，回撤几乎不变），曾加入 `dyn_300_boost`（离散时期，已删）
- **510500**：当时档位已是卡玛最优（×1.0 = 2.46），不改；但 count 族底档 50 张是灾难（−41.54% 回撤），扫描发现 **25 张卡玛 2.65、35 张收益 +40.71%**，曾加入 `count_500_25/35`（离散时期，已删）
- 结论：**参数组必须按标的独立探索**，平移档位只作起点；跨标的差异最大的参数组是固定比例（−23.09% ~ +50.02%）
- **主方案选取方法：平原检验 + 函数化优先 + 绝对综合分**（2026-11-30 定稿，`scripts/options/select_primary.py`，已全面同步）——分三步：
  1. **族内平原度**：族内若有函数方案，用 `function_tuning_{symbol}.json` 中该函数的**邻域 CV**（直接证据，只取平原检验通过的）；否则退回注册表方案间 CV 代理。CV 越小说明参数微调越稳，孤峰即便样本内亮眼也排除。
  2. **选最稳定族并函数优先**：取平原度 CV 最小的族；若族内已有函数方案，只在函数方案中按分数选——离散档位降为对照（现已全部删除）。
  3. **族内绝对综合分**（与 `scripts/options/tune_function.py` 的 `new_score()` 严格一致，有测试锁定）：
     ```
     收益分  g(r)  = max(0, r) / (max(0, r) + 0.05)      年化收益，5% 为合格线
     回撤分  h(dd) = exp(−(dd / 0.55)^2.5)                Weibull 型，dd = |最大回撤|
     score   = g(r) × h(dd)                              乘法，无根号
     ```
     **为何弃用卡玛**：旧公式 `√[g(r) × f(c)]` 中 `c = r/|dd|`，收益 r 在两项里各出现一次（收益拿两票、回撤一票），导致"回撤可以买"——实测 510500 logistic 回撤 −70.4%（离散的 1.8 倍）却拿 0.365 分 > 离散 0.288。新公式让 r 与 dd 各进一次，消除耦合。
     **为何用 Weibull**：用户要求"0~10% 回撤几乎不扣分、高回撤区加速重罚"。Weibull `exp(−(dd/0.55)^2.5)` 满足：0→10% 仅降 1.4%、10→70% 降 84%、40% 后加速。Hill 型 `0.40/(0.40+dd)` 是凸的（低区罚重高区罚轻），方向相反。
     **为何乘法不用加法**：乘法让任一项趋 0 时总分趋 0（两项都是必要条件），短板自动获高权重，无需人为定权重魔数；加法允许高收益补偿极低回撤分，与风险优先立场不符。
     **为何去根号**：√ 是单调变换，排序与边际权重比例完全不变，只压缩数值区间，无语义价值。
     两个函数都映射到 [0,1]，分数**绝对**、可跨标的/跨时间比较。任一项为 0 则总分 0。
- **为何弃用归一化和旧的收益门槛**：归一化是相对排名——样本全是烂方案时最优者仍得 1.0 分（虚假高分），且加入新标的后基准变了、老方案分数全变。旧「收益门槛 + 卡玛」以全组最高收益 × 70% 为门槛，基准来自已被排除的孤峰族，逻辑不自洽且常筛空触发 fallback。Hill 函数给出绝对分，参考点（5% 年化 / 回撤特征尺度 55%）有明确含义。
- **结果**（2026-11-30 函数化后，当前主方案）：159915 `gompertz_159915`（新分 0.361，年化 +5.42%/回撤 −36.72%）、510300 `logistic_510300`（新分 0.613，年化 +12.89%/回撤 −26.53%，2022-09 起共同区间重调参）、510500 `probit_510500`（0.426，+6.00%/−31.44%）。三标的均为**连续函数**（Gompertz/Logistic/Probit），自变量 x = 现价/参考价；159915/510500 参考价为全样本中位数，510300 为共同区间中位数（4.004），见各自 `formula_ref_source`。三个标的选出三种不同函数，印证参数不可跨标的套用。离散档位方案已全面删除，族内对照改为不同函数形态。证据见 `outputs/backtest/function_tuning_{symbol}.json`。
  - **510300 的取舍**：函数化初期新分 0.536 曾低于离散 `dyn_300_refined` 的 0.567（后者是孤峰）；用户决定"不保留离散、全部函数化以统一规范"。2026-11-30 按共同区间（2022-09 起）单独重调参后，logistic 达 **0.613**（CV=0.0167），已高于离散方案，取舍结论不变但不再降分。详见 `function_exploration_510300_20220919.json`。
  - **新旧分数不可比**：旧分（卡玛公式）与新分（g×h）公式不同，只用于各自同批方案排序，不能跨版本比较历史数字。
- **关于聚合方式与局限**：新公式只在**已过滤孤峰的族内**做双指标评分，不是跨策略族的通用综合评价；跨族比较由第一步平原度把关。参考值 5% 与回撤尺度 0.55 的来源：5% 年化为合格线（结合本策略年化分布 −6%~+8.5%，中位 4.93%）；0.55 让拐点落在 40-50% 区间，当前三标的主方案回撤约 26%-37% 正在惩罚加速区。已补做 DSR 校正（三标的不显著）与分段稳定性检验（两段均正），但严格 Walk-Forward 与 PBO 仍未做，详见下方「可信度评估」。
  - **代码状态（2026-11-30 全面同步）**：`scripts/options/select_primary.py` 已完全适配函数化——① `absolute_score()` 为 `g(r)×h(dd)`，与 `tune_function.py` 的 `new_score()` 严格一致（测试锁定）；② 族筛选若族内含 formula 方案，改用 `function_tuning_{symbol}.json` 中该函数族的邻域 CV（直接证据，只取平原通过的），不再用异质方案的集合 CV——修复了 510300 误选 `count_pyramid_50` 的问题（count 族方案间 CV=0.161 < dynamic_floor 族旧 CV=0.360）；③ 族内若已有 formula 方案则**优先从中选**，离散方案降为对照——这是"规范化优先于样本内最高分"的制度化（510300 早期离散 0.567 > logistic 0.536 仍选后者；共同区间重调参后 logistic 0.613 已反超）。试跑验证三标的选主结果与注册表完全一致（有测试锁定）。不再读旧的 `tuning_{symbol}.json`——其 prototype 多为已淘汰的旧方案（如 510300 的 `dyn_300_boost`），混入会误判。
- **可信度评估（2026-11-29 补做）**：
  - **试验台账**：`outputs/backtest/trial_ledger.json` 逐标的记录 N = 调参网格点 + 注册方案数（当前 159915=287、510300=1891、510500=1248），口径可审计。
  - **DSR 校正（2026-11-30 函数化口径）**：用 Bailey & López de Prado (2014) 方法，三标的当前主方案观测年化夏普 **0.336/0.627/0.373**，试验次数 N=**287/1891/1248**（函数化各族去重评估之和 + 注册方案数），噪声期望最大夏普 **2.88/3.43/3.32**（公式 5 精确分位数），**DSR 全部 ≈ 0（不显著）**；即使取最乐观 N=1 仍为 0——结论由夏普水平本身决定，非 N 口径所致。扣除多重检验偏差后，当前夏普不足以认定为真实优势。台账由 `scripts/options/update_trial_ledger.py` 重建。**算法修正**：早期 SR\* 用渐进展开近似，在 N=38~262 时高估 17~24%（系统性压低 DSR）；已改用 `scipy.stats.norm.ppf` 精确分位数，结论不变但算法正确，见 `tests/test_deflated_sharpe.py`。
  - **分段稳定性检验**：`scripts/options/walk_forward_check.py` 把样本按日期切前后两段用相同参数各跑一次。三标的两段均盈利（159915 +6.72%/+4.14%、510300 +2.25%/+13.07%、510500 +7.16%/+4.95%），510300 后段显著高于前段（前段回撤 −57.98%）；全样本深回撤主要来自前段下跌市。510300 因按共同区间（2022-09 起）调参，切分点为 2024-10-28，与另两标的对齐。**但参数由全样本调出，后段非真正样本外**，此检验只能发现单段失效。
  - **仍缺**：严格 Walk-Forward（训练段选参、测试段只看一次）与 PBO 尚未做。平原法与上述检验降低但未消除选择偏差。报告里的机制描述按 `formula_type` 动态生成（如"以 Logistic 函数按标的价格连续设定担保比例"），不硬编码旧的"分档保证金率"。

**函数化调参（2026-11-30，`scripts/options/tune_function.py`，当前主方案来源）**：三标的全部从离散档位改为连续函数，用定稿目标函数 `score = g(r) × h(dd)` 与回撤缓冲带（中心点与邻域最差点都须 ≥ −50%），多起点坐标下降 + 邻域平原检验（CV<0.15 且最差邻居 ≥ 最优×75%）。

| 标的 | 函数 | 参数 | 新分 | 年化 | 回撤 | CV | 平原 |
|---|---|---|---|---|---|---|---|
| 510300 | logistic | c=0.5, λ=1.6, x₀=0.95 | 0.613 | +12.89% | −26.53% | 0.017 | ✓ |
| 510500 | probit | c=0.3, λ=5.0, x₀=0.85 | 0.426 | +6.00% | −31.44% | 0.067 | ✓ |
| 159915 | gompertz | c=0.55, b=2.25, λ=3.0, x₀=1.0 | 0.361 | +5.42% | −36.72% | 0.101 | ✓ |

参考价：159915/510500 为全样本中位数（`median_full_sample`）；510300 为共同区间中位数 4.004（`median_tuning_window`）。510500 的 probit 比离散方案高 0.056 分、回撤改善 8pp；159915 的 gompertz 高 0.039 分、回撤改善 6pp；510300 的 logistic 重调参后达 0.613，已高于离散方案（规范化优先，见上文）。证据见 `outputs/backtest/function_tuning_{symbol}.json`。

过程中修复的脚本 bug：坐标下降内层循环变量 `pf` 泄漏，导致 best 的分数与绩效错配（曾出现"负收益拿 0.36 分"的假象）；修复后分数与绩效重算完全一致，三标的均已核对。

**以下为历史实验（离散档位时期，2026-11-30 函数化之前）**，保留作方法沿革与对照：

**全域档位优化（2026-11-30，`scripts/options/optimize_bands.py`）**：原整数扫描的网格中心设在旧方案附近，漏掉网格外的最优点——510300 档3 真最优 24% 不在旧网格 [26,27,28] 内。用**多轮坐标下降**重扫：每轮逐档在 1~60% 全域扫描（价高仓低约束），迭代至收敛。结果：510300 [36,36,27,15,9]→**[36,36,24,15,9]**，分 0.4174→0.4251、回撤 −28.53%→−26.22%、卡玛 0.353→0.375，邻域 CV=0.032 为平原，当时设为新 primary（`dyn_300_refined`）——该方案现已被函数化方案取代并从注册表删除（仅 git 历史可回溯）。510500 虽扫出 [50,46,25,8] 分 0.3789，但邻域 CV=0.205、档3+2 暴跌至 0.106——**孤峰，按平原法淘汰，维持原方案**。159915 为小数档位，本脚本整数化后起点失真，结果不采纳。证据见 `outputs/backtest/band_optimization.json`。

**方向性对照（2026-11-30，`scripts/options/scan_direction_controls.py`）**：现有三族都隐含「价高仓低」这一先验——在该先验划定的空间里选最优，无法证明先验本身成立。实验保持各标的**主方案的价格分档边界**，只改变仓位比例随价格的方向：`pyramid`（价高仓低，基准）/ `procycle`（价高仓高）/ `constant`（全价位同一比例）/ `u_shape`（两端高中间低）。同一数据、同一预处理、同一目标函数（当时的绝对综合分几何平均，2026-11-29 口径）。证据见 `outputs/backtest/direction_controls.json`，拟合页「方向性对照」节展示。该实验验证的是"价高仓低"方向本身，结论对后续函数化方案仍成立；其分数数值为历史口径，不可与当前拟合分比较。

结果：三标的均为 `pyramid` 胜出——510300 综合分 0.425（全域优化后）vs 次优 u_shape 0.319；510500 0.288 vs constant 0.250；159915 0.262，而反向/常数/U 型综合分均为 0（年化收益为负）。**结论：「价高仓低」在本样本中由数据支持，而非仅是不经检验的先验**。这不改变主方案选择，但补上了原先缺失的反向对照。

**充分调参复核（2026-11-29，`scripts/options/scan_local_perturbation.py`）**：上述族内 CV 基于 2–5 个稀疏预设点，存在采样密度不对等问题。用局部扰动网格复核——以预设方案为原型、保持档位形态，只扰动底档缩放（0.7~1.3）与相邻比值偏移（±0.1），每族 25 点，中心点精确复现预设方案（差为 0）：

| 标的 | 族（原型） | 中心卡玛 | 邻域稳健 | 平原宽 | 判定 |
|---|---|---:|---:|---:|---|
| 159915 | dynamic (dyn_20_04) | 1.023 | 0.75 | 16% | 平原 |
| 159915 | count (pyramid_50) | 0.997 | 0.59 | 24% | 平原 |
| 510300 | dynamic (dyn_300_boost) | 4.354 | 0.85 | 28% | 平原 |
| 510300 | count (pyramid_50) | 3.507 | 0.86 | 24% | 平原 |
| 510500 | dynamic (dyn_20_04) | 2.460 | 0.86 | 32% | 平原 |
| 510500 | count (pyramid_50) | 0.013 | 0.32 | 12% | 孤峰 |
| 510500 | count (count_500_25) | 2.649 | 0.73 | 12% | 平原 |

**结论修正**：充分调参后，原先被稀疏点 CV 判为"孤峰"的 159915/510300 count 族实为平原；510500 count 族的"孤峰"是原型选错（`count_pyramid_50` 本身差），换 `count_500_25` 后亦为平原。**唯一真实孤峰是 `count_pyramid_50`，不应据此否定整个 count 族**。六个原型中五个为平原——但主方案选择仍按族参数带 CV（`select_primary.py`）判定：`dynamic_floor` 族的 CV 显著低于 `count_by_price` 族（0.014~0.177 vs 0.26~1.68），三标的均保留 dynamic_floor 族，再按族内绝对综合分（Hill 函数，无归一化）选出主方案。此为 2026-11-29 离散档位时期的结论（选主口径已在 2026-11-30 全面改为函数邻域 CV + 函数化优先，见「选主方法」节）；此后 510300 经全域档位优化换为 `dyn_300_refined`，三标的又于 2026-11-30 全部函数化。当前主方案以注册表 `primary` 字段为准。

数据：`outputs/backtest/local_perturbation.json`。教训已写入 Skill `backtest-methodology/references/pitfalls.md` 坑 1/2。

探索脚本为临时性质，跑完即删；结论与数字固化在注册表 variant 的 `note` 与汇总页「关键发现」中。

## 多策略回测（卖沽之外）

按卖沽的同一逻辑（机械滚动、每月移仓、多参数组、三标的、共同区间）回测主流期权策略，检验"卖沽是不是最优"。

- **实现**：`src/optionlab/backtest/multileg_engine.py` 通用多腿框架（腿 = call_put × moneyness × direction × weight）；配置 `config/options/multileg_registry.yaml`；批量脚本 `scripts/options/build_multileg_data.py`；报告 `scripts/web/generate_multileg_report.py`（**暂时停用**，数据待复核）
- **策略族**：备兑看涨、卖出宽跨式、铁鹰、牛市看跌价差、熊市看涨价差、买入跨式（对照组）。每族 3 组参数，三标的各跑一遍
- **口径**：空腿按上交所官方公式冻结担保（`docs/options/assumptions.md`）；纯多腿（买入跨式）按权利金支出定张数；逐笔 pnl 之和 = 权益变动（已验证）；现货底仓按空 Call 张数 1:1 配置
- **权益口径（2026-11-29 修正）**：`权益 = cash + 空腿担保 + 现货市值 + 多腿市值 − 空腿市值`。空腿按当前结算价可买回，必须从权益扣除——否则开仓当日收到的权利金会让权益凭空增加（曾出现首日权益 109.6 万的虚高）。修正后所有空腿策略首日权益回到 100 万 ± 手续费。
- **保证金公式（2026-11-29 核对官方）**：认购 `[前结算价 + Max(12%×标的前收 − 认购虚值, 7%×标的前收)] × 合约单位`，**无 Min(K) 上限**；认沽 `Min[前结算价 + Max(12%×标的前收 − 认沽虚值, 7%×K), K] × 合约单位`，**有 Min(K) 上限**。早期版本给认购多加了 Min(K)，已按上交所《股票期权试点风险控制管理办法》第十五条修正。
- **腿权重计入担保（2026-11-29 修正）**：担保预算按 `coll × weight` 计算，避免 P:C=3:1 变成 3 倍杠杆的虚假收益。修正前"收益 157%→469%"是 bug，修正后静态比例收益仅 157%→182%。
- **来源分级**：方法论来自富途期权组合简介、瑞达期货《期权市场策略回顾与效果评估》（一手）；雪球实测帖仅作方法启示（非一手），结论以本回测数据为准

## 卖宽跨策略族页面

卖宽跨与卖沽采用相同的页面体系，由 `scripts/web/generate_strangle_report.py` 生成：

- `report_strangle.html` —— 策略总览：三标的绩效对比（静态最优 vs 动态比例最优）+ 入口
- `report_strangle_{symbol}.html` —— 三标的详情页：绩效卡、参数对照表、ECharts 权益曲线、逐笔移仓明细（最近 40 笔）
- `report_strangle_scan.html` —— 稳健性复核：跨度 × 比例 × 按价格动态调整的四组正交扫描（额外的分析页，不对应卖沽结构）

5 页与卖沽结构一一对应（总览/510300/510500/159915/稳健性复核）。数据来自 `multileg_data.json`、`dynamic_ratio.json`。日期序列从 `report_data.json` 截取 2022-09-19 之后的共同区间（1015 个交易日）。

## 卖宽跨稳健性复核

对卖出宽跨式做四组正交参数扫描（`scripts/options/scan_strangle.py` → `outputs/backtest/report_strangle.html`）：

- **档位参数化**：用虚值百分比 `OTMPCT:X` 表达跨度，跨标的可比；支持 `OTM1~OTM4` 档位序号、浮点腿权重（P:C 比例）、按标的价格动态调整 C 腿档位（`price_adjust=(阈值, 高价位档位)`）
- **四组扫描**：A 卖购跨度（3/5/8/12%）→ B 卖沽跨度 → C P:C 张数比（1:2~3:1）→ D 按价格动态调整（wide/tight）
- **关键发现**：
  - 510300 最优 +164.6%/卡玛1.33（P=OTMPCT:3, C=OTMPCT:8, 1:1, tight 调整）；510500 最优 +93.7%/0.39（P=OTM1, C=OTMPCT:5, 1.5:1, tight）
  - 159915 全组卡玛 ≤ 0.07——创业板波动大，双卖不适用
  - **加卖沽张数是杠杆不是改进**：510300 从 1:1 到 3:1，收益 157%→469% 但卡玛 1.16→0.84
  - "高价时卖更实的购"（tight）在两个标的都提升卡玛，是稳健改进；"卖更虚"（wide）反而降

## 口径

- 保证金：上交所 ETF 期权公式 + 券商上浮 20%（见 `docs/options/assumptions.md`）
- 权益曲线与买入持有均从期权首个交易日起算
- 成交价用结算价代理；滑点 0；成本 ¥2/张/边
- 净贷记是滚仓当日现金流，不是利润
