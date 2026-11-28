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
    E 回撤自适应：账户回撤超阈值时不开仓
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
        symbol: 标的
    """
    orig_open = ShortPutStrategy.open_position
    orig_floor = ShortPutStrategy._floor_ratio
    orig_roll = ShortPutStrategy.roll_position
    try:
        if patch_open is not None:
            ShortPutStrategy.open_position = patch_open
        if patch_floor is not None:
            ShortPutStrategy._floor_ratio = patch_floor
        if patch_roll is not None:
            ShortPutStrategy.roll_position = patch_roll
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

    orig_open = ShortPutStrategy.open_position
    orig_roll = ShortPutStrategy.roll_position

    def patch_open(self, trade_date, spot):
        self._exp_date = trade_date
        return orig_open(self, trade_date, spot)

    def patch_roll(self, trade_date, spot):
        self._exp_date = trade_date
        return orig_roll(self, trade_date, spot)

    return run_experiment(
        patch_open=patch_open, patch_floor=patch_floor, patch_roll=patch_roll,
        return_trades=return_trades,
    )


# ---------- 实验 D：趋势过滤 ----------
def trend_experiment(
    ma: int = 60, symbol: str = "159915", return_trades: bool = False
):
    """移仓日跌破均线则平仓离场，不再新开；站上均线才恢复移仓。

    只在移仓日检查，离场与恢复同一节奏。跌破时复刻引擎的
    "买回旧仓 + 平仓离场"路径（_finalize_no_roll），不新开仓。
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
        # 引擎 _finalize_no_roll 不释放担保（原生路径罕见触发未暴露），这里手动补上
        self.cash += pos.collateral - close_cost - close_tx_cost.total
        self._finalize_no_roll(pos, trade_date, close_cost, close_tx_cost.total)

    return run_experiment(patch_roll=patch_roll, symbol=symbol, return_trades=return_trades)


# ---------- 实验 E：回撤自适应 ----------
def drawdown_experiment(
    threshold: float = 0.05, symbol: str = "159915", return_trades: bool = False
):
    """账户权益回撤超阈值时不开新仓。"""
    orig_open = ShortPutStrategy.open_position

    def patch_open(self, trade_date, spot):
        peak = getattr(self, "_exp_peak", self.config.backtest.capital)
        eq = self.equity
        peak = max(peak, eq)
        self._exp_peak = peak
        dd = (peak - eq) / peak if peak > 0 else 0
        if dd >= threshold:
            return
        return orig_open(self, trade_date, spot)

    return run_experiment(patch_open=patch_open, symbol=symbol, return_trades=return_trades)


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
            "500 日窗口最优 +17.97%/卡玛 0.80，120 日窗口大亏 −39%——分位法对窗口极敏感。"
        ),
        "D": (
            "移仓日跌破 N 日均线则平仓离场、不新开仓；站上均线后的移仓日恢复滚动。"
            "离场与进场都在移仓日检查，节奏对称。三组均线全部大幅亏损"
            "（MA20 −14.99%、MA60 −9.64%、MA120 −10.91%）——每次离场都错过权利金，"
            "重新进场又滞后，证明趋势择时不适合这个机械滚动的卖沽框架。"
        ),
        "E": (
            "跟踪账户权益峰值，回撤达到阈值时暂停开新仓，权益创新高后恢复；不主动平仓。"
            "2%~10% 三档全部无变化——主方案最大回撤仅 −4.85%，未触发阈值，该风控对当前策略无效。"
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
        p, trades = trend_experiment(ma=ma, return_trades=True)
        rows.append(
            {
                "trades": trades,
                "group": "D",
                "group_detail": group_details["D"],
                "label": f"趋势过滤 MA{ma}",
                "param": f"移仓日<MA{ma}离场",
                "detail": (
                    f"移仓日若标的收盘价低于 {ma} 日均线，买回旧仓平仓离场、不新开仓；"
                    f"之后每个移仓日重新判断，站上 {ma} 日均线才恢复滚动移仓。"
                ),
                "perf": p.to_dict(),
            }
        )

    for th in (0.02, 0.05, 0.10):
        p, trades = drawdown_experiment(threshold=th, return_trades=True)
        rows.append(
            {
                "trades": trades,
                "group": "E",
                "group_detail": group_details["E"],
                "label": f"回撤自适应 {th:.0%}",
                "param": f"回撤≥{th:.0%}停开",
                "detail": (
                    f"跟踪账户权益峰值，当权益自峰值回撤达到 {th:.0%} 时暂停开新仓，"
                    "权益创新高后恢复；不主动平已有仓位。"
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

    print("\n=== D 趋势过滤 ===")
    for ma in (20, 60, 120):
        _show(f"MA{ma}", trend_experiment(ma=ma))

    print("\n=== E 回撤自适应 ===")
    for th in (0.02, 0.05, 0.10):
        _show(f"回撤>{th:.0%}", drawdown_experiment(threshold=th))


if __name__ == "__main__":
    main()
