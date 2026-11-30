"""ETF 现货网格回测引擎。

只读日线 etf_daily.csv，不依赖期权 derived 缓存，不 import 期权 backtest/ 任何模块。
术语：family=grid；specification 由 center/step/bands/sizing/init_position 定义；
configuration = signal_params + setup；单次回测产出 candidate。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Setup:
    symbol: str
    capital: float
    commission: float
    min_commission: float
    slippage: float
    stamp_tax: float
    is_start: str
    is_end: str
    oos_start: str
    oos_end: str


@dataclass(frozen=True)
class SignalParams:
    center: str          # fixed / ma20 / ma60 / boll_mid
    step_type: str       # pct_1 / pct_2 / sigma_10 / sigma_20
    bands: str           # pct_15 / pct_20 / sigma_3
    sizing: str          # equal_shares / equal_amount / pyramid
    init_position: float # 初始仓位比例
    sigma_window: int
    grid_count: int
    share_per_grid: int
    amount_per_grid: float
    pyramid_base: float
    pyramid_factor: float


def load_daily(path: str | Path, start: str, end: str) -> pd.DataFrame:
    """读 ETF 日线，按日期切段（含端点），UTF-8 BOM 兼容。"""
    df = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
    df = df.sort_values("date").reset_index(drop=True)
    mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
    return df.loc[mask].reset_index(drop=True)


def _center_series(df: pd.DataFrame, kind: str) -> pd.Series:
    close = df["close"]
    if kind == "fixed":
        return pd.Series(close.iloc[0], index=df.index)
    if kind == "ma20":
        return close.rolling(20, min_periods=20).mean()
    if kind == "ma60":
        return close.rolling(60, min_periods=60).mean()
    if kind == "boll_mid":
        return close.rolling(20, min_periods=20).mean()  # 布林中轨 = MA20
    raise ValueError(f"unknown center: {kind}")


def _sigma_series(df: pd.DataFrame, window: int) -> pd.Series:
    return df["close"].rolling(window, min_periods=window).std()


def _grid_lines(
    center: float, step: float, upper: float, lower: float, n: int
) -> tuple[float, float]:
    """可触发的最高/最低格线（以 center 为 0 格）。"""
    up = min(int(np.floor((upper - center) / step)), n)
    down = min(int(np.floor((center - lower) / step)), n)
    return center + up * step, center - down * step


def _trade_amount(params: SignalParams, level: int, price: float) -> tuple[float, int]:
    """返回 (金额, 份数)。level 为距中枢的格数（负数=低位）。"""
    depth = abs(level)
    if params.sizing == "equal_shares":
        shares = params.share_per_grid
        return shares * price, shares
    if params.sizing == "equal_amount":
        amount = params.amount_per_grid
        return amount, int(amount / price)
    if params.sizing == "pyramid":
        amount = params.pyramid_base * (params.pyramid_factor**depth)
        return amount, int(amount / price)
    raise ValueError(f"unknown sizing: {params.sizing}")


def run_backtest(df: pd.DataFrame, params: SignalParams, setup: Setup) -> dict:
    """跑一次回测，返回 candidate（含净值、绩效指标、交易记录）。"""
    if len(df) < 60:
        raise ValueError("回测区间不足 60 个交易日，无法计算均线与波动率")

    close = df["close"].to_numpy()
    dates = df["date"]
    center_s = _center_series(df, params.center)
    sigma_s = _sigma_series(df, params.sigma_window)

    cash = setup.capital * (1 - params.init_position)
    shares = int(setup.capital * params.init_position / close[0])
    commission_total = 0.0
    trades: list[dict] = []
    equity = np.zeros(len(df))

    prev_level = 0
    for i in range(len(df)):
        c = center_s.iloc[i]
        if np.isnan(c):
            equity[i] = cash + shares * close[i]
            continue
        sig = sigma_s.iloc[i]
        if params.step_type.startswith("pct_"):
            step = c * (0.01 if params.step_type == "pct_1" else 0.02)
        elif params.step_type == "sigma_10":
            step = sig / 10 if not np.isnan(sig) else 0.0
        elif params.step_type == "sigma_20":
            step = sig / 20 if not np.isnan(sig) else 0.0
        else:
            raise ValueError(f"unknown step_type: {params.step_type}")
        if step <= 0:
            equity[i] = cash + shares * close[i]
            continue

        bands = "sigma_2" if params.center == "boll_mid" else params.bands
        if bands == "pct_15":
            upper, lower = c * 1.15, c * 0.85
        elif bands == "pct_20":
            upper, lower = c * 1.20, c * 0.80
        elif bands == "sigma_2":
            upper = c + 2 * sig if not np.isnan(sig) else c + 2 * step
            lower = c - 2 * sig if not np.isnan(sig) else c - 2 * step
        elif bands == "sigma_3":
            upper = c + 3 * sig if not np.isnan(sig) else c + 3 * step
            lower = c - 3 * sig if not np.isnan(sig) else c - 3 * step
        else:
            raise ValueError(f"unknown bands: {params.bands}")

        hi, lo = _grid_lines(c, step, upper, lower, params.grid_count)
        raw_level = int(np.round((close[i] - c) / step))
        level = max(-params.grid_count, min(params.grid_count, raw_level))
        # 越界：不补不卖，格号夹在边界内；中枢移动导致回补时按新中枢重新计格
        level = max(int(np.floor((lo - c) / step)), min(int(np.ceil((hi - c) / step)), level))

        if i > 0 and not np.isnan(center_s.iloc[i - 1]):
            step_dir = 1 if level > prev_level else -1
            for k in range(abs(level - prev_level)):
                grid_level = prev_level + step_dir * (k + 1)  # 逐格走出，金字塔深度按目标格算
                if step_dir < 0:  # 价格相对中枢下行 → 买一格
                    _, want = _trade_amount(params, grid_level, close[i])
                    afford = int(cash / (close[i] * (1 + setup.slippage)))
                    qty = min(want, afford)
                    if qty > 0:
                        gross = qty * close[i] * (1 + setup.slippage)
                        fee = max(gross * setup.commission, setup.min_commission)
                        cash -= gross + fee
                        shares += qty
                        commission_total += fee
                        trades.append({"date": str(dates.iloc[i].date()), "side": "buy",
                                       "price": float(close[i]), "qty": qty, "fee": fee})
                else:  # 上行 → 卖一格
                    _, want = _trade_amount(params, grid_level, close[i])
                    qty = min(want, shares)
                    if qty > 0:
                        gross = qty * close[i] * (1 - setup.slippage)
                        fee = max(gross * setup.commission, setup.min_commission)
                        tax = gross * setup.stamp_tax
                        cash += gross - fee - tax
                        shares -= qty
                        commission_total += fee
                        trades.append({"date": str(dates.iloc[i].date()), "side": "sell",
                                       "price": float(close[i]), "qty": qty, "fee": fee})
        prev_level = level
        equity[i] = cash + shares * close[i]

    return {
        "equity": equity,
        "dates": [str(d.date()) for d in dates],
        "trades": trades,
        "commission_total": commission_total,
        "final_cash": cash,
        "final_shares": shares,
    }


def metrics(equity: np.ndarray, trading_days: int = 252) -> dict:
    """绩效指标：总收益、年化、最大回撤、夏普、卡玛。"""
    eq = np.asarray(equity, dtype=float)
    total_return = eq[-1] / eq[0] - 1
    years = max(len(eq) / trading_days, 1e-9)
    ann_return = (1 + total_return) ** (1 / years) - 1
    peak = np.maximum.accumulate(eq)
    dd = eq / peak - 1
    max_dd = float(dd.min())
    rets = np.diff(eq) / eq[:-1]
    vol = float(rets.std(ddof=1)) if len(rets) > 1 else 0.0
    sharpe = float(rets.mean() / vol * np.sqrt(trading_days)) if vol > 0 else 0.0
    calmar = float(ann_return / abs(max_dd)) if max_dd < 0 else 0.0
    return {
        "total_return": float(total_return),
        "ann_return": float(ann_return),
        "max_drawdown": max_dd,
        "sharpe": sharpe,
        "calmar": calmar,
    }
