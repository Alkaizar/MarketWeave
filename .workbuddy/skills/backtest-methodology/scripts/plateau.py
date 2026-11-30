"""参数平原分析：用密集网格判断策略族是否过拟合。

金融领域共识（López de Prado、Harvey 等）：回测中的"最优参数"若是孤峰，
大概率是多重检验造成的假发现；真正稳健的策略应有宽的平缓区域。

判据（三者综合）：
1. 平原宽度 plateau_width：网格中卡玛 ≥ 最优卡玛 × ratio 的点占比。
2. 邻域稳健性 neighbor_stability：最优点四邻（参数相邻点）卡玛均值 / 最优卡玛。
3. 孤峰判定 is_spike：邻域稳健性 < spike_threshold 且 平原宽度 < plateau_threshold。
"""

from __future__ import annotations

from dataclasses import dataclass

PLATEAU_RATIO = 0.80  # 平原点阈值：最优卡玛的 80%
MIN_ABSOLUTE_CALMAR = 0.50  # 绝对门槛：卡玛低于此值的点不算"有效平原"
PLATEAU_THRESHOLD = 0.20  # 平原宽度低于此值视为窄
SPIKE_THRESHOLD = 0.65  # 邻域稳健性低于此值视为孤峰


@dataclass
class PlateauStats:
    """一个策略族的参数平原统计。"""

    family: str
    n_points: int
    best_calmar: float
    best_params: dict
    plateau_width: float
    neighbor_stability: float
    is_spike: bool
    score: float  # 综合稳健分（越高越好）

    def to_dict(self) -> dict:
        return {
            "family": self.family,
            "n_points": self.n_points,
            "best_calmar": self.best_calmar,
            "best_params": self.best_params,
            "plateau_width": self.plateau_width,
            "neighbor_stability": self.neighbor_stability,
            "is_spike": self.is_spike,
            "score": self.score,
        }


def analyze_plateau(
    family: str,
    points: list[dict],
    param_keys: tuple[str, str] | tuple[str],
    plateau_ratio: float = PLATEAU_RATIO,
) -> PlateauStats:
    """分析一个族的参数平原。

    Args:
        family: 族名
        points: 网格点列表，每点含 param_keys 与 calmar/ret/dd
        param_keys: 参数维度名（1 或 2 维），用于定位邻居
    """
    if not points:
        raise ValueError(f"{family} 无网格点")
    best = max(points, key=lambda p: p["calmar"])
    best_calmar = best["calmar"]
    # 平原点必须同时满足：绝对卡玛达标 + 接近最优。
    # 只看相对比例会把"一致地差"（如固定比例族全亏）误判为平原。
    threshold = best_calmar * plateau_ratio
    plateau_width = sum(
        1 for p in points
        if p["calmar"] >= MIN_ABSOLUTE_CALMAR and p["calmar"] >= threshold
    ) / len(points)

    # 邻居：参数空间里恰好差一个网格步长的点
    neighbors = _find_neighbors(points, param_keys, best)
    neighbor_calmar = [p["calmar"] for p in neighbors]
    neighbor_stability = (
        sum(neighbor_calmar) / len(neighbor_calmar) / best_calmar
        if neighbor_calmar and best_calmar > 0 else 0.0
    )
    is_spike = neighbor_stability < SPIKE_THRESHOLD and plateau_width < PLATEAU_THRESHOLD

    # 综合分：平原宽度 60% + 邻域稳健 40%，孤峰降权
    score = 0.6 * plateau_width + 0.4 * min(neighbor_stability, 1.0)
    if is_spike:
        score *= 0.5

    best_params = {k: best[k] for k in param_keys}
    return PlateauStats(
        family=family,
        n_points=len(points),
        best_calmar=best_calmar,
        best_params=best_params,
        plateau_width=plateau_width,
        neighbor_stability=neighbor_stability,
        is_spike=is_spike,
        score=score,
    )


def _find_neighbors(
    points: list[dict], keys: tuple[str, ...], target: dict
) -> list[dict]:
    """找网格中恰有一个参数维度与目标相差一个最小步长的点。"""
    if not keys:
        return []
    steps: dict[str, float] = {}
    for key in keys:
        vals = sorted({p[key] for p in points})
        steps[key] = vals[1] - vals[0] if len(vals) > 1 else 0.0

    neighbors = []
    for p in points:
        diffs = 0
        for key in keys:
            step = steps[key]
            if step <= 0:
                continue
            if abs(abs(p[key] - target[key]) - step) < step * 0.01:
                diffs += 1
            elif p[key] != target[key]:
                diffs += 2  # 跨多步长，不算邻居
        if diffs == 1:
            neighbors.append(p)
    return neighbors
