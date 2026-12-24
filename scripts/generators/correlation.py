"""资产间相关性：风险平价能成立的前提。

风险平价按波动率分钱，隐含假设是「各资产不会同时崩」。
一旦股债相关性翻正（2022 年就是），这套权重会同时吃到两头的回撤。
所以配置页必须把相关性摆出来，而不是只展示一条好看的净值曲线。

只读本地缓存 CSV，不联网。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from utils.json_io import write_json

import pandas as pd

# 与 allocation_data.ASSETS 的键一致；顺序决定热力图行列顺序
SYMBOLS = {
    "equity": ("510300", "沪深300"),
    "bond": ("511010", "5年国债"),
    "gold": ("518880", "黄金"),
    "global": ("513500", "标普500"),
}

WINDOW = 60

# 格子底色 → 字色：暗底用骨白，亮底用近黑
DARK_FILL = "#f2eee4"
LIGHT_FILL = "#100c04"

# 低相关（分散有效）压在暗处，只有高相关才亮起来报警。
# 相关性是 0 到 0.4 的常态区间，不该比 1.0 还抢眼。
RAMP = ["#171d26", "#2f2a1a", "#6b5320", "#a8801f", "#c9622f", "#f06057"]
DIAG_FILL = "#141a21"


def load_returns(cache_dir: Path) -> pd.DataFrame:
    """对齐三个 ETF 的收盘价，算日收益。"""
    cols = {}
    for key, (symbol, _) in SYMBOLS.items():
        path = Path(cache_dir) / f"{symbol}.csv"
        if not path.exists():
            return pd.DataFrame()
        df = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
        cols[key] = df.set_index("date")["close"]
    panel = pd.DataFrame(cols).dropna()
    if len(panel) < WINDOW + 5:
        return pd.DataFrame()
    return panel.pct_change().dropna()


# 手动色阶：ECharts 的 visualMap 在 heatmap 上默认按维度索引着色，
# 同样的 0.01 放不同格子会显示成不同颜色，干脆自己算。
_STOPS = [
    (-1.0, (23, 29, 38)),
    (-0.3, (31, 33, 44)),
    (0.0, (47, 42, 26)),
    (0.3, (107, 83, 32)),
    (0.6, (168, 128, 31)),
    (0.8, (201, 98, 47)),
    (1.0, (240, 96, 87)),
]


def _fill(value: float) -> str:
    """按相关性值在色阶上插值，越低越暗，越高越红。"""
    v = max(-1.0, min(1.0, value))
    for (x0, c0), (x1, c1) in zip(_STOPS, _STOPS[1:]):
        if v <= x1:
            t = 0 if x1 == x0 else (v - x0) / (x1 - x0)
            rgb = tuple(round(a + (b - a) * t) for a, b in zip(c0, c1))
            return "#%02x%02x%02x" % rgb
    return "#%02x%02x%02x" % _STOPS[-1][1]


def _label_color(value: float) -> str:
    return DARK_FILL if value < 0.25 else LIGHT_FILL


def _heatmap_from_matrix(matrix: list[list[float]], labels: list[str]) -> Dict[str, Any]:
    """按矩阵与标签生成热力图 option：标签和数值一一对应，不依赖字典键。"""
    data = []
    for i, row in enumerate(matrix):
        for j, raw in enumerate(row):
            v = round(float(raw), 2)
            if i == j:
                data.append({
                    "value": [j, i, 1],
                    "itemStyle": {"color": DIAG_FILL},
                    "label": {"color": "#8f887a"},
                    "tooltip": {"show": False},
                })
                continue
            data.append({
                "value": [j, i, v],
                "name": f"{labels[i]} × {labels[j]}：{v:+.2f}",
                "itemStyle": {"color": _fill(v)},
                "label": {"color": _label_color(v)},
            })

    return {
        "backgroundColor": "transparent",
        "animation": False,
        "tooltip": {
            "backgroundColor": "#141a21",
            "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": "#d8d3c6"},
            "formatter": "{b}",
        },
        "grid": {"left": 76, "right": 24, "top": 10, "bottom": 42},
        "xAxis": {
            "type": "category", "data": labels, "splitArea": {"show": False},
            "axisLine": {"lineStyle": {"color": "#2a3038"}},
            "axisTick": {"show": False},
            "axisLabel": {"color": "#d8d3c6", "fontSize": 12},
        },
        "yAxis": {
            "type": "category", "data": labels, "splitArea": {"show": False},
            "axisLine": {"lineStyle": {"color": "#2a3038"}},
            "axisTick": {"show": False},
            "axisLabel": {"color": "#d8d3c6", "fontSize": 12},
        },
        "series": [{
            "type": "heatmap", "data": data,
            "label": {"show": True, "fontSize": 12,
                      "fontFamily": "Consolas, ui-monospace, monospace"},
            "itemStyle": {"borderColor": "#0e1218", "borderWidth": 2},
            "emphasis": {"itemStyle": {"borderColor": "#f2eee4", "borderWidth": 1}},
        }],
    }


def heatmap_option(corr: pd.DataFrame) -> Dict[str, Any]:
    labels = [SYMBOLS[k][1] for k in corr.columns]
    matrix = [[round(float(corr.loc[row, col]), 2) for col in corr.columns]
              for row in corr.index]
    return _heatmap_from_matrix(matrix, labels)


def build(cache_dir: Path, chart_target: Path) -> Dict[str, Any]:
    """返回写进 data/allocation.json 的相关性片段，并落一张热力图 JSON。"""
    rets = load_returns(cache_dir)
    if rets.empty:
        return {"status": "empty"}

    tail = rets.tail(WINDOW)
    corr = tail.corr()

    chart_target.parent.mkdir(parents=True, exist_ok=True)
    write_json(chart_target, heatmap_option(corr))

    def cell(a: str, b: str) -> float:
        return round(float(corr.loc[a, b]), 2)

    # 分散化比率：加权平均波动 / 组合波动。>1 说明资产没同步走，分散有用。
    vols = tail.std() * (252 ** 0.5)
    idx = list(vols.index)
    w = pd.Series({k: 1 / len(idx) for k in idx})  # 等权近似，只用来读相关性方向
    cov = tail.cov() * 252
    port_vol = float((w.T @ cov.loc[idx, idx] @ w) ** 0.5)
    avg_vol = float(sum(vols[k] * w[k] for k in idx))
    div_ratio = round(avg_vol / port_vol, 2) if port_vol else None

    return {
        "status": "ok",
        "window": WINDOW,
        "as_of": tail.index[-1].strftime("%Y-%m-%d"),
        "observations": int(len(tail)),
        "labels": [SYMBOLS[k][1] for k in corr.columns],
        "matrix": [[cell(a, b) for b in corr.columns] for a in corr.index],
        "pairs": {
            "equity_bond": cell("equity", "bond"),
            "equity_gold": cell("equity", "gold"),
            "bond_gold": cell("bond", "gold"),
            **({"equity_global": cell("equity", "global"),
                "global_bond": cell("global", "bond"),
                "global_gold": cell("global", "gold")} if "global" in corr.columns else {}),
        },
        "diversification_ratio": div_ratio,
    }


def build_from_assets(cfg: Dict[str, Any], chart_target: Path) -> Dict[str, Any]:
    """BL 四资产配置的 EWMA 相关矩阵热力图（与 BL 模型同源、同窗口）。"""
    matrix = cfg.get("corr") or []
    assets = cfg.get("assets") or []
    labels: list[str] = []
    for a in assets:
        name = str(a.get("name") or a.get("key") or "")
        labels.append(name.replace("ETF", ""))
    if not matrix or len(matrix) != len(labels):
        return {"status": "empty"}
    chart_target.parent.mkdir(parents=True, exist_ok=True)
    write_json(chart_target, _heatmap_from_matrix(matrix, labels))

    keys = [str(a.get("key")) for a in assets]
    idx = {k: i for i, k in enumerate(keys)}

    def cell(a: str, b: str) -> float | None:
        if a not in idx or b not in idx:
            return None
        return round(float(matrix[idx[a]][idx[b]]), 2)

    vols = [float(a.get("vol") or 0.0) for a in assets]
    avg_vol = sum(vols) / len(vols) if vols else 0.0
    n = len(vols)
    port_var = 0.0
    for i in range(n):
        for j in range(n):
            c = float(matrix[i][j])
            port_var += (1.0 / n) * (1.0 / n) * c * vols[i] * vols[j]
    div = round(avg_vol / (port_var ** 0.5), 2) if port_var > 0 else None

    pairs = {
        "equity_growth": cell("equity", "growth"),
        "equity_bond": cell("equity", "bond"),
        "equity_gold": cell("equity", "gold"),
        "growth_bond": cell("growth", "bond"),
        "growth_gold": cell("growth", "gold"),
        "bond_gold": cell("bond", "gold"),
    }
    return {
        "status": "ok",
        "window": cfg.get("window", {}).get("days"),
        "basis": cfg.get("window", {}).get("basis"),
        "as_of": cfg.get("as_of"),
        "labels": labels,
        "matrix": [[round(float(v), 2) for v in row] for row in matrix],
        "pairs": {k: v for k, v in pairs.items() if v is not None},
        "diversification_ratio": div,
    }
