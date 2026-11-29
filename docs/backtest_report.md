# 回测报告与方案管理

本文是**卖沽回测的权威流程文档**。创业板（159915）已按此流程完成，其他标的照此办理。
数据取数见 `docs/data_maintenance.md`，口径与命名见 `docs/assumptions.md`。
卖宽跨流程见本文后半部分；两类策略统一的页面结构与扩展流程见 `docs/report_structure.md`。

## 卖沽架构

```
config/strategy_registry.yaml   ← 方案注册（symbols.标的.策略族/参数组 + 调参记录）
        ↓
scripts/build_report_data.py    ← 按注册表跑回测 + 跑实验，产出 JSON
        ↓
scripts/build_portfolio_data.py ← 组合引擎：N标的共享资金池 + 双重保证金约束
        ↓
outputs/backtest/report_data.json  ← 统一 schema（meta + symbols + experiments + portfolio）
        ↓
scripts/generate_report.py      ← 渲染 6 页（总览/组合/三标的/专项扫描）
        ↓
scripts/generate_shortput_scan.py ← 参数平原专项扫描页
        ↓
outputs/backtest/report_shortput*.html + report_{symbol}.html
```

数据与展示分离：加参数组只改注册表，不改渲染代码；加标的在 `symbols` 下加一段配置。

## 卖宽跨架构

```
scripts/scan_strangle.py         ← 跨度×比例×价格调整四组正交扫描
scripts/scan_dynamic_ratio.py    ← 动态比例（低位多卖沽/高位收窄）验证
scripts/build_strangle_portfolio.py ← 多腿共享池组合回测
        ↓
outputs/backtest/{strangle_scan,dynamic_ratio,strangle_portfolio}.json
        ↓
scripts/generate_strangle_report.py ← 渲染 6 页（总览/组合/三标的/专项扫描）
        ↓
outputs/backtest/report_strangle*.html
```

多腿引擎 `src/optionlab/backtest/multileg_engine.py` 负责选腿、保证金与现金流；组合版 `multileg_portfolio_engine.py` 在其上实现共享池与双重约束。两类策略共用 `config/report_categories.yaml` 的导航配置。

## 生成命令

```bash
# === 卖沽 ===
python scripts/build_report_data.py              # 三标的回测 + 实验（可 --symbols 指定单标的）
python scripts/build_portfolio_data.py           # 组合数据（须在 build_report_data 之后）
python scripts/generate_report.py                # 总览 + 组合 + 三标的详情
python scripts/generate_shortput_scan.py         # 专项扫描（参数平原复核）

# === 卖宽跨 ===
python scripts/scan_strangle.py                  # 跨度×比例×价格调整四组扫描
python scripts/scan_dynamic_ratio.py             # 动态比例验证（须在 scan_strangle 之后）
python scripts/build_strangle_portfolio.py       # 共享池组合回测
python scripts/generate_strangle_report.py       # 总览 + 组合 + 三标的详情 + 专项扫描

# === 研究首页 ===
python scripts/generate_home.py                  # report.html（须在上述数据生成后运行）
```

脚本按依赖顺序执行。`build_report_data.py` 会多跑一遍实验（约 1–2 分钟）。生成后脚本抽取内联 JS 到 `_check_*.js`，`node --check` 校验后删除。

## 方案注册表

`config/strategy_registry.yaml` 是方案的唯一来源，顶层结构为 `symbols: {标的: {...}}` + 全局 `benchmarks`：

- **symbols.标的**：每套有独立的 `primary` / `report_variants` / `families`。**绝对价格档位不可跨标的复用**——159915 的 `<1.0/1.5/.../4.0` 直接套到 510300 会一手不开。
- **策略族 families**：一种策略逻辑，如动态保证金率、倒金字塔分档、固定比例。命名遵循期权卖方实务习惯，非监管标准术语（见 `docs/assumptions.md`）。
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

**绝对价格档位不可跨标的直接套用**。这是最容易踩的坑：159915 的档位是 `<1.0/1.5/2.0/2.5/3.0/3.5/4.0`，而 510300 价格带 3.19–5.09、510500 价格带 4.52–9.19（中位分别 4.00 / 6.07）。直接复用会让新标的几乎永远落在"≥4.0 归零"档，一手不开。

按以下步骤做新标的：

1. **准备数据**：在 `config/etf_universe.yaml` 加标的，按 `docs/data_maintenance.md` 取数。确认 `data/<代码>/` 下有 `etf_daily.csv`、`option_daily.csv`、`option_contracts.csv`。
2. **查价格带**：统计期权上市以来的收盘价 min/max/中位，以及合约表里的行权价间隔。档位必须落在实际价格带内。
3. **设计整数档位**（用户偏好 0.5 级差，如 3.0/3.5/4.0）：按价格带分 6–7 档，比例序列沿用 20/16/8/3/1/0 或 20/10/5/2/0，**只调边界不调比例含义**。低价区要覆盖样本最低价附近，否则该档不触发。
4. **写进注册表**：新增一套 families/variants，或给现有族加新标的的参数组（用 key 区分，如 `dyn_510300_30`）。`symbol` 字段或 `--symbols` 指向新标的。
5. **跑基准 + 实验**：`build_report_data.py --symbols <代码>`，检查主方案收益/回撤是否异常（收益全负或零笔数说明档位设错）。
6. **出报告**：`generate_report.py --symbols <代码>`，核对回测结论数字、主表 5 行、参数矩阵区间列是否匹配新档位。
7. **实验复用**：`scripts/experiments/strategy_experiments.py` 的 A/D 实验默认读 159915。给 `load_etf(symbol)` 传新标的即可复用；`collect_experiments()` 里若写死标的需改。

已探明但**暂未实施**的档位草案（供下次直接用）：

| 标的 | 价格带 | 建议档位边界 | 保证金率 |
|---|---|---|---|
| 510300 | 3.19–5.09 | <3.0 / 3.0–3.5 / 3.5–4.0 / 4.0–4.5 / 4.5–5.0 / ≥5.0 | 20/16/8/3/1/0 % |
| 510500 | 4.52–9.19 | <5.0 / 5.0–6.0 / 6.0–7.0 / 7.0–8.0 / ≥8.0 | 20/16/8/3/0 % |

510500 第一档设 <5.0（而非 <4.5），因为样本最低 4.52，<4.5 几乎不触发。

## 报告结构（决策漏斗）

**页面组织**：4 个详情页（159915/510300/510500/组合）+ 1 个封面式汇总页 `report.html`。

- **统一视觉**：六页（三个标的 / 组合 / 多策略 / 总览）统一 Economist 数据新闻风格——暖米白纸面、衬线标题、砖红单色强调、hairline 细线、表格去竖线。涨红跌绿语义色保留。
- **跨策略总览页**：`report.html` 是全站默认页，由 `scripts/generate_home.py` 生成，展示两类策略——卖沽（三标的+组合）与卖宽跨（动态比例最优），各含核心指标与入口。横向研究页 `report_multileg.html` **暂时停用**——早期简单回测口径可能有问题，数据待复核；脚本与数据保留，复核后再恢复。
- **下拉式导航**：导航由 `config/report_categories.yaml` 配置驱动，**新增策略大类或页面只改配置、不改代码**。结构为「首页入口 + 两个策略大类」：卖沽、卖宽跨各 6 页（总览 / 组合 / 三标的详情 / 专项扫描），均自动生成 hover 下拉。PC 端 hover 展开，触屏设备点击展开。页面 key 全表唯一（卖沽标的用 `shortput_510300`、卖宽跨用 `strangle_510300` 区分），order 控制大类排序。
- 报头为纯品牌展示（左品牌、右日期）；导航 sticky 贴顶。CSS 抽为共享常量 `NAV_CSS`（`scripts/generate_report.py`），四个生成脚本统一引用。扩展测试见 `tests/backtest/test_report_categories.py`（含"只改配置即新增多页大类并自动带下拉"的验证）。
- **总览页**：研究报头 + kicker + 大标题 + 四栏 KPI + 标的名片（含 sparkline）+ 组合亮点 + 稳健性矩阵 + 关键发现 + 目录锚点。
- **详情页**：研报正文结构（回测结论 / 风险收益 / 参数敏感 / 权益曲线 / 策略规则 / 逐日明细 / 方法边界），交互控件沿用同一砖红强调色。
- **移动端适配**：PC 端布局完全不变；≤900px 标签条横向可滚动；≤640px 走精简版——详情页只保留回测结论、风险收益、权益曲线，隐藏参数敏感/策略规则/方法边界/完整对照/逐日明细；总览页隐藏稳健性矩阵宽表，保留标的概览/组合/关键发现；多策略页隐藏各策略详情宽表，保留总览表。核心数字与图表在手机端完整可读。

详情页章节按决策漏斗排列：

1. **回测结论 Backtest Conclusion** — h2 标题在框外，框内两层：① 整体思路（现金担保卖沽 + 滚动移仓赚时间价值）；② 综合表现最优方案的介绍（分档担保、越跌越加 + 收益/回撤/卡玛数字）与买入持有对比；③ 净贷记与风险提示。配 4 个关键数字卡。口径说明不在此重复——保证金公式在「策略规则」章节，回测区间在副标题。排名描述（最高/次高）按该标的报告参数组动态计算
2. **风险收益 Risk–Return** — 主表 5 行 + 折叠区。回答"做哪种策略"
3. **参数敏感 Parameter Sensitivity** — 矩阵表：行=分档方案，列=价格区间。回答"参数怎么设"
4. **权益曲线** — 图例只留方案主体名（去括号与数字）
5. **策略规则**
6. **逐日移仓明细** — 默认折叠，5 个按钮，基准放最后：主方案 / 对照 / 实验·价格分位（500日）/ 实验·趋势过滤（MA20）/ 基准
7. **方法边界**

两表分工：**风险收益放结果，参数敏感放输入**，列完全不同，避免重复。

**主表筛选规则**（`generate_report.py`，可沿用）：主方案 → 卡玛比率最高 → 收益最高 → 每个策略族的 peer 代表 → 2 个基准。未入选方案进折叠区，附参数说明。固定比例不分档，不进参数矩阵，只在折叠区展示。

卡玛比率 = 年化收益 ÷ |最大回撤|（简化口径，Rf=0），在 `metrics.py` 计算。不计算 Sharpe——权益曲线持仓期间不反映浮盈浮亏，日收益仅 5% 非零，波动率被压平，Sharpe 会严重失真。

## 探索性实验

新想法先用 `scripts/experiments/strategy_experiments.py` 的 monkey-patch 框架验证，**不改引擎、不进注册表**；超越基准再考虑固化。

`collect_experiments()` 输出标准化数据（label / param 简短标识 / group_detail 组级说明 / perf / trades），由 `build_report_data.py` 写进 JSON。报告折叠区以"实验·"行复用方案表头；表下文字用 group_detail 按组去重。当前 6 组实验（A 价格分位 3 组 + D 趋势过滤 3 组）均未超越基准；明细按钮取各组中最具代表性的价格分位 500 日与趋势过滤 MA20。回撤自适应实验因设计死锁已撤下（见实验记录）。

两个坑：
- patch `_floor_ratio` 时须同时 patch `open_position` 和 `roll_position` 注入日期，否则移仓日用旧日期算出的结果虚高。
- 实验逐笔记录全量落盘（6 组约 130KB），换标的后需重跑。

**引擎缺陷**：2026-11-28 修复 8 项（选约不过滤移仓日、担保 double-release、开仓成本未计入 pnl 等），诊断确认 8 个正式方案均只开仓 1 次，全部修复零影响，主方案 +22.49% 不变。清单与账户层指标口径见 `docs/engineering_notes.md`；回归测试在 `tests/backtest/test_state_consistency.py`。

实验记录与结论写进 `research/experiments/2026-11-28_filters.md`，新实验追加新文件。

## 组合回测（已实施：引擎级共享资金池）

`src/optionlab/backtest/portfolio_engine.py` 是通用组合引擎——标的数从配置列表推断，不硬编码。策略的 `cash` 代理到共享 `CashPool`，`external_budget` 限制单标的担保。`scripts/build_portfolio_data.py` 按注册表全部标的构造组合，写入 `report_data.json` 的 `portfolio` 段。

**双重保证金约束**（每次开仓/移仓前动态计算）：

- 总担保 ≤ 组合权益 × **80%**（`TOTAL_CAP`，与单标的 `max_collateral_ratio` 一致）
- 单标的担保 ≤ 组合权益 × **30%**（`SINGLE_SYMBOL_CAP`）
- 两者取小：单标的预算 = min(组合权益×30%, 剩余总预算)；按标的顺序**先到先得**，体现资金竞争

**共同区间**：默认 2022-09-19 起（三标的期权都有数据的最早日），避免 510300 早期三年只有单标的的失真；510300 全区间数据保留在其详情页。

**结果**：组合收益 +20.94%/−9.03%/卡玛 0.51（单标的等权合成口径为 +22.92%/−2.88%/1.75）。共享池回撤更深是资金竞争的真实反映。共享池下成员标的绩效不可拆分。

**报告布局**：组合数据与单标的同 schema（`primary`/`variants`/`benchmarks`/`equity`），`build_html("组合")` 复用同一套模板——回测结论、风险收益主表、参数敏感、权益曲线、策略规则、逐日移仓明细、方法边界全部具备。组合额外跑 3 组参数（主方案 + 两个策略族代表）、ATM 无净贷记对照、ETF 等权买入持有基准。组合页顶部从 `data["portfolio"]` 读取，不污染 `symbols` 映射。

**新增标的**：只需在注册表 `symbols` 加一段，组合脚本自动纳入——无需改引擎或脚本。组合页的导航、成员表、曲线也按标的数动态生成。

## 新标的参数探索（2026-11-28）

510300/510500 不是简单平移 159915 档位——做了网格与局部扰动扫描：

- **510300**：底档比例×1.2 更优（+26.18%/卡玛 4.35，回撤几乎不变），已加入 `dyn_300_boost`
- **510500**：当前档位已是卡玛最优（×1.0 = 2.46），不改；但 count 族底档 50 张是灾难（−41.54% 回撤），扫描发现 **25 张卡玛 2.65、35 张收益 +40.71%**，已加入 `count_500_25/35`
- 结论：**参数组必须按标的独立探索**，平移档位只作起点；跨标的差异最大的参数组是固定比例（−23.09% ~ +50.02%）
- **主方案选取方法：参数平原法 + 族内归一化综合分**（2026-11-29 定稿，`scripts/select_primary.py`）——分三步：
  1. **族内平原度**：对每个策略族算收益与卡玛的变异系数（CV = 标准差/|均值|），CV 越小说明参数微调时表现越稳。单方案族不构成平原、不参与比较；负均值视为无穷大。
  2. **选最稳定族**：取（收益 CV + 卡玛 CV）最小的族。孤峰（如 510300 的 `count_linear_30` +63.4%/卡玛1.94、510500 的 `count_500_35` +40.7% 旁临 −41% 回撤的 50 张档）即便样本内亮眼也排除。
  3. **族内归一化综合分**：在存活族内，以**族内**最高收益、最高卡玛为基准（孤峰不进入基准），算
     `score = 0.5 × (收益/族内最高收益) + 0.5 × (卡玛/族内最高卡玛)`，取最高者为主方案。负分保留，如实反映亏损。
- **为何弃用旧的「收益门槛 + 卡玛」**：旧法门槛取全组最高收益 × 70%，基准来自已被排除的孤峰族方案，逻辑不自洽；且门槛常筛空候选触发 fallback，实际退化为「族内收益最高」，卡玛未参与决策（如 159915 的 `dyn_pyramid_20_05` 收益最高但卡玛仅 0.504，旧法会选它）。综合分让收益与卡玛各占一半，且归一化在族内进行，避免孤峰高收益抬高分母。
- **结果**：159915 `dyn_pyramid_20_04`（综合分 0.985）、510300 `dyn_300_boost`（1.000）、510500 `dyn_pyramid_20_04`（1.000）。三标的冠军与旧法一致——两法在**先过滤孤峰**的前提下殊途同归，差别只在第二步的决策透明度。三标的的 `dynamic_floor` 族均为参数平原（收益 CV 0.01~0.14），`count_by_price` 族为孤峰（CV 0.23~0.82）。
- **关于加权**：此法只在**已过滤孤峰的族内**做双指标等权打分，不是跨策略族的通用综合评价。跨族比较仍由第一步平原度把关，加权不参与——这避免了"用孤峰的高收益把综合分拉高"（若不先过滤，510300 的 `count_linear_30` 会以 0.722 虚居第一，510500 的 `count_500_35` 会以 0.946 虚居第一）。等权而非调权重，是因为收益与卡玛同为关键目标、无先验理由偏重其一；权重敏感性未做系统检验，属已知局限。来源：Bailey & López de Prado (2014) DSR；Harvey-Liu-Zhu 多重检验；López de Prado (2018) Purged CV；JRC Step 6 Aggregation（JRC"比率之间不再反复复合"的纪律针对通用综合评价，此处等权打分仅限族内、且两指标量纲已各自归一化，不与之冲突）。
- **已知局限**：本回测为单一样本内区间、未做 Walk-Forward 或 DSR/PBO 校正，冠军仍有选择偏差风险；参数平原法降低但未消除此风险。报告里的机制描述、风险提示随主方案所属策略族动态生成，不硬编码"动态保证金率"

**充分调参复核（2026-11-29，`scripts/scan_local_perturbation.py`）**：上述族内 CV 基于 2–5 个稀疏预设点，存在采样密度不对等问题。用局部扰动网格复核——以预设方案为原型、保持档位形态，只扰动底档缩放（0.7~1.3）与相邻比值偏移（±0.1），每族 25 点，中心点精确复现预设方案（差为 0）：

| 标的 | 族（原型） | 中心卡玛 | 邻域稳健 | 平原宽 | 判定 |
|---|---|---:|---:|---:|---|
| 159915 | dynamic (dyn_20_04) | 1.023 | 0.75 | 16% | 平原 |
| 159915 | count (pyramid_50) | 0.997 | 0.59 | 24% | 平原 |
| 510300 | dynamic (dyn_300_boost) | 4.354 | 0.85 | 28% | 平原 |
| 510300 | count (pyramid_50) | 3.507 | 0.86 | 24% | 平原 |
| 510500 | dynamic (dyn_20_04) | 2.460 | 0.86 | 32% | 平原 |
| 510500 | count (pyramid_50) | 0.013 | 0.32 | 12% | 孤峰 |
| 510500 | count (count_500_25) | 2.649 | 0.73 | 12% | 平原 |

**结论修正**：充分调参后，原先被稀疏点 CV 判为"孤峰"的 159915/510300 count 族实为平原；510500 count 族的"孤峰"是原型选错（`count_pyramid_50` 本身差），换 `count_500_25` 后亦为平原。**唯一真实孤峰是 `count_pyramid_50`，不应据此否定整个 count 族**。六个原型中五个为平原，故最终选 primary 仍回到两阶段筛选（收益门槛 + 卡玛），当前三个 primary 保持不变。

数据：`outputs/backtest/local_perturbation.json`。教训已写入 Skill `backtest-methodology/references/pitfalls.md` 坑 1/2。

探索脚本为临时性质，跑完即删；结论与数字固化在注册表 variant 的 `note` 与汇总页「关键发现」中。

## 多策略回测（卖沽之外）

按卖沽的同一逻辑（机械滚动、每月移仓、多参数组、三标的、共同区间）回测主流期权策略，检验"卖沽是不是最优"。

- **实现**：`src/optionlab/backtest/multileg_engine.py` 通用多腿框架（腿 = call_put × moneyness × direction × weight）；配置 `config/multileg_registry.yaml`；批量脚本 `scripts/build_multileg_data.py`；报告 `scripts/generate_multileg_report.py`（**暂时停用**，数据待复核）
- **策略族**：备兑看涨、卖出宽跨式、铁鹰、牛市看跌价差、熊市看涨价差、买入跨式（对照组）。每族 3 组参数，三标的各跑一遍
- **口径**：空腿按上交所官方公式冻结担保（`docs/assumptions.md`）；纯多腿（买入跨式）按权利金支出定张数；逐笔 pnl 之和 = 权益变动（已验证）；现货底仓按空 Call 张数 1:1 配置
- **权益口径（2026-11-29 修正）**：`权益 = cash + 空腿担保 + 现货市值 + 多腿市值 − 空腿市值`。空腿按当前结算价可买回，必须从权益扣除——否则开仓当日收到的权利金会让权益凭空增加（曾出现首日权益 109.6 万的虚高）。修正后所有空腿策略首日权益回到 100 万 ± 手续费。
- **保证金公式（2026-11-29 核对官方）**：认购 `[前结算价 + Max(12%×标的前收 − 认购虚值, 7%×标的前收)] × 合约单位`，**无 Min(K) 上限**；认沽 `Min[前结算价 + Max(12%×标的前收 − 认沽虚值, 7%×K), K] × 合约单位`，**有 Min(K) 上限**。早期版本给认购多加了 Min(K)，已按上交所《股票期权试点风险控制管理办法》第十五条修正。
- **腿权重计入担保（2026-11-29 修正）**：担保预算按 `coll × weight` 计算，避免 P:C=3:1 变成 3 倍杠杆的虚假收益。修正前"收益 157%→469%"是 bug，修正后静态比例收益仅 157%→182%。
- **来源分级**：方法论来自富途期权组合简介、瑞达期货《期权市场策略回顾与效果评估》（一手）；雪球实测帖仅作方法启示（非一手），结论以本回测数据为准

## 卖宽跨策略族页面

卖宽跨与卖沽采用相同的页面体系，由 `scripts/generate_strangle_report.py` 生成：

- `report_strangle.html` —— 策略总览：三标的绩效对比（静态最优 vs 动态比例最优）+ 入口
- `report_strangle_portfolio.html` —— 组合页：三标的共享资金池回测（总担保 ≤ 权益 80%、单标的 ≤ 30%、先到先得）+ ECharts 权益曲线 + 逐笔明细
- `report_strangle_{symbol}.html` —— 三标的详情页：绩效卡、参数对照表、ECharts 权益曲线、逐笔移仓明细（最近 40 笔）
- `report_strangle_scan.html` —— 专项扫描：跨度 × 比例 × 按价格动态调整的四组正交扫描（额外的分析页，不对应卖沽结构）

6 页与卖沽结构一一对应（总览/组合/510300/510500/159915/专项扫描）。数据来自 `multileg_data.json`、`dynamic_ratio.json`、`strangle_portfolio.json`。日期序列从 `report_data.json` 截取 2022-09-19 之后的共同区间（1015 个交易日）。

**卖宽跨组合引擎**（`src/optionlab/backtest/multileg_portfolio_engine.py`）：复用单腿引擎的选腿、保证金、成本与绩效函数，改为共享 cash + 双重担保约束；逐日按结算价更新多腿市值（空腿为可买回义务，从权益扣除）；期末平仓实现未实现盈亏，保证 `Σpnl = 期末权益 − 初始资金`（已固化为单测）。组合回测结果：+157.10% / 回撤 −35.48% / 卡玛 0.71 / 308 笔移仓。

## 卖宽跨专项扫描

对卖出宽跨式做四组正交参数扫描（`scripts/scan_strangle.py` → `outputs/backtest/report_strangle.html`）：

- **档位参数化**：用虚值百分比 `OTMPCT:X` 表达跨度，跨标的可比；支持 `OTM1~OTM4` 档位序号、浮点腿权重（P:C 比例）、按标的价格动态调整 C 腿档位（`price_adjust=(阈值, 高价位档位)`）
- **四组扫描**：A 卖购跨度（3/5/8/12%）→ B 卖沽跨度 → C P:C 张数比（1:2~3:1）→ D 按价格动态调整（wide/tight）
- **关键发现**：
  - 510300 最优 +164.6%/卡玛1.33（P=OTMPCT:3, C=OTMPCT:8, 1:1, tight 调整）；510500 最优 +93.7%/0.39（P=OTM1, C=OTMPCT:5, 1.5:1, tight）
  - 159915 全组卡玛 ≤ 0.07——创业板波动大，双卖不适用
  - **加卖沽张数是杠杆不是改进**：510300 从 1:1 到 3:1，收益 157%→469% 但卡玛 1.16→0.84
  - "高价时卖更实的购"（tight）在两个标的都提升卡玛，是稳健改进；"卖更虚"（wide）反而降

## 口径

- 保证金：上交所 ETF 期权公式 + 券商上浮 20%（见 `docs/assumptions.md`）
- 权益曲线与买入持有均从期权首个交易日起算
- 成交价用结算价代理；滑点 0；成本 ¥2/张/边
- 净贷记是滚仓当日现金流，不是利润
