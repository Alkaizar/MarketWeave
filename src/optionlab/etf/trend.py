"""ETF 现货趋势跟踪回测引擎（独立于期权 backtest/ 与网格 grid.py）。

只读日线 etf_daily.csv，不依赖期权 derived 缓存。
信号在收盘确认、次日开盘成交，避免未来函数。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    import pandas as pd


@dataclass(frozen=True)
class Setup:
    symbol: str
    capital: float
    commission: float
    min_commission: float
    slippage: float
    stamp_tax: float


@dataclass(frozen=True)
class SignalParams:
    fast: int
    slow: int


def load_daily(path: str | Path, start: str, end: str) -> pd.DataFrame:
    """读 ETF 日线，按日期切段（含端点），UTF-8 BOM 兼容。"""
    import pandas as pd

    df = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
    df = df.sort_values("date").reset_index(drop=True)
    mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
    return df.loc[mask].reset_index(drop=True)


def run_backtest(
    df: pd.DataFrame, params: SignalParams, setup: Setup
) -> dict:
    """跑一次趋势回测，返回 candidate（净值、绩效、交易记录）。"""
    if len(df) < params.slow + 2:
        raise ValueError(
            f"回测区间 {len(df)} 行不足以预热 MA{params.slow}"
        )

    close = df["close"].to_numpy()
    open_ = df["open"].to_numpy()
    dates = df["date"]

    fast_ma = df["close"].rolling(params.fast, min_periods=params.fast).mean()
    slow_ma = df["close"].rolling(params.slow, min_periods=params.slow).mean()

    cash = setup.capital
    shares = 0
    pending: str | None = None
    trades: list[dict] = []
    equity = np.zeros(len(df))

    for i in range(len(df)):
        # 1. 今日开盘按上一日收盘信号成交
        if pending == "buy" and shares == 0:
            price = open_[i] * (1 + setup.slippage)
            qty = int(cash / (price * (1 + setup.commission)))
            if qty > 0:
                gross = qty * price
                fee = max(gross * setup.commission, setup.min_commission)
                cash -= gross + fee
                shares = qty
                trades.append(
                    {
                        "date": str(dates.iloc[i].date()),
                        "side": "buy",
                        "price": float(open_[i]),
                        "qty": qty,
                        "fee": fee,
                    }
                )
        elif pending == "sell" and shares > 0:
            price = open_[i] * (1 - setup.slippage)
            gross = shares * price
            fee = max(gross * setup.commission, setup.min_commission)
            tax = gross * setup.stamp_tax
            cash += gross - fee - tax
            trades.append(
                {
                    "date": str(dates.iloc[i].date()),
                    "side": "sell",
                    "price": float(open_[i]),
                    "qty": shares,
                    "fee": fee,
                }
            )
            shares = 0
        pending = None

        # 2. 今日收盘确认信号，供次日开盘执行
        if i > 0 and not np.isnan(slow_ma.iloc[i]) and not np.isnan(slow_ma.iloc[i - 1]):
            f_now, s_now = fast_ma.iloc[i], slow_ma.iloc[i]
            f_prev, s_prev = fast_ma.iloc[i - 1], slow_ma.iloc[i - 1]
            if f_prev <= s_prev and f_now > s_now:
                pending = "buy"
            elif f_prev >= s_prev and f_now < s_now:
                pending = "sell"

        equity[i] = cash + shares * close[i]

    return {
        "equity": equity,
        "dates": [str(d.date()) for d in dates],
        "trades": trades,
        "final_cash": cash,
        "final_shares": shares,
    }


def metrics(equity: np.ndarray, trading_days: int = 252) -> dict:
    """绩效指标：总收益、年化、最大回撤、夏普、卡玛。"""
    eq = np.asarray(equity, dtype=float)
    if len(eq) < 2 or eq[0] <= 0:
        raise ValueError("净值序列无效")
    total_return = float(eq[-1] / eq[0] - 1)
    years = max(len(eq) / trading_days, 1e-9)
    ann_return = float((1 + total_return) ** (1 / years) - 1)
    peak = np.maximum.accumulate(eq)
    dd = eq / peak - 1
    max_dd = float(dd.min())
    rets = np.diff(eq) / eq[:-1]
    vol = float(rets.std(ddof=1)) if len(rets) > 1 else 0.0
    sharpe = float(rets.mean() / vol * np.sqrt(trading_days)) if vol > 0 else 0.0
    calmar = float(ann_return / abs(max_dd)) if max_dd < 0 else 0.0
    return {
        "total_return": total_return,
        "ann_return": ann_return,
        "max_drawdown": max_dd,
        "sharpe": sharpe,
        "calmar": calmar,
    }
