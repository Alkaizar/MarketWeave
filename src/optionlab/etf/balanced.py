"""股债平衡回测引擎（ETF 现货 + 固定收益理财腿，独立于期权模块）。

股票腿：ETF 日线；债券腿：按日复利的固定年化收益账户。
再平衡：月末或季末最后一个交易日收盘，把股票权重恢复到目标比例。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Setup:
    capital: float
    commission: float
    min_commission: float
    cash_interest: float
    stock_ratio: float
    rebalance: str          # quarterly / monthly


def load_daily(path: str | Path, start: str, end: str) -> pd.DataFrame:
    """读 ETF 日线，按日期切段（含端点），UTF-8 BOM 兼容。"""
    df = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
    df = df.sort_values("date").reset_index(drop=True)
    mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
    return df.loc[mask].reset_index(drop=True)


def run_backtest(df: pd.DataFrame, setup: Setup) -> dict:
    """跑一次股债平衡，返回净值、权重、再平衡记录。"""
    if len(df) < 2:
        raise ValueError("回测区间至少需要 2 行")
    if not 0 < setup.stock_ratio < 1:
        raise ValueError("stock_ratio 须在 (0,1)")
    if setup.rebalance not in ("monthly", "quarterly"):
        raise ValueError(f"未知再平衡频率: {setup.rebalance}")

    close = df["close"].to_numpy()
    dates = df["date"]
    daily_rate = (1 + setup.cash_interest) ** (1 / 252) - 1
    freq = "M" if setup.rebalance == "monthly" else "Q"
    # 每个自然月/季的最后一个交易日为再平衡日
    period = dates.dt.to_period(freq)
    period_end = np.array(
        [i == int(np.flatnonzero((period == period.iloc[i]).to_numpy())[-1])
         for i in range(len(df))]
    )

    cash = setup.capital * (1 - setup.stock_ratio)
    shares = (setup.capital * setup.stock_ratio) / close[0]
    equity = np.zeros(len(df))
    stock_weight = np.zeros(len(df))
    rebalances: list[dict] = []
    fees_total = 0.0

    for i in range(len(df)):
        if i > 0:
            cash *= 1 + daily_rate  # 理财腿按日复利

        if period_end[i]:
            stock_value = shares * close[i]
            total = cash + stock_value
            target_stock = total * setup.stock_ratio
            delta = target_stock - stock_value
            if abs(delta) > 1e-6:
                if delta > 0:  # 买入股票
                    trade = min(delta, cash)
                    qty = trade / close[i]
                    fee = min(max(trade * setup.commission, setup.min_commission), cash - trade)
                    cash -= trade + fee
                    shares += qty
                else:  # 卖出股票
                    trade = min(-delta, stock_value)
                    qty = trade / close[i]
                    fee = max(trade * setup.commission, setup.min_commission)
                    cash += trade - fee
                    shares -= qty
                fees_total += fee
                rebalances.append(
                    {
                        "date": str(dates.iloc[i].date()),
                        "weight_before": stock_value / total,
                        "weight_after": shares * close[i] / (cash + shares * close[i]),
                        "side": "buy" if delta > 0 else "sell",
                        "fee": fee,
                    }
                )

        equity[i] = cash + shares * close[i]
        stock_weight[i] = shares * close[i] / equity[i] if equity[i] > 0 else 0.0

    return {
        "equity": equity,
        "stock_weight": stock_weight,
        "dates": [str(d.date()) for d in dates],
        "rebalances": rebalances,
        "fees_total": fees_total,
        "final_cash": cash,
        "final_shares": shares,
    }


def buy_hold_balanced(df: pd.DataFrame, setup: Setup) -> np.ndarray:
    """对照基准：初始按比例买入后不再平衡，理财腿同样计息。"""
    close = df["close"].to_numpy()
    daily_rate = (1 + setup.cash_interest) ** (1 / 252) - 1
    cash = setup.capital * (1 - setup.stock_ratio)
    shares = setup.capital * setup.stock_ratio / close[0]
    eq = np.zeros(len(df))
    for i in range(len(df)):
        if i > 0:
            cash *= 1 + daily_rate
        eq[i] = cash + shares * close[i]
    return eq


def metrics(equity: np.ndarray, trading_days: int = 252) -> dict:
    """绩效指标：总收益、年化、最大回撤、夏普、卡玛。"""
    eq = np.asarray(equity, dtype=float)
    if len(eq) < 2 or eq[0] <= 0:
        raise ValueError("净值序列无效")
    total_return = float(eq[-1] / eq[0] - 1)
    years = max(len(eq) / trading_days, 1e-9)
    ann_return = float((1 + total_return) ** (1 / years) - 1)
    peak = np.maximum.accumulate(eq)
    max_dd = float((eq / peak - 1).min())
    rets = np.diff(eq) / eq[:-1]
    vol = float(rets.std(ddof=1)) if len(rets) > 1 else 0.0
    # 波动为零时（如纯理财）夏普无定义，记 0 而非除零生成天文数字
    sharpe = float(rets.mean() / vol * np.sqrt(trading_days)) if vol > 1e-12 else 0.0
    calmar = float(ann_return / abs(max_dd)) if max_dd < 0 else 0.0
    return {
        "total_return": total_return,
        "ann_return": ann_return,
        "max_drawdown": max_dd,
        "sharpe": sharpe,
        "calmar": calmar,
    }
