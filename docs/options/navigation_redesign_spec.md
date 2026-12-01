# 导航改版设计说明

> 状态：**已实施**（2026-11-30）。本文记录目标形态与改造点，实施后与代码一致。
> 落地时同步更新了 `docs/options/report_structure.md` 第二节的导航描述。
> 范围：导航 + 浏览器标签名（`<title>`）英文化；**页面正文保持中文**，不在此次范围。

## 一、背景与目标

当前导航为「首页 + 单一策略大类平铺」两层，随着两类变化已不够用：

1. **测试对象分两类**：ETF 期权、ETF 基金，未来可能扩展。资产类别与策略族是两个不同维度，现有配置把它们压成同一层（`categories` 直接是策略族）。
2. **标的增加**：卖沽已完成 510050（提交 `431e294`/`2327597`，`report_510050.html` 已生成），但导航未含该标的。
3. **ETF 基金在计划中**：目前仅有 study 框架与 `grid_510300_study.json`，无 HTML 页面，导航不能有可点链接。

目标：
1. 把导航改成三层结构（资产类别 → 策略族 → 页面），所有链接铺开可直接点击，无下拉。
2. **导航与浏览器标签名全英文化**，与英文品牌区（ETF OPTIONS RESEARCH）协调。
3. 英文化后，原「数字(Georgia)+中文(宋体)混排不等高」问题自然消失（同属拉丁字体栈），无需单独修正。

## 二、目标形态

整体顶部区域自下而上三段：报头、导航行、正文起点。

### 2.1 报头

- 左：`OP` 方块标记 + `ETF OPTIONS RESEARCH`（沿用现有品牌区）。
- 右：`YYYY-MM-DD · Research Note`（10px 小字灰）+ `HOME`（15px 暗红、字间距拉开、下划线；移动端 13px）。字号层级：品牌 20 → HOME 15 → 导航链接 13 → 日期 10。
- **HOME 从导航行移入报头右侧**，不再作为独立导航项；它是"回全站首页"的入口，语义上归属品牌区。
- 导航行标的页的展示顺序**不取配置里的排列**，由 `universe.registry_symbols()` 按 `config/shared/display_order.yaml` 动态重排（波动率从低到高）；配置中标的页顺序仅作声明。新增标的只需改注册表与展示清单。

### 2.2 导航区（核心形态）

按资产类别分块，每块：左侧类别标签（跨行居中），右侧每个策略族一行。

```
ETF Options │ Short Put │ Overview  510050  510300  510500  159915  Method
            │ Short Strangle │（暂隐，不显示）
ETF Funds   │ Grid · Planned（灰，不可点，无标的链接）
```

层级语义：**左列 = 资产类别；行 = 策略族；行内链接 = 具体页面/标的**。扩展时只加行或行内加链接，结构不变。

### 2.3 命名与链接规则（全英文）

| 中文 | 英文导航 | 依据 |
|---|---|---|
| HOME | HOME | 已定稿 |
| ETF 期权 | ETF Options | 现有 kicker 用法 |
| ETF 基金 | ETF Funds | 与用户口径一致（项目内部称 ETF 现货） |
| 卖沽策略 | Short Put | 报告英文副标题 Cash-Secured Short Put |
| 总览 | Overview | 通用 |
| 方法 | Method | 报告 title 用 Short Put · Methodology，与引擎 formula_type 术语一致 |
| 网格策略 | Grid | — |
| 规划中 | Planned | — |
| 卖宽跨（暂隐） | Short Strangle | 暂不显示，配置注释保留 |

- 策略族名（如 `Short Put`）本身即链接，指向该族总览页（`report_{key}.html`）——但**当前实现选择保留 `Overview` 链接**（见 2.5 权衡），最终以 2.5 为准。
- 当前页高亮：标的页高亮对应标的代码；总览页高亮 `Overview`。
- 导航 label 用英文，但**页面 key 保持中文语义对应的英文键名不变**（`shortput_*`/`fit`/`shortput_overview`），避免牵动 `active` 匹配逻辑与调用点。

### 2.4 当前实施范围（按现有产物收敛）

| 资产类别 | 策略族 | 状态 | 导航行为 |
|---|---|---|---|
| ETF Options | Short Put | 已就绪（含 510050） | 4 个标的可点 + Method |
| ETF Options | Short Strangle | 口径待复核 | 不显示（留配置注释供恢复） |
| ETF Funds | Grid | study 框架，无 HTML | 整行置灰 `Grid · Planned`，无链接 |

510050 已在卖沽标的清单中，必须入导航；ETF 基金各策略在生成出真实 HTML 页面前一律不铺链接。

### 2.5 设计权衡记录（备查）

讨论中曾考虑去掉「总览」、让「卖沽策略」直接作为总览页链接。为降低改动面并保持与 `pages[0]=总览页` 现有约定一致，**本次实施保留「总览」链接**，策略族名另作独立链接。若后续决定合并，改配置即可，不影响结构。

### 2.6 排版

英文化后导航区全部为拉丁字符，字体栈统一为 `Georgia, Arial, sans-serif`，不存在中英混排不等高问题，无需单独修正。正文仍为中文且不在本次范围，其字体栈与排版保持现状。

### 2.7 浏览器标签名（`<title>`）英文化

各页面 `<title>` 改英文。**只改 title 文本，不动正文 h1/章节/说明文字**（正文保持中文）。映射如下：

| 生成脚本 | 页面 | 英文 title |
|---|---|---|
| `generate_home.py` | report.html | `ETF Options Research · Short Put` |
| `generate_report.py` | report_shortput.html | `Short Put · Multi-Symbol Overview` |
| `generate_report.py` | report_{symbol}.html | `{symbol} · Short Put Backtest` |
| `generate_report.py` | 价格-仓位曲线（内联图） | `{symbol} · Price–Position Floor` |
| `generate_shortput_scan.py` | report_method.html | `Short Put · Methodology` |
| `generate_alpha_report.py` | report_alpha.html | `Short Put · Controlled Comparison` |
| `generate_strangle_report.py` | report_strangle.html | `Short Strangle · Multi-Symbol Overview` |
| `generate_strangle_report.py` | report_strangle_{symbol}.html | `{symbol} · Short Strangle Backtest` |
| `generate_strangle_report.py` | report_strangle_scan.html | `Short Strangle · Robustness Scan` |
| `generate_multileg_report.py` | report_multileg.html | `Multi-Strategy Backtest · Comparison` |
| `generate_style_samples.py` | 风格样例 | `Style Samples · {name}` |

注：卖宽跨页面当前暂隐（不生成），其 title 映射留待恢复时一并改；`{symbol}` 为标的代码占位。

## 三、配置结构改造

文件：`config/shared/report_categories.yaml`（唯一真相源）。从两层改三层：

```yaml
home:
  key: home
  label: HOME
  file: report.html

# 新增：资产类别分组（label 全英文，key 保持英文语义不变）
groups:
  - key: options
    label: ETF Options
    order: 10
    families:
      - key: shortput
        label: Short Put
        pages:
          - {key: shortput_overview, label: Overview, file: report_shortput.html}
          - {key: shortput_510050, label: "510050", file: report_510050.html}
          - {key: shortput_510300, label: "510300", file: report_510300.html}
          - {key: shortput_510500, label: "510500", file: report_510500.html}
          - {key: shortput_159915, label: "159915", file: report_159915.html}
          - {key: shortput_588000, label: "588000", file: report_588000.html}
          - {key: fit, label: Method, file: report_method.html}
          - {key: alpha, label: Alpha, file: report_alpha.html}
      # 卖宽跨暂隐：保留注释，恢复时取消注释即可
      # - key: strangle
      #   label: Short Strangle
      #   pages: [...]

  - key: etf_fund
    label: ETF Funds
    order: 20
    disabled: true          # 无页面时整块置灰、不可点
    placeholder: Planned
    families: []            # 有真实页面后填入，并去掉 disabled
```

要点：
- `groups` 为顶层，`families` 为中层，`pages` 为叶子；key 全表唯一。
- `disabled: true` + `placeholder` 用于"只有标签、无链接"的占位块。
- 标的清单顺序按代码升序（510050/510300/510500/159915），与 `config/options/strategy_registry.yaml` 一致。
- 卖宽跨恢复方法不变：取消注释 + 恢复 `pages.yml`/`ci.yml` 的 `generate_strangle_report.py` 步骤。

## 四、导航生成逻辑改动

文件：`scripts/shared/nav.py`（唯一真相源，勿在别处复制导航逻辑）。

1. `load_categories()` → 改为 `load_groups()`：加载 `groups`，校验 group/family/page 三级 key 唯一。保留旧函数一次性兼容或同步移除（视调用点清理）。
2. `build_nav(active, ...)`：从两层改为三层渲染。
   - 定位当前页：`active` 匹配 page key/label，反查所属 family 与 group；匹配不到仍报错（保持现有严格校验）。
   - 报头：HOME 移入右侧，输出 `<div class="mast">…<div class="home-link">HOME</div></div>`；HOME 的 active 状态随 `active` 判断。
   - 导航区：每个 group 一块：`<div class="nav-group"><div class="nav-group-label">…</div><div class="nav-families">…</div></div>`。
   - 每个 family 一行：族名链接（指向 `pages[0].file`）+ 分隔线 + 各 page 链接。
   - `disabled` group：整块加灰色 class，族名与占位文字不包 `<a>`。
3. NAV_CSS：删去下拉相关样式（`.nav-dropdown`/`.nav-sub`/`.caret` 及触屏开合 JS），新增 `.nav-group`/`.nav-group-label`/`.nav-families`/`.nav-family`/`.nav-page`/`.home-link` 样式；导航区字体栈改 `Georgia, Arial, sans-serif`（全英文，无需 2.6 的数字对齐补丁）。
4. 保留移动端兜底：`overflow-x:hidden`、`flex-wrap`、`@media` 断点。
5. 报头 HOME：`build_nav` 输出的 `.mast` 右侧加 `.home-link`（HOME 链接到 `home.file`）；HOME 不再进入导航行。报头结构与样式在 `nav.py` 内统一维护，勿在各生成脚本里另写。

## 五、生成脚本调整

全部脚本继续从 `generate_report.py` 导入 `build_nav`/`NAV_CSS`，调用签名不变（`build_nav(active)`），无逐脚本改动，除非以下情况：

- `scripts/web/generate_home.py`：确认首页 `home` 的 active 定位仍生效；若首页内容要改版为门户，另行设计（本次不改内容，只改导航）。
- `scripts/web/generate_report.py`：`build_nav` 包装函数签名保持，内部转调新三层实现。
- **title 英文化**（按 2.7 映射）：涉及 `generate_home.py`、`generate_report.py`（3 处 title）、`generate_shortput_scan.py`、`generate_strangle_report.py`（3 处，暂隐可一并改或留待恢复）、`generate_multileg_report.py`、`generate_style_samples.py`。这些脚本各自硬编码了中文 title，需逐处替换；只改 title 字符串，不动同文件内的 h1/章节文案。
- CI（`.github/workflows/pages.yml`）：生成步骤不变；**510050 已入库 JSON，无需改数据链**。

实施后需重生成全部 HTML：
```
python scripts/web/generate_report.py
python scripts/web/generate_shortput_scan.py
python scripts/web/generate_home.py
```

## 六、测试调整

`tests/options/test_report_categories.py`：
- `test_categories_structure` → 改校验三级结构与三级 key 唯一。
- `test_categories_sorted_by_order` → 改为校验 group 按 order 排序。
- `test_nav_active_highlight` → 增加 group/family 定位断言。
- `test_single_category_flat_multi_category_dropdown` → 废弃（新设计无平铺/下拉分支），改测：多族多行使结构正确、disabled 块不产生可点链接、510050 出现在卖沽行。

新增：`tests/options/test_nav_three_levels.py`（可选）断言渲染结果含预期类名与链接数。

## 七、实施步骤

1. 改 `config/shared/report_categories.yaml` 为三层结构，label 全英文。
2. 改 `scripts/shared/nav.py`（配置加载 + build_nav 三层渲染 + NAV_CSS + 报头 HOME）。
3. 按 2.7 映射改各生成脚本的 `<title>` 为英文（正文不动）。
4. 改测试，跑 `pytest -m "not realdata"`。
5. 重生成 HTML，逐页核对：类别块/族行/当前页高亮、510050 在位、ETF Funds 置灰 Planned、**浏览器标签为英文**。
6. 本地确认后 commit；推送另行等明确指令。

## 八、风险与边界

- 改动集中在共享导航模块，影响**所有页面**——改完必须逐页核对，不可只测首页。
- `report_510050.html` 为期权窗口产物（不入库），已存在；导航接入前确认其与其余详情页版式一致。
- ETF 基金页面未生成前，`disabled` 块只作占位；切记不可铺空链接。
- 本设计不改变报告内容、数据口径与回测结果，属纯展示层改造。
