# 回测报告与方案管理

本文是**卖沽回测的权威流程文档**。创业板（159915）已按此流程完成，其他标的照此办理。
数据取数见 `docs/data_maintenance.md`，口径与命名见 `docs/assumptions.md`。

## 架构

```
config/strategy_registry.yaml   ← 方案注册（策略族 + 参数组 + 调参记录）
        ↓
scripts/build_report_data.py    ← 按注册表跑回测 + 跑实验，产出 JSON
        ↓
outputs/backtest/report_data.json  ← 统一 schema（meta + symbols + experiments）
        ↓
scripts/generate_report.py      ← 渲染 HTML（浅底研报风）
        ↓
outputs/backtest/report.html
```

数据与展示分离：加参数组只改注册表，不改渲染代码；加标的用 `--symbols`。

## 生成命令

```bash
# 跑回测 + 6 组实验，生成数据（默认读注册表标的）
python scripts/build_report_data.py

# 多标的
python scripts/build_report_data.py --symbols 159915 510300

# 渲染 HTML（单标的输出 report.html，多标的输出 report_<代码>.html）
python scripts/generate_report.py
python scripts/generate_report.py --symbols 159915 510300
```

`build_report_data.py` 会多跑一遍实验（约 1–2 分钟）。生成后脚本抽取内联 JS 到 `_check_*.js`，`node --check` 校验后删除。

## 方案注册表

`config/strategy_registry.yaml` 是方案的唯一来源：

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

1. **回测结论 Backtest Conclusion** — h2 标题在框外，框内两层：① 整体思路（现金担保卖沽 + 滚动移仓赚时间价值）；② 综合表现最优方案的介绍（分档担保、越跌越加 + 收益/回撤/卡玛数字）与买入持有对比；③ 净贷记与风险提示。配 4 个关键数字卡。口径说明不在此重复——保证金公式在「策略规则」章节，回测区间在副标题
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

**引擎已修缺陷（2026-11-28，详见 `docs/assumptions.md`）**：① `open_position` 不检查移仓日是否已过——现注入 `roll_dates` 排除，远月在日历外的除外；② 担保 double-release 与到期强平漏释放；③ 开仓成本未计入 pnl；④ 无列空帧 KeyError；⑤ 移仓选约不过滤；⑥ 行缺失时按最近结算价兜底；⑦ fee/slippage 字段重复；⑧ 删 `_openable_dates()` 死代码。诊断确认 8 个正式方案均只开仓 1 次，全部修复对它们零影响，主方案 +22.49% 不变。新增 7 项状态一致性回归测试（`tests/backtest/test_state_consistency.py`）。

实验记录与结论写进 `research/experiments/2026-11-28_filters.md`，新实验追加新文件。

## 组合回测（待办）

三标的组合（每标的保证金 ≤ 总资金 50%）尚未实施。两种方案：

- **组合层包装**：各标的独立跑回测，权益曲线按权重合成。实现简单，但非真实共享资金池。
- **引擎多标的改造**：`BacktestConfig` 支持 `symbols: list`，策略层维护 `dict[symbol, Position]`，共享现金。改动大，但能反映资金竞争。

建议先做组合层包装验证方向，再决定是否改引擎。

## 口径

- 保证金：上交所 ETF 期权公式 + 券商上浮 20%（见 `docs/assumptions.md`）
- 权益曲线与买入持有均从期权首个交易日起算
- 成交价用结算价代理；滑点 0；成本 ¥2/张/边
- 净贷记是滚仓当日现金流，不是利润
