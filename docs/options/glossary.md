# 期权术语对照（Glossary）

本报告与代码中统一使用内地叫法并附英文。Premium 译"权利金"，Margin 才是"保证金"，两者不可混用。

## 价内外状态 · Moneyness

| 中文 | 英文 | 缩写 |
| --- | --- | --- |
| 平值 / 价平 | At-the-Money | ATM |
| 虚值 / 价外 | Out-of-the-Money | OTM |
| 实值 / 价内 | In-the-Money | ITM |
| 价内外状态 | Moneyness | — |
| 深度虚值 | Deep Out-of-the-Money | Deep OTM |

## 价格与价值构成 · Price and Value

| 中文 | 英文 | 缩写 |
| --- | --- | --- |
| 权利金 | Premium | — |
| 内在价值 | Intrinsic Value | — |
| 时间价值 / 外在价值 | Time Value / Extrinsic Value | — |
| 时间价值衰减 | Time Decay | — |
| 剩余到期天数 | Days to Expiration | DTE |
| 行权价 | Strike Price / Exercise Price | — |
| 合约乘数 | Contract Multiplier | — |
| 标的资产 | Underlying Asset | — |
| 盈亏平衡点 | Breakeven Price | — |
| 最大盈利 / 最大亏损 | Max Profit / Max Loss | — |

## 希腊字母 · Greeks

| 中文 | 英文 | 符号 |
| --- | --- | --- |
| 德尔塔 | Delta | Δ |
| 伽马 | Gamma | Γ |
| 西塔 | Theta | Θ |
| 维加 | Vega | ν |
| 柔 | Rho | ρ |
| 隐含波动率 | Implied Volatility | IV |
| 历史波动率 / 实现波动率 | Historical / Realized Volatility | HV / RV |
| 波动率微笑 / 偏斜 | Volatility Smile / Skew | — |
| Delta 中性 | Delta Neutral | — |

卖方特征：正 Theta、负 Gamma、负 Vega。收益靠时间价值衰减（Time Decay），风险来自标的大幅波动与 IV 上升。

## 持仓与履约 · Position and Exercise

| 中文 | 英文 | 缩写 |
| --- | --- | --- |
| 卖出开仓 | Sell to Open | STO |
| 买入平仓 | Buy to Close | BTC |
| 空头持仓 / 多头持仓 | Short Position / Long Position | — |
| 行权 | Exercise | — |
| 被指派 | Assignment | — |
| 到期作废 / 归零 | Expire Worthless | — |
| 美式 / 欧式期权 | American / European Option | — |
| 实物交割 / 现金交割 | Physical Settlement / Cash Settlement | — |

## 保证金与风控 · Margin and Risk

| 中文 | 英文 | 缩写 |
| --- | --- | --- |
| 保证金 | Margin | — |
| 维持保证金 | Maintenance Margin | — |
| 追缴保证金 | Margin Call | — |
| 现金担保 | Cash-Secured | — |
| 裸卖期权 | Naked Option | — |
| 最大回撤 | Maximum Drawdown | MDD |
| 胜率 / 盈利概率 | Win Rate / Probability of Profit | POP |

## 滚仓 · Rolling

| 中文 | 英文 | 说明 |
| --- | --- | --- |
| 滚仓 / 移仓 / 转仓 | Roll / Rolling | 平掉现仓并开立新仓 |
| 向上滚仓 | Roll Up | 换更高行权价 |
| 向下滚仓 | Roll Down | 换更低行权价 |
| 向后展期 | Roll Out | 换更远到期月 |
| 向上并展期 | Roll Up and Out | 同时换更高行权价与更远到期月 |
| 净贷记滚仓 | Net Credit Roll / Roll for a Credit | 新仓权利金 > 平旧仓成本，净现金流为正 |
| 净借记滚仓 | Net Debit Roll / Roll for a Debit | 新仓权利金 < 平旧仓成本，净现金流为负 |

**三本账原则**：净贷记只是滚仓当日现金流，不是利润。必须分开记录：

1. 旧仓已实现损益（Realized P&L of the closed position）
2. 滚仓当日净现金流（Net roll cash flow）
3. 新仓独立风险（New position risk）

## 策略名称 · Strategies

| 中文 | 英文 | 缩写 |
| --- | --- | --- |
| 现金担保看跌 | Cash-Secured Put | CSP |
| 卖出看跌 | Short Put | — |
| 备兑看涨 | Covered Call | — |
| 车轮策略 | Wheel Strategy | — |
| 垂直价差 | Vertical Spread | — |
| 信用价差 | Credit Spread | — |
| 铁鹰 / 铁蝴蝶 | Iron Condor / Iron Butterfly | — |
| 卖出跨式 / 宽跨式 | Short Straddle / Short Strangle | — |
| 持仓量 | Open Interest | OI |
| 买卖价差 | Bid-Ask Spread | — |

## 多腿与回测方法 · Multi-Leg and Backtest Methods

| 中文 | 英文 | 说明 |
| --- | --- | --- |
| 腿 / 多条腿 | Leg / Multi-Leg | 一个期权仓位由一条或多条腿组成 |
| 腿权重 | Leg Weight | 该腿张数相对基准的倍数，如 P:C = 2:1 |
| 宽跨跨度 | Strangle Width | 虚值认沽与认购各自距标的价的百分比 |
| 共享资金池 | Shared Cash Pool | 多标的共用一个现金账户，按约束竞争分配担保（本工程已于 2026-11-29 移除组合模式） |
| 参数平原 | Parameter Plateau | 最优参数周围邻域表现稳定，非孤立的尖峰 |
| 孤峰 | Spike / Isolated Peak | 仅单点最优、邻域表现骤降，多为过拟合 |
| 局部扰动检验 | Local Perturbation Check | 在原型参数周围扰动，检验是否落在平原上 |
| 卡玛比率 | Calmar Ratio | 年化收益 ÷ 最大回撤绝对值 |
| 空腿市值 | Short Leg Market Value | 按结算价买回空头义务的成本，从权益扣除 |

来源：长桥证券、中银证券、Cboe 及通用行业术语表，2026-11-28 查阅。
