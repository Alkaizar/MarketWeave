# 公开源日度数据补全方案

## 目标与边界

在不使用 Tushare 令牌的前提下，每个交易日从公开源抓取增量数据，供回测与持仓建议使用。设计边界：

- **Tushare 数据始终是权威源**：公开源只写入独立目录 `data/_public_snapshot/{date}/`，**不覆盖** `data/{sym}/*.csv` 与 `data/_exchange_cache/*.csv`。
- **定期校准**：用户可随时用 Tushare 重拉历史，与本方案产物逐字段比对（`validation.json` 即为此设计）。
- **诚实标注缺失**：公开源拿不到「当日结算价 settle」，`settle` 列留空；但快照的「昨结算价」可反推前一交易日 settle，实测 100% 准确。

## 实测验证结论（2026-11-27 与 Tushare 数据重叠比对）

| 字段 | 来源 | 验证结果 |
|---|---|---|
| ETF 日线 close | 新浪 `quotes.sina.cn` 前复权 K 线 | 三标的重叠 30 天，**0 误差** |
| 期权 close | 新浪 `hq.sinajs.cn` `CON_OP_` 快照 | 38/64/78 个合约匹配，**0 误差** |
| 期权 vol | 同上 | 匹配合约 **0 误差** |
| 期权 amount | 同上（元 → 千元，÷1000） | 口径对齐后一致 |
| 期权 pre_settle | 同上字段[44] | 匹配合约 **0 误差**，等于前一日 settle |
| 期权 settle（当日） | 无公开源 | **留空**，靠 T+1 快照的 pre_settle 反推 |
| 期权 oi（持仓量） | 新浪快照 | 与 Tushare 口径不同（实测 510300 差 22452），**不覆盖 Tushare**，仅参考 |

参考了 Gitee `Ursae/etf-option-daily` 的取数方法（腾讯 ETF 快照、新浪日 K、新浪期权链），但没有复用其代码——该库面向当日看板，不产出历史日线。

## 数据管线

```bash
# 抓指定交易日（默认取 ETF 快照最新日）
python scripts/fetch_public_daily.py --date 20261127

# 只验证不落盘
python scripts/fetch_public_daily.py --date 20261127 --verify-only
```

输出 `data/_public_snapshot/{date}/`：

| 文件 | 内容 | 列结构 |
|---|---|---|
| `{sym}_etf_daily.csv` | ETF 日 K（近 30 天） | 对齐 `etf_daily.csv` |
| `{sym}_option_daily.csv` | 期权逐合约快照 | 对齐 `option_daily.csv`，`settle` 列全空 |
| `{sym}_settle_prev.csv` | T-1 结算价（来自快照 pre_settle） | `ts_code, settle_date, pre_settle, _quote_date` |
| `validation.json` | 与本地重叠日逐字段差异 | 每字段 `max_abs_diff` + 匹配数 |

### 字段映射（新浪 `CON_OP_` 快照，51 字段）

| 本地列 | 新浪字段索引 | 处理 |
|---|---|---|
| close | [2] 最新价 | 直接取值 |
| vol | [41] 成交量 | 直接取值 |
| amount | [42] 成交额（元） | ÷1000 转千元 |
| pre_settle | [44] 昨结算价 | 直接取值；即 T-1 日 settle |
| settle | — | 留空（T+1 快照反推） |
| oi | [5] 持仓量 | 不同源口径，仅参考 |

## 交易日运行流程（建议）

1. **判交易日**：周末/法定节假日跳过（参考 Gitee 库 `config/holidays.json` 的思路）。
2. **抓取**：运行 `fetch_public_daily.py`，目标日为当日。
3. **验证闸门**：读 `validation.json`——若 `close` 或 `vol` 的 `max_abs_diff > 0.01`，**报警并停止更新**（说明接口字段含义可能变了）。`oi` 差异属已知，不设闸门。
4. **结算价补齐**：用当日快照的 `settle_prev.csv` 补齐 T-1 日 settle（回测成交价用）。
5. **生成建议**：按主方案模拟当前持仓（另案）。
6. **归档**：快照按日期存，不覆盖历史。

### 时序说明

- 当日快照能给出：**当日 close/vol** + **前一日 settle**
- 所以「当日 settle」要等**下一交易日快照**才能拿到——T+1 补齐是设计使然，不是缺陷
- 若需当天就要 settle，只能走交易所官方授权源或 Tushare

## 与 Tushare 校准

定期（如每周）用 Tushare 重拉最近 N 天，与本方案产物比对：

```python
# 伪代码：public_snapshot/{date}/{sym}_option_daily.csv 与 Tushare opt_daily 按 ts_code+trade_date join
# 检查 close/vol/amount/pre_settle 的 max_abs_diff；oi 差异单独记录
```

差异超过阈值时以 Tushare 为准覆盖，并把差异记入校准日志。这套机制保证公开源只做「增量便利」，不牺牲数据权威性。

## 已知限制

- 新浪 `datalen=30` 只保留近 30 天 ETF K 线——每日归档可累积，但补很久以前的历史仍需 Tushare。
- 期权合约列表只抓当月 + 下月（移仓需要）；更远月份的合约不在快照内。
- 新浪接口偶发 403/空响应——脚本带 3 次重试；失败时该日不产出，不静默跳过。
- 持仓量口径差异未解决——本方案明确不覆盖 Tushare oi，回测继续用 Tushare 的 oi。

## GitHub Actions 定时任务（独立数据源，自动积累）

`.github/workflows/daily_update.yml` 每交易日 UTC 18:18（周一至周五）运行：

```
fetch_public_daily.py   →  抓取当日快照到临时目录（不入库）
merge_public_daily.py   →  当日增量追加到 data/github_feed/（入库，约23KB/日）
generate_advice.py      →  从 report_data.json 末笔持仓 + 快照生成 advice.json（入库）
                              ↓
                     pages.yml 检测到 push → 自动重建发布首页
```

### 数据源隔离设计

- **`data/github_feed/{sym}/`** 是 GitHub 上的**独立权威数据源**，由定时任务每日自行累积，
  **不依赖本地 Tushare 推送**。本地与 GitHub 数据源完全隔离。
- **只存增量**：每日仅追加当日新行（38/64/78 期权行 + 1 ETF 行，约 23KB），
  幂等去重（`ts_code + trade_date`），重复运行不产生重复行。一年约 5.7MB，可持续。
- **基线**：仓库初始带近 90 天数据（从本地 Tushare 一次性导入，已随首次 commit 入库）。
- **合约静态信息 `option_contracts.csv`** 一并入库——公开源拿不到行权价/到期日/乘数，
  这些字段只能靠初始基线，之后不再变化（新合约上市需手动维护）。
- **settle 回填**：公开源无当日结算价；T+1 快照的 `pre_settle` 即 T 日 settle，
  `merge_public_daily.py` 自动回填前一日空值，保证回测口径完整。

### 过期保护与边界

- 快照日期超过持仓合约到期日 → 建议标记「需重跑回测」，不拿过期持仓给建议。
- 移仓提示：到期前 5 天起提示；但**定时任务不自动移仓**——移仓后需重跑全样本回测
  更新 `report_data.json` 基线（回测末笔是历史移仓累积的真实持仓，与当前新开仓建议不同）。
- 本地 Tushare 仍可定期校准：比对 `data/github_feed/` 与本地 `data/{sym}/option_daily.csv`，
  差异超阈值时以 Tushare 为准修正 feed。

### 本地模拟验证（2026-11-29）

清理快照后完整跑通：fetch（三标的验证 close/vol 0 误差）→ merge（幂等，累计行数稳定）→
advice（三标的均成功估值）→ 生成首页。89 项测试全过。

## 首页「当前开仓建议」口径

首页卡片展示的是**按当前点位测算的新开仓建议张数**，不是回测末日的真实持仓。用户可见文案只说「建议多少张」，不用口径术语（下限/上限）：

- **方案**：取 report_data.json 的 primary（已定稿主方案）
- **权益**：取该方案回测末日权益（策略运行到今天的应有资金）
- **策略比例**：`resolve_floor(spot, dynamic_floor.bands)`，与回测同源
- **ATM 认沽**：feed 的 option_contracts.csv 中最近到期月、|K−spot| 最小的认沽合约
- **保证金/张**：`Contract.collateral_per_contract`（上交所公式 + margin_buffer），与回测同源
- **建议张数**：`min(int(equity × floor_ratio ÷ collateral), 80%权益可担保张数)`
- **权利金**：`每张权利金 × 建议张数`

与回测真实持仓的区别：真实持仓是历史移仓累积的结果（张数因凑净贷记可能更多），
本卡片给的是"若现在按主方案新开仓，应卖几张"。
