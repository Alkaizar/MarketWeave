# ETF 期权历史数据说明

本目录保存从 **Tushare Pro 官方 REST API** 下载的 ETF 标的与期权历史日线数据。令牌 `TUSHARE_TOKEN` 不会保存到任何文件中。

## 目录结构

```text
data/
├─ README.md
├─ data_audit.json
├─ 510300/
│  ├─ etf_daily.csv
│  ├─ option_contracts.csv
│  ├─ option_daily.csv
│  └─ metadata.json
├─ 510500/
│  ├─ etf_daily.csv
│  ├─ option_contracts.csv
│  ├─ option_daily.csv
│  └─ metadata.json
└─ 159915/
   ├─ etf_daily.csv
   ├─ option_contracts.csv
   ├─ option_daily.csv
   ├─ option_chain_20260924.csv
   ├─ option_chain_paired_20260924.csv
   └─ metadata.json
```

## 数据源与下载接口

| 数据 | Tushare Pro 接口 | 用途 |
| --- | --- | --- |
| ETF 日线 | `fund_daily` | 标的 ETF 每日 OHLCV 行情 |
| 期权合约主表 | `opt_basic` | 识别标的、认购/认沽、行权价、到期日、挂牌与摘牌日期 |
| 期权日线 | `opt_daily` | 每份期权合约每日 OHLC、结算、成交和持仓数据 |

下载时先取得全部合约主表，再按 ETF 对应的 `opt_code` 过滤（`opt_basic` 支持该参数）。

注意：`opt_daily` **不支持** `opt_code` 参数（传了会被静默忽略，返回全市场数据）。取期权日线须用 `exchange` 参数按交易所分段拉取，再按 `opt_basic` 得到的合约代码白名单过滤；单次上限 15000 行，长区间按日期切分。

- `510300`：ETF 代码 `510300.SH`，期权市场 `SSE`，期权标的代码 `OP510300.SH`。
- `510500`：ETF 代码 `510500.SH`，期权市场 `SSE`，期权标的代码 `OP510500.SH`。
- `159915`：ETF 代码 `159915.SZ`，期权市场 `SZSE`，期权标的代码 `OP159915.SZ`。

## 每个 ETF 目录中的文件

### `etf_daily.csv`

标的 ETF 的日线行情，按日期升序保存。

| 字段 | 含义 |
| --- | --- |
| `ts_code` | Tushare ETF 代码 |
| `date` | 交易日期，ISO 格式 `YYYY-MM-DD` |
| `open`, `high`, `low`, `close` | 开、高、低、收盘价 |
| `pre_close` | 前收盘价 |
| `change`, `pct_chg` | 涨跌额、涨跌幅 |
| `vol`, `amount` | 成交量（手）、成交额（千元，遵循 Tushare `fund_daily` 口径） |
| `symbol` | 本地 ETF 代码：`510300`、`510500` 或 `159915` |

### `option_contracts.csv`

期权合约主数据；每行是一份期权合约，不是每日行情。它用于区分不同行权价、到期月以及认购/认沽。

| 字段 | 含义 |
| --- | --- |
| `ts_code` | Tushare 期权合约唯一代码；与 `option_daily.csv` 的 `ts_code` 关联 |
| `symbol` | 交易所交易代码 |
| `exchange` | 交易所：`SSE` 或 `SZSE` |
| `name` | 合约简称 |
| `opt_code` | 标的期权代码；用于识别对应 ETF |
| `call_put` | 期权方向：`C` = 认购，`P` = 认沽 |
| `exercise_price` | 行权价；以该合约在主表中的调整后口径为准 |
| `exercise_type` | 行权方式 |
| `opt_multiplier`, `per_unit` | 合约单位/乘数 |
| `maturity_date` | 到期日 |
| `list_date`, `delist_date` | 上市首日、最后交易日 |
| `list_price` | 挂牌基准价 |
| `s_month`, `last_edate`, `last_ddate` | 结算月、最后行权日、最后交割日 |
| `quote_unit`, `min_price_chg` | 报价单位、最小价格变动 |

### `option_daily.csv`

期权合约的日线行情。主键是 **`ts_code + trade_date`**；需通过 `ts_code` 与 `option_contracts.csv` 关联，才能得到对应的认购/认沽、行权价与到期日。

| 字段 | 含义 |
| --- | --- |
| `ts_code` | 期权合约代码 |
| `trade_date` | 交易日期，格式 `YYYYMMDD` |
| `exchange` | 交易所 |
| `pre_settle`, `pre_close` | 前结算价、前收盘价 |
| `open`, `high`, `low`, `close` | 开、高、低、收盘价 |
| `settle` | 结算价 |
| `vol` | 成交量（手） |
| `amount` | 成交金额（万元，遵循 Tushare `opt_daily` 口径） |
| `oi` | 持仓量（手） |

### `metadata.json`

单个 ETF 下载的可审计元数据，包括数据源、下载时间、ETF/交易所/期权标的代码、请求日期范围、各数据表行数和实际接口名称。

## 辅助期权链文件

当前仅为 `159915` 的 2026-09-24 横截面生成：

- `option_chain_20260924.csv`：108 条逐合约横截面记录，保留合约代码、合约方向、行权价、到期日与当日行情。
- `option_chain_paired_20260924.csv`：将同一到期日、同一行权价的认购和认沽并排，便于检查期权链。`认购_close`/`认沽_close`、`认购_vol`/`认沽_vol`、`认购_oi`/`认沽_oi` 分别表示收盘价、成交量和持仓量。空的收盘价表示当日无有效 `close`，不是零价格。

## 本次完整性审计

审计报告：`data_audit.json`。

审计规则：对于每个 ETF 日线交易日，计算 `option_contracts.csv` 中满足 `list_date <= trade_date <= delist_date` 的全部有效合约数，并与 `option_daily.csv` 中当日实际合约记录数比较。同时检查重复主键与日线合约是否均存在于合约主表。

| 标的 | ETF 日线行数 | 合约数 | 认购 | 认沽 | 期权日线行数 | 重复主键 | 有效合约日缺失 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 510300 | 1,680 | 2,998 | 1,499 | 1,499 | 201,560 | 0 | 0 |
| 510500 | 1,015 | 1,868 | 934 | 934 | 122,850 | 0 | 0 |
| 159915 | 1,015 | 2,070 | 1,035 | 1,035 | 135,256 | 0 | 0 |

三个标的均已补充至 **2026-11-27**（补数前末日为 2026-09-24 / 09-24 / 09-28）。补数采用重叠 30 天校对，重叠区数据零差异；对接口偶发限流导致拉取失败的合约做了二次补漏，最终审计无缺失。

因此，按“合约挂牌日至最后交易日、对应 ETF 交易日”的口径，本次下载的期权日线数据是完整的。该结论只说明 Tushare 返回的合约/日线覆盖完整，不替代对单个价格字段流动性或有效性的判断；远虚值合约可能成交量为零或收盘价缺失。

## 增量补充脚本

全量重建用 `scripts/fetch_data.py`（会覆盖原文件）；增量补数用 `scripts/fetch_incremental.py`：

```bash
python scripts/fetch_incremental.py --symbols 159915 510300 510500 \
    --end 20261127 --overlap-days 30
```

脚本从各标的现有末日向前重叠 N 天拉取，合并去重（ETF 日线按 `date`、合约按 `ts_code`、期权日线按 `ts_code`+`trade_date`），并输出重叠区校对结果。期权日线按单个合约拉取、带节流与失败重试，并对末月无数据的合约自动补漏。运行后执行 `python scripts/audit_data.py` 复核完整性。令牌只从 `TUSHARE_TOKEN` 环境变量读取，不写入任何文件。
