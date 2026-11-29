"""绩效指标计算。

术语：Maximum Drawdown（最大回撤）、Win Rate（胜率）、
Realized P&L（已实现损益）、Net Cash Flow（净现金流）。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Performance:
    """回测绩效汇总。"""

    total_return: float
    annualized_return: float
    max_drawdown: float
    win_rate: float
    total_trades: int
    realized_pnl: float
    net_roll_cash_flow: float
    final_equity: float
    calmar_ratio: float | None = None  # 年化收益 ÷ |最大回撤|（简化口径，Rf=0）

    def to_dict(self) -> dict[str, float | int]:
        """转为字典便于落盘。"""
        return {
            "total_return": self.total_return,
            "annualized_return": self.annualized_return,
            "max_drawdown": self.max_drawdown,
            "win_rate": self.win_rate,
            "total_trades": self.total_trades,
            "realized_pnl": self.realized_pnl,
            "net_roll_cash_flow": self.net_roll_cash_flow,
            "final_equity": self.final_equity,
            "calmar_ratio": self.calmar_ratio,
        }


def compute_performance(
    equity_curve: pd.DataFrame,
    trades: pd.DataFrame,
    initial_capital: float,
) -> Performance:
    """计算绩效指标。

    Args:
        equity_curve: 含 date/equity 列的权益曲线；若有 equity_mtm 列，
            优先用市值口径（现金+担保+持仓市值负值）算收益与回撤
        trades: 逐笔记录，含 pnl 与 net_roll_cash_flow 列
        initial_capital: 初始资金

    Returns:
        绩效汇总。
    """
    if equity_curve.empty:
        return Performance(
            total_return=0.0,
            annualized_return=0.0,
            max_drawdown=0.0,
            win_rate=0.0,
            total_trades=0,
            realized_pnl=0.0,
            net_roll_cash_flow=0.0,
            final_equity=initial_capital,
            calmar_ratio=None,
        )

    # 市值口径优先：含持仓市值（负值），真实反映浮亏与回撤
    eq_col = "equity_mtm" if "equity_mtm" in equity_curve.columns else "equity"
    equity = equity_curve[eq_col].to_numpy(dtype=float)
    final_equity = float(equity[-1])
    total_return = final_equity / initial_capital - 1.0

    days = max((equity_curve["date"].iloc[-1] - equity_curve["date"].iloc[0]).days, 1)
    years = days / 365.0
    if years <= 0:
        annualized = 0.0
    elif final_equity <= 0:
        # 权益归零/为负：年化收益无定义，保守取 -100%（避免负底数开方得复数）
        annualized = -1.0
    else:
        annualized = (1.0 + total_return) ** (1.0 / years) - 1.0

    peak = np.maximum.accumulate(equity)
    drawdown = (equity - peak) / peak
    max_dd = float(drawdown.min())

    if trades.empty or "pnl" not in trades.columns:
        win_rate = 0.0
        realized = 0.0
        net_flow = 0.0
    else:
        pnl = trades["pnl"].to_numpy(dtype=float)
        wins = pnl[pnl > 0]
        win_rate = len(wins) / len(pnl) if len(pnl) else 0.0
        realized = float(pnl.sum())
        net_flow = (
            float(trades["net_roll_cash_flow"].sum())
            if "net_roll_cash_flow" in trades.columns
            else 0.0
        )

    return Performance(
        total_return=round(total_return, 6),
        annualized_return=round(annualized, 6),
        max_drawdown=round(max_dd, 6),
        win_rate=round(win_rate, 6),
        total_trades=len(trades),
        realized_pnl=round(realized, 2),
        net_roll_cash_flow=round(net_flow, 2),
        final_equity=round(final_equity, 2),
        calmar_ratio=(
            round(annualized / abs(max_dd), 4) if max_dd < 0 else None
        ),
    )
