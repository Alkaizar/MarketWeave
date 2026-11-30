# ETF 现货策略测试

测试放这里，命名 `test_etf_<strategy>.py`。

与期权测试一样，全部用合成数据，不读 `data/` 原始 CSV（避免 CI 的 `-m "not realdata"` 挂掉）。
