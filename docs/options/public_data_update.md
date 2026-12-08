# 公开源行情数据与每日自动更新

## 目标与边界

在不使用 Tushare 令牌的前提下，由 GitHub Actions 每交易日从公开源抓取行情，
**自行累积成独立数据源** `data/github_feed/`，并测算首页的开仓建议。
本地 Tushare 数据与 GitHub 数据源完全隔离，无需本地推送。

## 实测验证（2026-11-27，与本地 Tushare 数据重叠比对）

下表为当时的四标的实测记录（588000 于 2026-12-01 才建立 feed，未参与本次比对）：

| 字段 | 来源 | 验证结果 |
|---|---|---|
| ETF 日线 close | 新浪 `quotes.sina.cn` 前复权 K 线 | 四标的重叠 30 天，**0 误差** |
| 期权 close | 新浪 `hq.sinajs.cn` `CON_OP_` 快照 | 38/64/78 个合约匹配，**0 误差** |
| 期权 vol / amount | 同上（amount 元 → 千元，÷1000） | 匹配合约 **0 误差** |
| 期权 pre_settle | 同上字段[44] | 匹配合约 **0 误差**，等于前一日 settle |
| 期权 settle（当日） | 无公开源 | 留空，靠 T+1 快照的 pre_settle 反推（实测 100% 准确） |
| 期权 oi（持仓量） | 新浪快照 | 与 Tushare 口径不同（510300 差 22452），**不覆盖**，仅参考 |

取数方法参考 Gitee `Ursae/etf-option-daily`，但未复用其代码——该库面向当日看板，不产出历史日线。

### 新浪 `CON_OP_` 快照字段映射（51 字段）

| 入库列 | 字段索引 | 处理 |
|---|---|---|
| close | [2] 最新价 | 直接取值 |
| vol | [41] 成交量 | 直接取值 |
| amount | [42] 成交额（元） | ÷1000 转千元 |
| pre_settle | [44] 昨结算价 | 直接取值；即 T-1 日 settle |
| settle | — | 留空（T+1 反推） |
| oi | [5] 持仓量 | 不同源口径，仅参考 |

## GitHub Actions 定时任务

配置：`.github/workflows/daily_update.yml`

**运行时间**：UTC 18:18 每天（北京时间次日 02:18），并支持手动触发。历史补数独立于快照，
仅补当天之前的 ETF 日线，先提交结果。北京时间 00:00–08:45 前，如果前一自然日为周一至
周五且 ETF 日线最新日期为该日，尝试抓取前一日快照（包括周六凌晨抓周五数据）；
08:45–15:00 只补历史；15:00 后仅在 ETF 日线含当天时尝试当日快照。
无法确认日期时会告警并跳过建议更新。快照必须通过 ETF 与期权日期、收盘时间及合约完整性
校验，不能将盘中或不同日期的行情混用。期权收盘校验要求每个标的至少一个合约的快照时间
达到 15:00；不活跃合约的时间可能更早，因此此校验不能证明每个合约都在收盘时更新。

```
backfill_public_history.py → 补历史缺口并独立提交，失败时仍尝试后续快照
select_daily_snapshot.py → 判断时间和 ETF 最新日期，决定是否更新快照
fetch_public_daily.py   →  抓当日快照到临时目录 data/_public_snapshot/（不入库）
merge_public_daily.py   →  当日增量入库 data/github_feed/（幂等，约 23KB/日）
sync_option_contracts.py → 同步快照中新增的合约元数据
generate_advice.py      →  测算新开仓建议张数，写 advice.json（入库）
校验                    →  无有效标的则中止
commit + push           →  无变化跳过；有变化则触发 pages.yml 重建发布首页
```

**手动验证**：2026-11-29 首次 `workflow_dispatch` 运行，9 步全部 success，
并成功提交 `chore: 更新当前持仓建议`。

数据无变化时跳过提交；GitHub 定时调度可能延迟，因此按实际运行时间判断分支。
任务若按时在 02:18 运行，会尝试保存前一日的收盘快照；周末和假期没有前一日行情时跳过。

## 存储位置与内容

全部在 GitHub 仓库，不需要本地推送：

| 路径 | 内容 | 初始体积 | 增长 |
|---|---|---|---|
| `data/github_feed/{sym}/option_daily.csv` | 期权逐合约日行情 | 0.9–1.4M | +约 40KB/日（五标的合计） |
| `data/github_feed/{sym}/etf_daily.csv` | ETF 日线 | 12K | +1 行/日 |
| `data/github_feed/{sym}/option_contracts.csv` | 合约静态信息（行权价/到期日/乘数） | 0.3–0.5M | 基本不变 |
| `outputs/backtest/advice.json` | 当前开仓建议 | 5K | 每日覆盖 |

**合约元数据来源**：初始基线来自本地 Tushare（已入库）；**新上市合约由每日流程自动同步**——`sync_option_contracts.py` 从交易所 API + 新浪快照元数据补齐（沪市上交所挂牌接口、深市新浪快照），元数据缺失时告警。该文件是 `generate_advice.py` 选 ATM 合约的必需输入；新标的首次接入仍需先补基线才能进建议链。

- **初始基线**：近 90 天数据（一次性从本地 Tushare 导入，已随首次 commit 入库）。
- **只存增量**：按 `ts_code + trade_date` 去重，重复运行不产生重复行；一年约 5.7MB。
- **合约静态信息**：初始基线由 Tushare 导入；新月份合约上市由每日 `sync_option_contracts.py` 自动补齐（交易所挂牌接口 + 新浪快照元数据），无需手动更新。`init_from_bootstrap` 仅用于本地重建兜底。
- **漏跑缺口自检**：ETF 从近 30 根 K 线补齐；期权整日缺失和根据相邻交易日推断的缺行会告警，不自动从东财补期权，不伪造数据。推断无法发现所有缺口，30 根 K 线范围外的缺口无法自动发现，需人工核对。
- **换行符**：`data/github_feed/**/*.csv` 在 `.gitattributes` 强制 `eol=lf`，
  避免 Windows 本地 CRLF 与 Actions LF 冲突导致全文件 diff。

## 本地运行

```bash
python scripts/options/backfill_public_history.py          # 独立补历史行情
python scripts/options/fetch_public_daily.py              # 抓最新交易日快照
python scripts/options/fetch_public_daily.py --date 20261127   # 抓指定日
python scripts/options/fetch_public_daily.py --verify-only     # 只验证不落盘
python scripts/options/merge_public_daily.py              # 增量入库（幂等）
python scripts/options/generate_advice.py                 # 生成开仓建议
```

`fetch` 的验证源优先读仓库内 `data/github_feed/`（与 Actions 一致），
回退到本地 `data/_exchange_cache/`（仅本地有 Tushare 原始数据时）。

### 时序

- 当日快照给出：**当日 close/vol** + **前一日 settle**（`pre_settle` 字段）
- 所以当日 settle 要等下一交易日快照——T+1 回填是设计使然
- `merge_public_daily.py` 自动回填前一日空 settle，保证口径完整

## 首页「当前开仓建议」口径

首页卡片展示的是**按当前点位测算的新开仓建议张数**，不是回测末日的真实持仓。
用户可见文案只说「建议多少张」，不使用口径术语。

- **方案**：`report_data.json` 的 primary（已定稿主方案）
- **权益**：该方案回测末日权益（固定回测基准，非实时资金）
- **策略比例**：`resolve_floor(spot, floor_cfg)`，与回测同源；`floor_cfg` 由注册表 primary 参数构造，含 band/formula 两种模式（当前五标的均为 formula，如 510300 的 ref=4.004、λ=1.6、510050 的 ref=2.716）。见 `scripts/options/generate_advice.py`。页面三处（行情卡/明细卡/对照表）均取 advice 的 `floor_ratio` 真值，不从展示曲线采样点反查。
- **ATM 认沽**：feed 的 `option_contracts.csv` 中最近到期月、|K−spot| 最小的认沽合约
- **保证金/张**：`Contract.collateral_per_contract`（上交所公式 + margin_buffer），与回测同源
- **建议张数**：`min(int(equity × floor_ratio ÷ collateral), 80%权益可担保张数)`
- **权利金**：`每张权利金 × 建议张数`

## 边界与校准

- **不自动移仓**：卡片是"若现在新开仓应卖几张"的静态测算；真实持仓是历史移仓累积的结果。
- **过期保护**：快照日期超过持仓合约到期日时标记需重跑回测，不拿过期基准给建议。
- **本地 Tushare 校准**：可比对 `data/github_feed/` 与本地 `data/{sym}/option_daily.csv`，
  差异超阈值时以 Tushare 为准修正 feed。
- **已知限制**：新浪只保留近 30 根 ETF K 线；期权仅抓最近两个未到期月份，不含后续季月。
  近月由合约主表实际到期日确定（到期日仍包含该月）；缺少或冲突时中止，需先更新主表。
  接口偶发 403 时脚本重试 3 次，失败则该日不产出；持仓量口径差异未解决，回测仍用 Tushare 的 oi。
