# ETF 期权历史数据说明

本目录保存从 **Tushare Pro 官方 REST API** 下载的 ETF 标的与期权历史日线数据。令牌 `TUSHARE_TOKEN` 不会保存到任何文件中。

## 目录结构

```text
data/
├─ README.md
├─ data_audit.json
├─ _exchange_cache/          # 按交易所拉取的全量期权日线缓存
├─ 510050/  510300/  510500/  588000/  588080/
├─ 159901/  159915/  159919/  159922/
│  ├─ etf_daily.csv
│  ├─ option_contracts.csv
│  ├─ option_daily.csv
│  └─ metadata.json
└─ 159915/ 下另有两个辅助期权链文件（见后文）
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
| 159901 | 960 | 1,818 | 909 | 909 | 122,210 | 0 | 0 |
| 159915 | 1,679 | 2,070 | 1,035 | 1,035 | 135,256 | 0 | 0 |
| 159919 | 1,680 | 2,936 | 1,468 | 1,468 | 204,764 | 0 | 78 |
| 159922 | 1,015 | 1,836 | 918 | 918 | 122,652 | 0 | 0 |
| 510050 | 2,867 | 5,114 | 2,557 | 2,557 | 364,808 | 0 | 0 |
| 510300 | 3,525 | 2,998 | 1,499 | 1,499 | 201,560 | 0 | 0 |
| 510500 | 1,680 | 1,868 | 934 | 934 | 122,850 | 0 | 0 |
| 588000 | 845 | 1,452 | 726 | 726 | 96,558 | 0 | 0 |
| 588080 | 845 | 1,516 | 758 | 758 | 99,274 | 0 | 0 |

全部 9 个标的均已覆盖至 **2026-11-27**。510300 的 ETF 日线额外补到 ETF 上市日 2012-05-28；期权日线从各自期权实际上市日起。重叠校对零差异。

159919 的 78 行"缺失"是两个深度虚值合约（`90005271.SZ`/`90005272.SZ`）在挂牌期内除首两日外全程无成交所致：Tushare 不返回无行情的交易日，审计按"挂牌期每日都应有记录"的口径将其计为缺失。已核对这两个合约全区间仅有 2 条行情记录（收盘价 NaN、成交量与持仓量均为 0），属口径内例外，非数据遗漏。

该结论只说明 Tushare 返回的合约/日线覆盖完整，不替代对单个价格字段流动性或有效性的判断；远虚值合约可能成交量为零或收盘价缺失。

## 取数与补数脚本

- `scripts/options/fetch_all_etf_options.py`：一次拉取全部 9 个 ETF 期权标的。按交易所拉全量期权日线并缓存到 `data/_exchange_cache/`，按 `opt_code` 拆分给各标的；合约表按 `opt_code` 逐个拉取（`opt_basic` 按 exchange 拉有行数上限，会漏掉早期合约）；ETF 日线按标的拉取，510300 补到 ETF 上市日。

```bash
python scripts/options/fetch_all_etf_options.py --end 20261127
```

- `scripts/options/fetch_incremental.py`：对已有标的做增量补充，重叠 N 天校对。
- `scripts/options/fetch_data.py`：单标的全量重建（会覆盖原文件）。

审计用 `python scripts/options/audit_data.py --symbols ...`；不带 `--symbols` 时只审计配置中的标的。令牌只从 `TUSHARE_TOKEN` 环境变量读取，不写入任何文件。

完整的增量补全、新增标的与重建流程见 `docs/options/data_maintenance.md`。
