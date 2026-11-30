# 数据字典与口径

原始文件说明以 `data/README.md` 为准，本文件补充工程使用时的口径。

## 数据源

Tushare Pro 官方 REST API，接口为 `fund_daily`（ETF 日线）、`opt_basic`（合约主表）、`opt_daily`（期权日线）。令牌只从环境变量读取，不入库。

## 日期格式

| 表 | 字段 | 原始格式 | 加载后 |
| --- | --- | --- | --- |
| etf_daily.csv | date | YYYY-MM-DD | datetime64 |
| option_contracts.csv | maturity_date / list_date / delist_date | YYYYMMDD | datetime64 |
| option_daily.csv | trade_date | YYYYMMDD | datetime64 |

CSV 带 UTF-8 BOM，读取时用 `utf-8-sig`；原始文件被 `.gitattributes` 标记为二进制级保留，避免因换行或编码转换导致哈希漂移。

## 价格与单位

- 期权日线主键：`ts_code + trade_date`；合约主表主键：`ts_code`。
- 合约乘数取 `opt_multiplier`（如 10000），组合收益按此计算。
- 定价默认使用结算价 `settle`；收盘价为空时保持 NaN，不填零。
- `amount` 在 ETF 日线为千元、期权日线为万元，仅作展示，不参与定价。

## 完整性口径

按 `list_date <= trade_date <= delist_date` 的有效合约日历核对，报告见 `data/data_audit.json`。审计只说明返回覆盖完整，不代表远虚值合约的成交价有效；流动性过滤阈值由 `config/options/default.yaml` 控制。

## 数据缺口处理

- 无风险利率、分红率不在原始数据内，默认为空；此时 IV 与 Greeks 不计算，指标留空。
- 若需使用，须在研究发现中记录来源与取值，不得用估计值悄悄填充。
