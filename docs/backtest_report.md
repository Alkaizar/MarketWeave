# 回测报告与方案管理

## 架构

回测报告由三层组成：

```
config/strategy_registry.yaml   ← 方案注册（策略族 + 参数组 + 调参记录）
        ↓
scripts/build_report_data.py    ← 按注册表跑回测，产出 JSON
        ↓
outputs/backtest/report_data.json  ← 统一 schema（meta + symbols）
        ↓
scripts/generate_report.py      ← 渲染 HTML（浅底研报风）
        ↓
outputs/backtest/report.html
```

数据与展示分离：加参数组只改注册表，不改渲染代码；加标的只需 `--symbols`。

## 方案注册表

`config/strategy_registry.yaml` 是方案的唯一来源，结构：

- **策略族（families）**：一种策略逻辑，如动态保证金率、倒金字塔分档、固定比例。命名遵循期权卖方实务习惯，非监管标准术语（见 `docs/assumptions.md`）。
- **参数组（variants）**：族内的具体参数，每组带 `key`、`label`、`role`、`note`、`params`。
  - `role: primary` 主方案（全表唯一）
  - `role: peer` 跨策略族对照（进绩效对比表）
  - `role: sensitivity` 同族参数对照（进参数对照表）
- **调参记录**：`note` 写清为什么试这组参数，历史参数组保留不删，便于回溯。

### 新增参数组

在对应族下追加一项：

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

然后重跑两条命令（见下）。新参数组自动出现在参数对照表。

### 新增策略族

新增一个 `families` 项，填 `key`/`label`/`description`，其下挂参数组。若要进绩效对比表，把代表组的 `role` 设为 `peer`。引擎需支持该策略的参数字段（见 `src/optionlab/backtest/config.py`）。

### 新增标的

1. 用 `config/etf_universe.yaml` 的取数流程准备数据（见 `docs/data_maintenance.md`）。
2. `build_report_data.py --symbols 新代码` 跑回测。
3. `generate_report.py --symbols 新代码` 生成 `report_新代码.html`。

注册表当前只有一个 `symbol` 字段作为默认标的；`--symbols` 可覆盖，跨标的复用同一批参数组，结果可比。

## 生成命令

```bash
# 1. 跑回测、生成数据（默认读注册表标的，当前 8 组参数）
python scripts/build_report_data.py

# 多标的
python scripts/build_report_data.py --symbols 159915 510300

# 2. 渲染 HTML
python scripts/generate_report.py

# 多标的时输出 report_159915.html / report_510300.html
python scripts/generate_report.py --symbols 159915 510300
```

生成后脚本自动抽取内联 JS 到 `_check_*.js`，用 `node --check` 校验语法后删除。

## 报告结构（决策漏斗）

1. **TL;DR** — 结论 + 关键数字卡
2. **风险收益 Risk–Return** — 主表 5 行（筛选规则见下）+ 折叠区（未入选方案与实验记录）。回答"做哪种策略"
3. **参数敏感 Parameter Sensitivity** — 矩阵表：行=分档方案，列=价格区间，单元格=该区间参数值。回答"参数怎么设"
4. **权益曲线** — 主方案 / 跨族对照 / 基准
5. **策略规则**
6. **逐日移仓明细** — 默认折叠，可切换方案
7. **方法边界** — 口径与复现限制

两表分工原则：**风险收益放结果（所有方案的绩效），参数敏感放输入（所有方案的参数设置）**，列完全不同，避免重复。

Calmar 指标：年化收益 ÷ |最大回撤|（简化口径，Rf=0），在 `metrics.py` 计算，`Performance.calmar_ratio` 落盘。不计算 Sharpe——本策略权益曲线在持仓期间不反映浮盈浮亏，日收益仅 5% 的日子非零，波动率被压平，Sharpe 会严重失真。

报告展示哪些参数组由注册表 `report_variants` 控制（当前 5 组），其余参数组仍留在注册表供回溯。

**风险收益主表筛选规则**（代码在 `generate_report.py`，可沿用到其他标的）：主方案 → 卡玛比率最高 → 收益最高 → 每个策略族的 peer 代表 → 2 个基准。未入选方案进折叠区"完整对照与实验记录"，附参数说明。固定比例不进参数矩阵（不分区间，非分档方案），只在折叠区展示。

**探索性实验**：新想法先用 `scripts/experiments/strategy_experiments.py` 的 monkey-patch 框架验证，不改引擎、不进注册表；效果超越基准再考虑固化。`collect_experiments()` 跑全部实验并输出标准化数据（label / param 简短标识 / group_detail 组级机制说明 / perf），由 `build_report_data.py` 写进 JSON，报告折叠区以"实验·"行复用方案表头展示。表下文字用 group_detail 按组去重，不与表格参数列重复。完整设计写进 `research/experiments/`。注意：patch `_floor_ratio` 时须同时 patch `open_position` 和 `roll_position` 注入日期，否则移仓日用旧日期算出的结果虚高。

## 口径

- 保证金：上交所 ETF 期权公式 + 券商上浮 20%（见 `docs/assumptions.md`）
- 权益曲线与买入持有均从期权首个交易日起算
- 成交价用结算价代理；滑点 0；成本 ¥2/张/边
- 净贷记是滚仓当日现金流，不是利润
