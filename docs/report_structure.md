# 回测报告结构规范

本报告体系由**配置驱动**，所有策略大类采用统一页面结构。本文件是结构与流程的唯一规范来源；新增策略或页面须先读本文件，按规范执行。

## 一、统一页面结构

每个策略大类固定 5 个页面，顺序一致：

| 序 | 页面 | 内容 | 命名规则 |
|---:|---|---|---|
| 1 | 总览 | 该策略三标的绩效对比 + 核心结论 + 入口 | `report_{key}.html` |
| 2-4 | 三标的详情 | 绩效卡 + 参数对照 + 权益曲线 + 逐笔明细 | `report_{key}_{symbol}.html` |
| 5 | 专项扫描 | 该策略特有的参数稳健性／横向扫描 | `report_{key}_scan.html` |

当前两个大类：

- **卖沽**（key=`shortput`）：总览 / 510300 / 510500 / 159915 / 专项扫描
- **卖宽跨**（key=`strangle`）：总览 / 510300 / 510500 / 159915 / 专项扫描

两类的 5 个页面**一一对应、顺序一致、命名对称**：`report_{key}.html` / `report_{key}_{symbol}.html` ×3 / `report_{key}_scan.html`。

**组合页暂停展示（2026-11-29）**：原每类第 2 页为共享资金池组合（`report_{key}_portfolio.html`），因保证金按开仓锁定、未模拟维持保证金活变化与追保强平，口径待复核，已从导航与首页撤下。引擎（`portfolio_engine.py` / `multileg_portfolio_engine.py`）、构建脚本、数据与生成函数全部保留；两个生成脚本各有 `GENERATE_PORTFOLIO_PAGES` 开关（默认 `False`），改 `True` 即恢复生成。总览页的组合表现段保留但已标注"口径待复核"。

全站默认页 `report.html` 是研究首页（key=`home`，导航标签「首页」，与各策略下的「总览」区分），不属于任何策略大类。

## 二、配置是唯一来源

`config/report_categories.yaml` 定义导航结构：

- `home`：默认页（总览）
- `categories`：策略大类列表，每项含 `key`/`label`/`order`/`pages`
- 页面数 ≥ 2 的大类**自动**显示下拉（PC hover、触屏点击），无需手写标记
- `order` 控制大类排序，`pages[0]` 视为该大类总览页
- 页面 key 全表唯一（脚本校验）

**新增策略大类的流程**（只需改配置 + 写生成脚本，不改导航代码）：

1. 写新策略的数据生成脚本，产出 `outputs/backtest/{key}_data.json`
2. 写新策略的页面生成脚本，按上表 6 页命名产出 HTML
3. 在 `report_categories.yaml` 的 `categories` 下追加一段，配置 6 个页面
4. 在跨策略总览 `generate_home.py` 里加一块核心指标
5. 运行全部生成脚本，执行 `ruff check` / `pytest` / `node --check` / 断链检查

## 三、生成脚本分工

| 脚本 | 产出 |
|---|---|
| `generate_report.py` | 卖沽三标的页、总览页；共享 `NAV_CSS` 与 `build_nav`。组合页生成函数保留，`GENERATE_PORTFOLIO_PAGES=False` 暂停 |
| `generate_shortput_scan.py` | 卖沽专项扫描页（参数平原复核） |
| `generate_strangle_report.py` | 卖宽跨总览、三标的详情、专项扫描；组合页生成函数保留，`GENERATE_PORTFOLIO_PAGES=False` 暂停 |
| `generate_home.py` | 跨策略总览 `report.html` |
| `generate_multileg_report.py` | 横向研究完整对比页——**暂时停用**，早期回测数据待复核，页面不生成、不入导航 |

所有生成脚本从 `generate_report.py` 导入 `NAV_CSS` 与 `build_nav`，样式与导航只维护一处。

## 四、页面内部章节（跨策略统一）

三标的详情页统一六章，顺序一致：

1. 回测结论（整体思路 / 主方案 / 对照基准 / 净贷记 / 风险）
2. 风险收益（本策略参数组对照 + 跨策略族对照 + 买入持有基准）
3. 参数敏感（该策略的专项扫描最优组）
4. 权益曲线（ECharts）
5. 策略规则（开仓 / 移仓 / 动态比例 / 约束）
6. 方法边界（滑点、保证金口径、回撤路径、尾部风险）

逐笔移仓明细以折叠区附于末章后。总览页同样统一四章：标的概览 / 组合表现 / 稳健性矩阵 / 关键发现，并配四个 KPI 与带走势缩略图的标的卡片。

研究首页 `report.html` 采用大标题 + 四个 KPI + **数据驱动的横向条目列表**（每行：编号 / 策略名 / 简介 / 核心数字 / 入口）。新增策略只需在 `generate_home.py` 的 `sections` 列表追加一项，无需改布局。数字全部从 JSON 自动读取。

## 五、计算口径（跨策略统一）

- 空腿保证金按上交所《股票期权试点风险控制管理办法》第十五条：认购无 Min(K) 上限、认沽有 Min(K) 上限
- 腿权重必须计入担保预算，禁止意外杠杆
- 权益 = cash + 空腿担保 + 现货市值 + 多腿市值 − 空腿市值
- 组合页（暂停展示）：总担保 ≤ 权益 × 80%，单标的 ≤ 30%，先到先得；保证金按开仓锁定，未模拟维持保证金活变化与追保强平，口径待复核
- 强制恒等式：`Σpnl = 期末权益 − 初始资金`；首日权益 ∈ [初始资金−1%, 初始资金]

口径修正与踩坑记录见 Skill `backtest-methodology/references/pitfalls.md` 坑 13/14/15。

## 六、验证清单

每次改动报告结构后必须执行：

```bash
ruff check src tests scripts
pytest -q
node --check outputs/backtest/_check_*.js   # 内联 ECharts JS
python -c "..."  # 断链检查（见 docs/backtest_report.md）
```

并逐页核对导航：策略大类数量、下拉子页顺序、当前页高亮唯一。
