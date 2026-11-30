# ETF 现货策略配置

网格/趋势策略的标的清单与参数配置放这里，与期权配置 `config/options/` 分开。

## 术语（2026-11-30 定稿，全项目 ETF 侧统一）

日常交流只说前两层："策略族 / 策略规格"。完整五层用于配置字段与 JSON key：

| 层 | 中文 | 英文 key | 含义 |
|---|---|---|---|
| 1 | 策略族 | `family` | 网格、趋势跟踪、均值回归、定投、动量轮动 |
| 2 | 策略规格 | `specification` | 族内具体做法（MA20/60、等差网格、RSI14…），替代 `variant` |
| 3 | 参数 | `configuration` | 拆 `signal_params`（信号逻辑）与 `setup`（标的/区间/资金/费用）；配置不等于逻辑 |
| 4 | 搜索 | `study` → `trial` → `candidate` | 仅调参时用；trial 是一个参数组合，candidate 是其回测产物；单次回测叫 `backtest` |
| 5 | 注册表 | `registry` | 保留方案 `promoted` 登记处，trial/candidate 不手工建 |

注意：`trial` 不等于"一次回测"，`Pruned`（剪枝早停）是独立终态、不等于 `Failed`——
否则污染试验次数 N、影响 DSR 多重检验校正。出处：Fintela Core concepts、Zipline API、
QuantConnect LEAN 官方文档（一级）；Fama-French/Carhart/DSR-PBO（学术一级）。
