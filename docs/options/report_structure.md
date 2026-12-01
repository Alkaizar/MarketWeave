# 回测报告结构规范

本报告体系由**配置驱动**，所有策略大类采用统一页面结构。本文件是结构与流程的唯一规范来源；新增策略或页面须先读本文件，按规范执行。

## 一、统一页面结构

每个策略族固定「1 总览 + N 标的详情 + 专项页」结构，顺序一致：

| 序 | 页面 | 内容 | 命名规则 |
|---:|---|---|---|
| 1 | 总览 | 该策略各标的绩效对比 + 核心结论 + 入口 | `report_{key}.html` |
| 2..N+1 | 标的详情 | 绩效卡 + 参数对照 + 权益曲线 + 逐笔明细 | `report_{key}_{symbol}.html` |
| 专项 | 方法 | 该策略的函数定义／选择与稳健性 | `report_method.html` |
| 专项 | Alpha | 受控对照实验：剔除标的 beta 后比较策略本身（`report_alpha.html`） | `report_{key}_alpha.html` |

专项页可多于一个（卖沽现有「方法」「Alpha」两页）。Alpha 页是一次性受控实验：选四标的 ETF 价格首尾差 ≤±2% 的共同区间，各标的同一流程重调参后比较，证据在独立的 `function_tuning_{sym}_alpha_p2.json`，不覆盖正式调参证据。

标的数以 `config/options/strategy_registry.yaml` 为准（当前 5 个：510050 / 510300 / 510500 / 159915 / 588000；Alpha 实验只含四标的，不含后来入网的 588000）；新增标的自动适配，不硬编码页数。

当前展示一个策略族：

- **Short Put**（key=`shortput`）：Overview / 510050 / 510300 / 510500 / 159915 / Method

**卖宽跨（key=`strangle`）暂隐（2026-11-29）**：口径待逐项复核，页面不生成、不入导航；结构与脚本保留，`config/shared/report_categories.yaml` 中有恢复注释，取消注释并恢复 `ci.yml` / `pages.yml` 的 `generate_strangle_report.py` 步骤即可。届时其 5 页与卖沽一一对应、顺序一致、命名对称：`report_{key}.html` / `report_{key}_{symbol}.html` ×3 / `report_{key}_scan.html`。

**多标的组合已移除（2026-11-29）**：原每类第 2 页为共享资金池组合（`report_{key}_portfolio.html`），因保证金按开仓锁定、未模拟维持保证金活变化与追保强平，口径易错，已全部删除——两个组合引擎、两个构建脚本、组合页生成函数、组合数据与相关测试均移除；`short_put.py` 中的组合钩子（`CashPool` / `external_budget`）也一并清除。只保留单标的独立回测。总览页的组合表现章节、KPI 项与目录锚点已移除。

全站默认页 `report.html` 是研究首页（key=`home`，label=`HOME`），报头右侧有 HOME 链接，不属于任何策略族。

## 二、配置是唯一来源

`config/shared/report_categories.yaml` 定义**三层导航**（2026-11-30 改版，详见 `navigation_redesign_spec.md`）：

- `home`：默认页，label 为 `HOME`（置于报头右侧，不在导航行）
- `groups`：资产类别（如 ETF Options / ETF Funds），每项含 `key`/`label`/`order`/`families`
- `families`：策略族（如 Short Put / Grid），每项含 `key`/`label`/`pages`
- `pages`：具体页面（Overview / 标的 / Method），`pages[0]` 为该族总览页
- `disabled: true` 的类别整块置灰、不产生可点链接；`placeholder` 为占位文字
- 所有 label 全英文（与品牌区协调），但页面 key 保持英文语义键名
- 页面 key 全表唯一（脚本校验），导航全部链接铺开、无下拉

**新增策略族的流程**（只需改配置 + 写生成脚本，不改导航代码）：

1. 写新策略的数据生成脚本，产出 `outputs/backtest/{key}_data.json`
2. 写新策略的页面生成脚本，按上表结构命名产出 HTML
3. 在 `report_categories.yaml` 对应 group 的 `families` 下追加一段，配置页面
4. 在跨策略首页 `generate_home.py` 里加一块核心指标
5. 运行全部生成脚本，执行 `ruff check` / `pytest` / `node --check` / 断链检查

## 三、生成脚本分工

| 脚本 | 产出 |
|---|---|
| `generate_report.py` | 卖沽各标的页、总览页；共享 `NAV_CSS` 与 `build_nav` 的转发层 |
| `generate_shortput_scan.py` | 卖沽方法页（函数定义/选择/验证，report_method.html） |
| `generate_alpha_report.py` | 卖沽 Alpha 页（受控对照实验，report_alpha.html） |
| `generate_strangle_report.py` | 卖宽跨总览、各标的详情、稳健性复核（暂隐，工作流不调用） |
| `generate_home.py` | 首页 `report.html`（当前为卖沽专属总览） |
| `generate_multileg_report.py` | 横向研究完整对比页——**暂时停用**，早期回测数据待复核，页面不生成、不入导航 |

`NAV_CSS` 与 `build_nav` 的真相源在 `scripts/shared/nav.py`（三层结构 + 全英文 label）；各生成脚本经 `generate_report.py` 的转发函数导入，样式与导航只维护一处。各页面 `<title>` 为英文，映射见 `navigation_redesign_spec.md` 2.7；页面正文仍为中文。

## 四、页面内部章节（跨策略统一）

各标的详情页统一六章，顺序一致：

1. 回测结论（整体思路 / 主方案 / 对照基准 / 净贷记 / 风险）
2. 风险收益（本策略参数组对照 + 跨策略族对照 + 买入持有基准）
3. 参数敏感（该策略的稳健性复核最优组）
4. 权益曲线（ECharts）
5. 策略规则（开仓 / 移仓 / 动态比例 / 约束）
6. 方法边界（滑点、保证金口径、回撤路径、尾部风险）

逐笔移仓明细以折叠区附于末章后。总览页统一三章：**核心发现 → 标的概览 → 稳健性矩阵**，结论前置、证据后置。两页 KPI 结构完全统一：四栏，展示**同一个整体最优方案（绝对综合分最高，与 `select_primary.py` 同公式）的四项画像**——标的 / 该方案收益率 / 该方案综合评分 / 该方案最大回撤；不用平均值，也不会把不同标的的最优值拼在一起。标的概览统一为共用表头的表格，每标的一行（排名/标的/主方案/综合评分/累计收益/最大回撤/详情），两页表头与样式一致；不含折线图。

研究首页 `report.html`（标题「ETF 期权卖沽：开仓方案与仓位测算」）采用大标题（下附行情基准日）+ **五列标的决策区**（每列一个标的：行情点位/涨跌幅 + 该标的自身的建议张数、仓位比例、综合评分）+ **标的方案区**（小标题「标的方案 · 区间与合约明细」，每标的卡含 ATM 合约、保证金/张、当前仓位比例与连续仓位曲线）+ **方案对照表** + **回测证据** 的结构。内容主线是「按行情给方案与仓位」，回测证据下移作为依据。不使用四栏 KPI——每标的行情与其决策指标一一对应；但保留「最优综合评分/平均收益」汇总块与「标的/收益/综合评分」表。

**标的顺序**：全站（首页行情卡/明细卡/方案对照表、总览页表格与矩阵、方法页、导航）统一按 `config/shared/display_order.yaml` 的清单排列（波动率从低到高：510050 / 510300 / 510500 / 159915 / 588000）。该清单经 `universe.registry_symbols()` 下发，新增标的只需改注册表与展示清单，不改页面脚本。

**当前仓位比例口径**：三处（行情卡、明细卡标题、方案对照表）同用 `advice.json` 的 `floor_ratio`（`resolve_floor(spot)` 真值），不从展示曲线的采样点反查——后者取上边界值，函数递减时会系统性偏低。仓位曲线按函数在 0.45~1.85 倍参考价密集采样 48 点画连续折线，当前价圆点的 y 也用 `floor_ratio`，与文字一致。

开仓方案区块从 `advice.json` 读取建议张数，并对照 `strategy_registry.yaml` 渲染每个标的的**价格区间→仓位比例表**，当前点位所在档高亮。方案对照表列出各标的推荐方案、区间说明、当前比例与建议张数。回测证据区保留大标题加横向条目列表（编号 / 策略名 / 简介 / 核心数字 / 入口）。`advice.json` 缺失时建议区不显示，不编造。新增策略只需在 `generate_home.py` 的 `sections` 列表追加一项。数字全部从 JSON 自动读取。

**主方案联动**：首页不硬编码任何方案名或函数——方案 key 取自 `report_data.json` 的 `symbols.{s}.primary`，仓位曲线按该 key 从注册表读取函数参数并密集采样，权益/绩效取自该方案的回测结果。因此重新选主（`select_primary.py --apply` → 重建 `report_data.json` → 重生成 `advice.json`）后，首页的方案名、仓位曲线、建议张数、绩效数字**全部自动跟随**，无需改前端代码。已用临时切换 primary 的方式验证联动生效。

## 五、计算口径（跨策略统一）

- 空腿保证金按上交所《股票期权试点风险控制管理办法》第十五条：认购无 Min(K) 上限、认沽有 Min(K) 上限
- 腿权重必须计入担保预算，禁止意外杠杆
- 权益 = cash + 空腿担保 + 现货市值 + 多腿市值 − 空腿市值
- 组合回测已移除（2026-11-29）：保证金按开仓锁定、未模拟维持保证金活变化与追保强平，口径易错；相关引擎/脚本/数据/页面全部删除
- 强制恒等式：`Σpnl = 期末权益 − 初始资金`；首日权益 ∈ [初始资金−1%, 初始资金]

口径修正与踩坑记录见 Skill `backtest-methodology/references/pitfalls.md` 坑 13/14/15。

## 六、验证清单

每次改动报告结构后必须执行：

```bash
ruff check src tests scripts
pytest -q
node --check outputs/backtest/_check_*.js   # 内联 ECharts JS
python -c "..."  # 断链检查（见 docs/options/backtest_report.md）
```

并逐页核对导航：策略大类数量、下拉子页顺序、当前页高亮唯一。
