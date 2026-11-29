"""策略实验框架：用 monkey-patch 做对照实验，不改引擎源码。

设计意图：探索性策略想法（过滤器、替代信号等）先在临时层验证，
不进注册表、不改报告。效果超越基准后再考虑固化为正式方案。

用法：
    # 1. 写一个实验函数，接收 strategy 实例，返回是否允许开仓/比例
    # 2. 调用 run_experiment(patch) 拿绩效
    # 3. 或用本文件已实现的 A/D/E 实验：python scripts/experiments/strategy_experiments.py

已实现实验（2026-11-28，159915）：
    A 价格分位：用 ETF 滚动历史分位替代绝对价格档位
    D 趋势过滤：移仓日跌破均线则平仓离场，站上均线恢复
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd

from optionlab.backtest import load_backtest_config, run_backtest
from optionlab.backtest.metrics import Performance
from optionlab.backtest.strategies.short_put import ShortPutStrategy

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ETF_CACHE: dict[str, pd.DataFrame] = {}


def load_etf(symbol: str) -> pd.DataFrame:
    """加载标的 ETF 日线，按日期索引（带缓存）。"""
    if symbol not in ETF_CACHE:
        path = PROJECT_ROOT / "data" / symbol / "etf_daily.csv"
        df = pd.read_csv(path, encoding="utf-8-sig")
        df["date"] = pd.to_datetime(df["date"])
        ETF_CACHE[symbol] = df.sort_values("date").set_index("date")
    return ETF_CACHE[symbol]


def run_experiment(
    patch_open: Callable | None = None,
    patch_floor: Callable | None = None,
    patch_roll: Callable | None = None,
    patch_select_roll: Callable | None = None,
    symbol: str = "159915",
    return_trades: bool = False,
):
    """跑一次实验，实验结束后自动恢复原方法。

    Args:
        patch_open: 替换 ShortPutStrategy.open_position 的函数；
                    签名 (self, trade_date, spot) -> None
        patch_floor: 替换 ShortPutStrategy._floor_ratio 的函数；
                     签名 (self, spot) -> float
        patch_roll: 替换 ShortPutStrategy.roll_position 的函数；
                    签名 (self, trade_date, spot) -> None
        patch_select_roll: 替换 short_put 模块里的 select_roll 函数
        symbol: 标的
    """
    from optionlab.backtest.strategies import short_put as sp_module

    orig_open = ShortPutStrategy.open_position
    orig_floor = ShortPutStrategy._floor_ratio
    orig_roll = ShortPutStrategy.roll_position
    orig_select_roll = sp_module.select_roll
    try:
        if patch_open is not None:
            ShortPutStrategy.open_position = patch_open
        if patch_floor is not None:
            ShortPutStrategy._floor_ratio = patch_floor
        if patch_roll is not None:
            ShortPutStrategy.roll_position = patch_roll
        if patch_select_roll is not None:
            sp_module.select_roll = patch_select_roll
        cfg = load_backtest_config()
        cfg.backtest.symbol = symbol
        result = run_backtest(cfg)
        if return_trades:
            return result.performance, result.strategy.trades_frame().to_dict("records")
        return result.performance
    finally:
        ShortPutStrategy.open_position = orig_open
        ShortPutStrategy._floor_ratio = orig_floor
        ShortPutStrategy.roll_position = orig_roll
        sp_module.select_roll = orig_select_roll


# ---------- 实验 A：价格分位 ----------
def quantile_experiment(
    window: int = 250,
    table: list[tuple[float, float]] | None = None,
    return_trades: bool = False,
):
    """用 ETF 滚动分位替代绝对价格档位。

    table: [(分位上限, 保证金率), ...]，按分位升序；最后一项上限应 >1。
    """
    etf = load_etf("159915")
    table = table or [(0.2, 0.20), (0.4, 0.10), (0.6, 0.05), (1.01, 0.0)]
    orig_floor = ShortPutStrategy._floor_ratio

    def patch_floor(self, spot):
        d = getattr(self, "_exp_date", None)
        if d is None:
            return orig_floor(self, spot)
        hist = etf.close.loc[:d].tail(window)
        if len(hist) < window // 2:
            return orig_floor(self, spot)
        pct = (hist <= spot).mean()
        for hi, ratio in table:
            if pct < hi:
                return ratio
        return 0.0

    from optionlab.backtest.strategies import short_put as sp_module

    orig_open = ShortPutStrategy.open_position
    orig_roll = ShortPutStrategy.roll_position
    orig_select_roll = sp_module.select_roll

    def patch_open(self, trade_date, spot):
        self._exp_date = trade_date
        return orig_open(self, trade_date, spot)

    def patch_roll(self, trade_date, spot):
        self._exp_date = trade_date
        return orig_roll(self, trade_date, spot)

    def patch_select_roll(*args, **kwargs):
        # 高分位（担保下限 0）时，不为凑净贷记开仓——直接离场，
        # 避免"只开 1 张"绕过策略意图。
        if kwargs.get("min_collateral_ratio", 0) == 0:
            return None, 0
        return orig_select_roll(*args, **kwargs)

    return run_experiment(
        patch_open=patch_open, patch_floor=patch_floor, patch_roll=patch_roll,
        patch_select_roll=patch_select_roll,
        return_trades=return_trades,
    )


# ---------- 实验 D：趋势过滤 ----------
def trend_experiment(
    ma: int = 60,
    symbol: str = "159915",
    ratio: float | None = None,
    return_trades: bool = False,
):
    """移仓日跌破均线则平仓离场，不再新开；站上均线才恢复移仓。

    只在移仓日检查，离场与恢复同一节奏。跌破时复刻引擎的
    "买回旧仓 + 平仓离场"路径（_finalize_no_roll），不新开仓。

    ratio: 固定保证金下限比例（如 0.20/0.30/0.50）。趋势策略不应用
           "价格越高开越少"的动态档位（那是高抛低吸思路，与趋势相悖）；
           给定 ratio 时开仓统一按该比例，None 则保留引擎默认动态档位（旧行为）。
    """
    etf = load_etf(symbol)
    orig_roll = ShortPutStrategy.roll_position

    def patch_roll(self, trade_date, spot):
        hist = etf.close.loc[:trade_date].tail(ma)
        if len(hist) < ma or spot >= hist.mean():
            return orig_roll(self, trade_date, spot)

        # 跌破均线：平旧仓离场，不新开
        from optionlab.backtest.costs import calculate_cost

        pos = self.position
        if pos is None:
            return
        frame = self._available(trade_date)
        old_row = frame[frame["ts_code"].eq(pos.contract.ts_code)]
        if old_row.empty:
            return
        close_settle = float(old_row["settle"].iloc[0])
        close_cost = close_settle * pos.contract.multiplier * pos.contracts_count
        close_tx_cost = calculate_cost(close_cost, pos.contracts_count, self.config.costs)
        # 此处在 orig_roll 之前拦截，担保尚未释放，需先补释放
        self.cash += pos.collateral - close_cost - close_tx_cost.total
        self._finalize_no_roll(pos, trade_date, close_cost, close_tx_cost)

    patch_floor = None
    if ratio is not None:
        def patch_floor(self, spot):
            return ratio

    return run_experiment(
        patch_roll=patch_roll, patch_floor=patch_floor,
        symbol=symbol, return_trades=return_trades,
    )


def collect_experiments() -> list[dict]:
    """跑全部实验，返回报告用的标准化数据。

    每条含：
        group: 实验组（A/D/E）
        label: 表格中的方案名
        param: 表格参数列的简短标识
        detail: 表下文字用的详细机制说明（不与 param 重复）
        perf: 绩效字典
    """
    rows: list[dict] = []
    group_details = {
        "A": (
            "以 ETF 收盘价的历史分位替代绝对价格档位：分位越低担保下限越高"
            "（<0.2→20%、<0.4→10%、<0.6→5%、≥0.6→不开仓）。"
            "500 日窗口最优 +15.10%/卡玛 0.36，120 日窗口大亏 −38%——分位法对窗口极敏感。"
        ),
        "D": (
            "移仓日跌破 N 日均线则平仓离场、不新开仓；站上均线后的移仓日恢复滚动。"
            "离场与进场都在移仓日检查，节奏对称。开仓按固定 20% 保证金下限——"
            "趋势策略不应用'价格越高开越少'的动态档位（那是高抛低吸思路，与趋势相悖）。"
            "固定 20% 下三组仍难盈利（MA20 −4.98%、MA60 +3.18%、MA120 −0.72%），"
            "但较动态档位（−10.10%/−4.16%/−5.80%）全面改善——每次离场都错过权利金，"
            "重新进场又滞后，趋势择时不适合这个机械滚动的卖沽框架。"
        ),
    }

    for w in (120, 250, 500):
        p, trades = quantile_experiment(window=w, return_trades=True)
        rows.append(
            {
                "trades": trades,
                "group": "A",
                "group_detail": group_details["A"],
                "label": f"价格分位 {w}日",
                "param": f"{w}日滚动分位",
                "detail": (
                    f"以 ETF 过去 {w} 个交易日收盘价的历史分位替代绝对价格档位："
                    "分位 <0.2 担保下限 20%、<0.4 为 10%、<0.6 为 5%、≥0.6 不开仓。"
                ),
                "perf": p.to_dict(),
            }
        )

    for ma in (20, 60, 120):
        # 趋势策略用固定 20% 保证金下限，不用动态档位（后者是高抛低吸思路，与趋势相悖）
        p, trades = trend_experiment(ma=ma, ratio=0.20, return_trades=True)
        rows.append(
            {
                "trades": trades,
                "group": "D",
                "group_detail": group_details["D"],
                "label": f"趋势过滤 MA{ma}",
                "param": f"MA{ma}离场 + 固定20%",
                "detail": (
                    f"移仓日若标的收盘价低于 {ma} 日均线，买回旧仓平仓离场、不新开仓；"
                    f"之后每个移仓日重新判断，站上 {ma} 日均线才恢复滚动移仓。"
                    "开仓统一按固定 20% 保证金下限，不随标的价格调档。"
                ),
                "perf": p.to_dict(),
            }
        )

    return rows


def _show(label: str, p: Performance) -> None:
    print(
        f"  {label}: 收益{p.total_return:+7.2%} "
        f"回撤{p.max_drawdown:7.2%} 卡玛{p.calmar_ratio:.2f}"
    )


def main() -> None:
    _show("基准", run_experiment())

    print("\n=== A 价格分位 ===")
    for w in (120, 250, 500):
        _show(f"window{w}", quantile_experiment(window=w))

    print("\n=== D 趋势过滤（固定 20% 保证金） ===")
    for ma in (20, 60, 120):
        _show(f"MA{ma}", trend_experiment(ma=ma, ratio=0.20))



if __name__ == "__main__":
    main()
