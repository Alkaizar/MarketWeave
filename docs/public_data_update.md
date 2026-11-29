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

## GitHub Actions 定时任务（持仓建议自动更新）

`.github/workflows/daily_update.yml` 每交易日 16:30（北京时间）运行：

```
fetch_public_daily.py  →  generate_advice.py  →  校验  →  commit advice.json
                                                          ↓
                                              pages.yml 自动重建并发布首页
```

- **不接触 Tushare 令牌**：全程公开源。
- **原始数据不入库**：快照用完即弃；只提交 `advice.json`（几 KB/日）。
- **基线数据**：`data_bootstrap/`（约 4.8 MB）入库，每个标的保留最近 90 天 option_daily + 全部 option_contracts + 90 天 ETF 日线。用途：
  1. 抓取时的重叠验证源（`close/vol/pre_settle` 必须 0 误差，否则接口字段可能变了）
  2. 将来需要重跑回测/重新选参时，Actions 里有基础数据
- **持仓来源**：`report_data.json` 末笔交易（全样本回测的末日实际持仓），与报告结论同源。
- **过期保护**：若快照日期超过持仓合约到期日，建议标记为「需重跑回测」并跳过估值，不拿过期持仓给建议。
- **移仓提示**：到期前 5 天起提示；但定时任务**不会自动移仓**——移仓后需重跑全样本回测更新 `report_data.json` 基线。

### 本地模拟验证（2026-11-29）

完整跑通：清理快照 → fetch（三标的重叠验证 close/vol 0 误差）→ advice（三标的均成功估值）→ 校验 → 生成首页。
