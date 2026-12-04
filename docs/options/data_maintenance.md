# 数据维护手册

本工程的数据来自 Tushare Pro 官方 REST API。本文说明如何准备本地环境、增量补全数据、新增标的、审计完整性。
令牌只从环境变量 `TUSHARE_TOKEN` 读取，不写入任何文件、日志或提交信息。

## 〇、本地环境与分析 CLI

```bash
uv sync --locked --all-extras --dev   # 按 uv.lock 装到 Python 3.15 环境（.venv）
export TUSHARE_TOKEN="你的令牌"
```

项目已统一到 Python 3.15 + uv：`.venv` 由 uv 管理，`uv.lock` 锁定精确版本；
运行脚本一律用 `uv run python ...`（或激活 `.venv` 后直接 `python`），不要用全局 Python。

完成下方数据补全后，可用引擎 CLI 做单日分析：

```bash
uv run optionlab validate                       # 校验 data/ 下原始数据的主键与覆盖
uv run optionlab chain --symbol 159915 --date 20260924   # 构建某日期权链
uv run optionlab run --symbol 159915 --date 20260924     # 跑通分析并导出产物
uv run optionlab backtest --help                         # 卖沽移仓回测
```

**本地验证顺序**：先重建报告页、再跑测试——

```bash
python scripts/web/build_all.py    # 从入库 JSON 生成全部 HTML（HTML 不入库）
pytest -m "not realdata"           # 部分测试读生成的 HTML，顺序不能颠倒
```

CI 中顺序由 `.github/workflows/ci.yml` 保证（Generate → Test）。报告页的生成清单由 `config/shared/report_categories.yaml` 的 `builders` 段统一维护，CI 与 Pages 共用。

`run` 默认不计算 IV 与 Greeks：无风险利率与分红率在 `config/options/default.yaml` 中默认为空，缺数据时指标留空，不用估计值填充。若已取得可信的利率与分红数据，可通过配置或命令行显式提供。

## 一、日常增量补全（最常见）

行情每天更新后，把所有标的补到最新交易日：

```bash
python scripts/options/fetch_all_etf_options.py --end 20261127
```

脚本行为：

1. 读 `config/options/etf_universe.yaml` 的标的清单。
2. 按 `opt_code` 拉各标的合约表（全量，因 `opt_basic` 按交易所拉有行数上限会漏早期合约）。
3. 期权日线按交易所拉，**从缓存末日增量**，缓存文件为 `data/_exchange_cache/{SSE|SZSE}_opt_daily.csv`；已覆盖的日期直接跳过，不重复请求。
4. ETF 日线按标的从现有末日增量。
5. 合并去重并做重叠校对，输出每个标的的行数与差异。

补完后审计：

```bash
python scripts/options/audit_data.py --symbols 510050 510300 510500 588000 588080 159901 159915 159919 159922
```

审计输出 `data/data_audit.json`，重点看 `duplicate_option_keys`（应为 0）、`unknown_contract_rows`（应为 0）、`missing_active_contract_day_rows`（历史原因的例外见 `data/README.md`）。

## 二、只补部分标的

```bash
python scripts/options/fetch_all_etf_options.py --end 20261127 --symbols 510300 588000
```

## 三、新增标的

第一步：在 `config/options/etf_universe.yaml` 的 `universe` 列表追加一项，例如：

```yaml
- symbol: "510310"
  etf_code: "510310.SH"
  exchange: "SSE"
  opt_code: "OP510310.SH"
  opt_start: "20200615"   # 该标的期权实际挂牌日
  etf_start: "20200615"   # ETF 日线起始日；如需更早可填 ETF 上市日
```

`symbol` 六位代码、`exchange` 为 `SSE`/`SZSE`、`opt_code` 为 `OP` 开头。字段含义见配置文件注释。

第二步：首次建库用 `--full`（强制从 `etf_start` 全量拉 ETF 日线）：

```bash
python scripts/options/fetch_all_etf_options.py --end 20261127 --symbols 510310 --full
```

第三步：把新标的加入 `config/options/default.yaml` 的 `underlyings`（这样不带 `--symbols` 的审计会包含它），并重跑审计。

注意：如果新标的的交易所缓存起点晚于它的 `opt_start`，脚本会报错提示删除对应缓存文件后重跑——这是为了确保早期数据不被遗漏。

## 四、强制全量重建

当怀疑历史数据有问题、需要从头拉取时：

```bash
# 1. 删除交易所缓存（强制重拉全量期权日线）
rm data/_exchange_cache/SSE_opt_daily.csv   # 或 SZSE
# 2. 带 --full 重跑
python scripts/options/fetch_all_etf_options.py --end 20261127 --symbols 510300 --full
# 3. 重建期权回测缓存（必须，否则回测走全表扫描慢约 15 倍）
python scripts/options/preprocess_option_data.py --symbols 510300 --force
```

重建会覆盖对应标的的三张表；操作前建议先备份 `data/{symbol}/` 目录。

## 五、脚本定位

| 脚本 | 用途 | 状态 |
| --- | --- | --- |
| `scripts/options/fetch_all_etf_options.py` | 唯一主入口：配置化、增量缓存、支持新增标的 | 维护中 |
| `scripts/options/audit_data.py` | 完整性审计，支持 `--symbols` 覆盖标的 | 维护中 |
| `scripts/options/fetch_incremental.py` | 旧版增量补数（重叠校对） | 兼容保留，优先用主入口 |
| `scripts/options/fetch_data.py` | 旧版单标的全量重建 | 兼容保留，优先用主入口 |
| `scripts/options/preprocess_option_data.py` | 生成回测预处理缓存 `derived/put_prepared_{symbol}.parquet` | 维护中，回测前必跑 |

## 六、已知接口陷阱

1. **`opt_daily` 不支持 `opt_code` 参数**：传了会被静默忽略，返回全市场数据。正确做法是 `exchange` + 日期分段，再按合约白名单过滤。
2. **`opt_basic` 按 `exchange` 拉有行数上限**（约 12000 行），会漏掉早期合约。必须按 `opt_code` 逐个标的拉。
3. **单次行数上限**：`opt_daily` 15000 行、`fund_daily` 5000 行，所以按日期分段。
4. **积分不按量扣减**：Tushare 积分是权限门槛（一年有效、不消耗），限制的是单次行数和调用频次，不是总量。详见 Tushare 官方文档。
5. **深度虚值合约无行情**：Tushare 不返回无成交的交易日，审计的"合约挂牌期内每日应有记录"口径会把这些计为缺失，属预期内例外（见 `data/README.md`）。

## 七、备份

原始数据文件（CSV）不入库。重大补数或重建前，手动备份：

```bash
cp -r data/510300 /path/to/backup/
```

令牌绝不写入备份或任何文件。
