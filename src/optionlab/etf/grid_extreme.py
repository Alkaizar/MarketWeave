"""极值网格回测引擎（ETF 现货，独立于期权 backtest/ 与其他网格）。

用过去 X 个交易日的最高/最低价定网格上下界，中枢取上下界中点；
每月第一个交易日更新边界，月内格线固定；收盘价穿越格线触发、按收盘价成交。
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
    cash_interest: float = 0.0   # 闲置资金年化收益率，按日复利


@dataclass(frozen=True)
class Params:
    lookback: int
    grids: int
    sizing: str
    init_position: float
    share_per_grid: int
    amount_per_grid: float
    pyramid_base: float
    pyramid_factor: float


def load_daily(path: str | Path, start: str, end: str) -> pd.DataFrame:
    """读 ETF 日线，按日期切段（含端点），UTF-8 BOM 兼容。"""
    import pandas as pd

    df = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
    df = df.sort_values("date").reset_index(drop=True)
    mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
    return df.loc[mask].reset_index(drop=True)


def monthly_boundaries(df: pd.DataFrame, lookback: int) -> tuple[np.ndarray, np.ndarray]:
    """每月首日按前 lookback 日 high/low 定边界；月内沿用，不上眺。"""
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    dates = df["date"]
    upper = np.full(len(df), np.nan)
    lower = np.full(len(df), np.nan)
    current_u = current_l = np.nan
    last_month = None
    for i in range(len(df)):
        month = (dates.iloc[i].year, dates.iloc[i].month)
        if month != last_month and i >= lookback:
            current_u = float(np.max(high[i - lookback:i]))
            current_l = float(np.min(low[i - lookback:i]))
            last_month = month
        upper[i] = current_u
        lower[i] = current_l
    return upper, lower


def _trade_amount(params: Params, level: int, price: float, grids: int) -> int:
    """level 低=价格低；金字塔按距上界深度递增。"""
    depth = grids - level
    if params.sizing == "equal_shares":
        return params.share_per_grid
    if params.sizing == "equal_amount":
        return int(params.amount_per_grid / price)
    if params.sizing == "pyramid":
        return int(params.pyramid_base * (params.pyramid_factor**depth) / price)
    raise ValueError(f"unknown sizing: {params.sizing}")


def run_backtest(df: pd.DataFrame, params: Params, setup: Setup) -> dict:
    """跑一次极值网格回测，返回 candidate。"""
    if len(df) < params.lookback + 2:
        raise ValueError(
            f"回测区间 {len(df)} 行不足以预热 {params.lookback} 日极值"
        )
    upper, lower = monthly_boundaries(df, params.lookback)
    close = df["close"].to_numpy()
    dates = df["date"]
    daily_rate = (1 + setup.cash_interest) ** (1 / 252) - 1

    cash = setup.capital * (1 - params.init_position)
    shares = int(setup.capital * params.init_position / close[0])
    prev_level: int | None = None
    trades: list[dict] = []
    equity = np.zeros(len(df))

    for i in range(len(df)):
        if i > 0:
            cash *= 1 + daily_rate  # 闲置资金按日计息
        if not np.isnan(upper[i]) and upper[i] > lower[i]:
            step = (upper[i] - lower[i]) / params.grids
            level = int(np.floor((close[i] - lower[i]) / step))
            level = max(0, min(params.grids, level))
            if prev_level is not None and level != prev_level:
                direction = -1 if level < prev_level else 1
                for _ in range(abs(level - prev_level)):
                    qty = _trade_amount(params, level, close[i], params.grids)
                    if direction < 0:  # 价格下行 → 买一格
                        afford = int(cash / (close[i] * (1 + setup.slippage)))
                        qty = min(qty, afford)
                        if qty > 0:
                            gross = qty * close[i] * (1 + setup.slippage)
                            fee = max(gross * setup.commission, setup.min_commission)
                            cash -= gross + fee
                            shares += qty
                            trades.append(
                                {"date": str(dates.iloc[i].date()), "side": "buy",
                                 "qty": qty, "price": float(close[i]), "fee": fee}
                            )
                    else:  # 价格上行 → 卖一格
                        qty = min(qty, shares)
                        if qty > 0:
                            gross = qty * close[i] * (1 - setup.slippage)
                            fee = max(gross * setup.commission, setup.min_commission)
                            cash += gross - fee - gross * setup.stamp_tax
                            shares -= qty
                            trades.append(
                                {"date": str(dates.iloc[i].date()), "side": "sell",
                                 "qty": qty, "price": float(close[i]), "fee": fee}
                            )
            prev_level = level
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
    max_dd = float((eq / peak - 1).min())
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
