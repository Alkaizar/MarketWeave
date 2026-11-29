"""Deflated Sharpe Ratio 与期望最大夏普计算。

来源：Bailey & López de Prado (2014), Journal of Portfolio Management 40(5).
用法：
    python deflated_sharpe.py --trades returns.csv --trials 100
    python deflated_sharpe.py --sr 2.0 --trials 1000 --years 5
    python deflated_sharpe.py --sr 2.0 --trials 1000 --years 5 --skew -0.5 --kurt 5
"""

from __future__ import annotations

import argparse
import math

from scipy.stats import norm

EULER_GAMMA = 0.5772156649


def expected_max_sharpe(n_trials: int, sr_std: float = 1.0) -> float:
    """N 次独立试验下，纯噪声的期望最大夏普（False Strategy Theorem）。

    Bailey & López de Prado (2014) 公式 5：
        E[max SR] = σ_SR × [(1−γ)·Φ⁻¹(1−1/N) + γ·Φ⁻¹(1−1/(N·e))]
    必须用正态分位数的精确值。早期版本的渐进展开近似
    √(2lnN)·(1−γ/(2lnN)) + γ/√(2lnN) 在 N=38~262 时高估 17~24%，
    会系统性压低 DSR，已废弃（2026-11-30）。
    """
    n = max(int(n_trials), 2)
    return sr_std * (
        (1 - EULER_GAMMA) * norm.ppf(1 - 1 / n)
        + EULER_GAMMA * norm.ppf(1 - 1 / (n * math.e))
    )


def deflated_sharpe_ratio(
    observed_sr: float,
    n_trials: int,
    t_obs: int,
    skew: float = 0.0,
    kurtosis: float = 3.0,
    sr_std: float = 1.0,
) -> float:
    """DSR = P(真实夏普 > 0 | 观测夏普, N 次试验, 偏度峰度, 样本长度)。

    Returns:
        DSR ∈ [0,1]。> 0.95 视为扣除多重检验偏差后仍显著。
    """
    sr_benchmark = expected_max_sharpe(n_trials, sr_std)
    denom_sq = 1 - skew * observed_sr + (kurtosis - 1) / 4 * observed_sr**2
    if denom_sq <= 0:
        raise ValueError(f"DSR 分母平方为负: {denom_sq}，检查偏度/峰度参数")
    z = (observed_sr - sr_benchmark) * math.sqrt(max(t_obs - 1, 1)) / math.sqrt(denom_sq)
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def sharpe_from_returns(
    returns: list[float], periods_per_year: int = 252
) -> tuple[float, float, float, float]:
    """从收益序列算年化夏普、偏度、峰度、观测数。"""
    n = len(returns)
    if n < 2:
        raise ValueError("收益序列至少需要 2 个观测")
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / (n - 1)
    if var <= 0:
        raise ValueError("收益序列方差为 0")
    sd = math.sqrt(var)
    sr = mean / sd * math.sqrt(periods_per_year)
    m3 = sum((r - mean) ** 3 for r in returns) / n
    m4 = sum((r - mean) ** 4 for r in returns) / n
    skew = m3 / sd**3
    kurt = m4 / var**2
    return sr, skew, kurt, n


def main() -> None:
    parser = argparse.ArgumentParser(description="Deflated Sharpe Ratio 计算")
    parser.add_argument("--trades", help="CSV 文件，含收益列（默认第一列或 --column）")
    parser.add_argument("--column", default=None, help="收益列名")
    parser.add_argument("--sr", type=float, help="直接给定观测年化夏普")
    parser.add_argument("--trials", type=int, required=True, help="诚实记录的总试验次数 N")
    parser.add_argument("--years", type=float, help="回测年数（与 --sr 配合）")
    parser.add_argument("--periods", type=int, default=252, help="每年期数，默认 252")
    parser.add_argument("--skew", type=float, default=0.0, help="收益偏度（有数据则自动算）")
    parser.add_argument("--kurt", type=float, default=3.0, help="收益峰度（有数据则自动算）")
    args = parser.parse_args()

    if args.trades:
        import csv
        with open(args.trades, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise ValueError("CSV 无表头")
            col = args.column or reader.fieldnames[0]
            returns = [float(row[col]) for row in reader if row.get(col)]
        sr, skew, kurt, t_obs = sharpe_from_returns(returns, args.periods)
        print(f"从 {t_obs} 个收益观测计算: SR={sr:.3f} 偏度={skew:.3f} 峰度={kurt:.3f}")
    elif args.sr is not None and args.years is not None:
        sr = args.sr
        skew, kurt = args.skew, args.kurt
        t_obs = int(args.years * args.periods)
    else:
        parser.error("需提供 --trades，或同时提供 --sr 与 --years")

    sr_star = expected_max_sharpe(args.trials)
    dsr = deflated_sharpe_ratio(sr, args.trials, t_obs, skew, kurt)
    print(f"试验次数 N = {args.trials}")
    print(f"噪声下期望最大夏普 SR* = {sr_star:.3f}")
    print(f"观测夏普 SR = {sr:.3f}")
    print(f"DSR = {dsr:.4f}")
    verdict = "显著（扣除多重检验后仍为正）" if dsr > 0.95 else "不显著（与随机挑选无异）"
    print(f"判定: {verdict}")


if __name__ == "__main__":
    main()
