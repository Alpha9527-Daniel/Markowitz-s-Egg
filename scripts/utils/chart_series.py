"""图表长序列抽稀：服务端减重，不改变图的读法。

利率 / 汇率页的十年日线图，每条线 2500+ 个 [日期, 数值]，三张图合计 500KB+。
屏幕宽度只有七八百像素，多出来的点肉眼分辨不出，却要浏览器下载、解析、建 DOM。
这里在出图前把长序列压到 720 点：

- 普通折线用 LTTB（Largest Triangle Three Buckets），保留端点与极值形状；
- 阶梯线（政策利率）直接只留变点，几何上完全等价，压缩率更高。

只处理 series 里形如 [["YYYY-MM-DD", number], ...] 的 data，不碰 markLine、
类目轴等配置；短序列原样返回。
"""
from __future__ import annotations

from typing import Any, Sequence

DEFAULT_MAX_POINTS = 720


def _numeric(points: Sequence[Sequence[Any]]) -> list[float]:
    """把每点的 y 转成数值；空值用最近的有效值补，只用于算形状，不影响输出。"""
    ys: list[float | None] = []
    for p in points:
        y = p[1] if len(p) > 1 else None
        try:
            ys.append(None if y is None else float(y))
        except (TypeError, ValueError):
            ys.append(None)
    first = next((y for y in ys if y is not None), 0.0)
    out: list[float] = []
    last = first
    for y in ys:
        if y is not None:
            last = y
        out.append(last)
    return out


def thin_points(points: Sequence[Sequence[Any]], max_points: int = DEFAULT_MAX_POINTS) -> list:
    """LTTB 抽稀：返回不超过 max_points 个点，保留首尾。"""
    n = len(points)
    if n <= max_points or max_points < 3:
        return list(points)
    ys = _numeric(points)
    every = (n - 2) / (max_points - 2)
    sampled = [points[0]]
    a = 0
    for i in range(max_points - 2):
        # 下一个桶的均值点，作为三角面积的一个顶点
        avg_start = int((i + 1) * every) + 1
        avg_end = min(int((i + 2) * every) + 1, n)
        if avg_start >= avg_end:
            avg_start = min(avg_start, n - 1)
            avg_end = avg_start + 1
        avg_x = (avg_start + avg_end - 1) / 2.0
        avg_y = sum(ys[avg_start:avg_end]) / (avg_end - avg_start)

        start = int(i * every) + 1
        end = min(int((i + 1) * every) + 1, n)
        if start >= end:
            start = min(start, n - 1)
            end = start + 1

        xa, ya = a, ys[a]
        best = start
        best_area = -1.0
        for j in range(start, end):
            area = abs((xa - avg_x) * (ys[j] - ya) - (xa - j) * (avg_y - ya))
            if area > best_area:
                best_area = area
                best = j
        sampled.append(points[best])
        a = best
    sampled.append(points[-1])
    return sampled


def thin_step(points: Sequence[Sequence[Any]]) -> list:
    """阶梯线只留变点（首点、每次取值变化、末点），step 连接后与原线等价。"""
    if len(points) <= 2:
        return list(points)
    out = [points[0]]
    for p in points[1:]:
        if p[1] != out[-1][1]:
            out.append(p)
    if out[-1][0] != points[-1][0]:
        out.append(points[-1])
    return out


def _is_pair_series(data: Any) -> bool:
    return isinstance(data, list) and bool(data) and isinstance(data[0], (list, tuple))


def thin_category_data(
    categories: Sequence[Any],
    values: Sequence[Any],
    max_points: int = DEFAULT_MAX_POINTS,
) -> tuple[list, list]:
    """类目轴 + 数值序列的抽稀：返回同序号对齐的 categories / values。

    类目轴图（如中债 10Y 月频序列 280+ 点）在 series.data 里是纯数值，
    不能走 `thin_option` 的 [x, y] 分支；这里用同样的 LTTB 选点并同步裁类目，
    阶梯序列只留变点。
    """
    cats = list(categories)
    vals = list(values)
    if len(cats) != len(vals):
        raise ValueError("类目与数值长度不一致")
    if len(vals) <= max_points:
        return cats, vals
    points = [[i, v] for i, v in enumerate(vals)]
    if all(v is not None and v == vals[0] for v in vals):
        sampled = [points[0], points[-1]]
    else:
        sampled = thin_step(points) if max_points >= len(vals) else thin_points(points, max_points)
        # 阶梯线变点仍多于上限时退回 LTTB
        if len(sampled) > max_points:
            sampled = thin_points(points, max_points)
    idx = [int(p[0]) for p in sampled]
    return [cats[i] for i in idx], [vals[i] for i in idx]


def thin_option(option: dict, max_points: int = DEFAULT_MAX_POINTS) -> dict:
    """就地抽稀 option 中所有折线/柱状序列，返回同一个 dict 方便链式返回。"""
    for s in option.get("series", []) or []:
        if not isinstance(s, dict):
            continue
        data = s.get("data")
        if not _is_pair_series(data):
            continue
        if s.get("step"):
            s["data"] = thin_step(data)
        elif s.get("type") in ("line", "bar", "scatter"):
            s["data"] = thin_points(data, max_points=max_points)
    return option
