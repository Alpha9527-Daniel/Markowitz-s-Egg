"""利率走廊图：政策利率（7 天逆回购 → 隔夜）+ DR001 + DR007。

这张图要回答的是「央行的政策利率、银行间的实际成交利率，谁在上面、差多少」：
  · 政策利率是走廊的中枢（2024-07 起 7 天逆回购被明确为唯一主政策利率）；
  · DR007 是存款类机构 7 天质押式回购的成交中枢，正常贴着政策利率走；
  · DR001 是隔夜，资金面最灵敏的一端，季末年末会先翘。
政策利率在图上走阶跃线（一年只动几次），市场利率是日频曲线——两者的缺口
就是资金面的松紧，比单看一个读数直观。

2026-11 起公开市场操作改为隔夜品种，政策利率线在切换点断口径（不是降息），
用一个竖向 markLine 标出来，免得被读成一次 15bp 的下调。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

from generators.policy_path import OVERNIGHT_FROM, step_series
from utils.chart_series import thin_option

GOLD = "#ddba4e"
RED = "#f06057"
BLUE = "#8ea3b8"
TEXT = "#a8a090"
GRID = "#171d26"
AXIS = "#2a3038"


def _clean(obj):
    if isinstance(obj, float):
        return None if pd.isna(obj) else obj
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def chart_option(
    fdr: pd.DataFrame,
    overnight_rate: Optional[float] = None,
    years: int = 10,
) -> Dict[str, Any]:
    if fdr is None or fdr.empty:
        return {
            "backgroundColor": "transparent",
            "title": {"text": "利率走廊暂无数据", "left": "center", "top": "middle",
                      "textStyle": {"color": TEXT, "fontSize": 12}},
        }

    d = fdr.copy()
    d["date"] = pd.to_datetime(d["date"])
    end = d["date"].max()
    start = max(end - pd.DateOffset(years=years), d["date"].min())
    d = d[d["date"] >= start].sort_values("date")

    policy = step_series(d["date"], overnight_rate)

    def pts(col_or_values) -> list:
        if isinstance(col_or_values, str):
            if col_or_values not in d:
                return []
            values = d[col_or_values].tolist()
        else:
            values = list(col_or_values)
        out = []
        for day, v in zip(d["date"], values):
            if v is None or pd.isna(v):
                out.append([day.strftime("%Y-%m-%d"), None])
            else:
                out.append([day.strftime("%Y-%m-%d"), round(float(v), 3)])
        return out

    opt = {
        "backgroundColor": "transparent",
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": "#141a21", "borderColor": "#414a55", "borderWidth": 1,
            "textStyle": {"color": "#d8d3c6", "fontSize": 12},
            "axisPointer": {"type": "line", "lineStyle": {"color": "#4b5561"}},
        },
        "legend": {
            "top": 4, "left": "center", "icon": "roundRect", "itemHeight": 6, "itemWidth": 12,
            "textStyle": {"color": TEXT, "fontSize": 11},
        },
        "grid": {"left": 48, "right": 22, "top": 40, "bottom": 30},
        "xAxis": {
            "type": "time",
            "axisLine": {"lineStyle": {"color": AXIS}},
            "axisTick": {"show": False},
            "axisLabel": {"color": "#8f887a", "fontSize": 10, "hideOverlap": True},
            "splitLine": {"show": False},
        },
        "yAxis": {
            "type": "value", "name": "%", "scale": True,
            "nameTextStyle": {"color": TEXT, "fontSize": 10, "align": "left"},
            "nameGap": 10,
            "axisLine": {"show": False}, "axisTick": {"show": False},
            "axisLabel": {"color": "#8f887a", "fontSize": 10},
            "splitLine": {"lineStyle": {"color": GRID}},
        },
        "series": [
            {
                "name": "逆回购利率（7D → 隔夜）", "type": "line", "step": "end",
                "data": pts(policy.values), "showSymbol": False, "connectNulls": True,
                "lineStyle": {"color": RED, "width": 2}, "itemStyle": {"color": RED},
                "markLine": {
                    "silent": True, "symbol": "none",
                    "lineStyle": {"color": "#4b5561", "width": 1, "type": "dashed"},
                    "label": {"show": True, "formatter": "隔夜品种上线", "color": TEXT,
                              "fontSize": 10, "position": "insideEndTop"},
                    "data": [{"xAxis": OVERNIGHT_FROM}],
                },
                "z": 5,
            },
            {
                "name": "DR007", "type": "line", "data": pts("fdr007"),
                "showSymbol": False, "smooth": False, "connectNulls": True,
                "lineStyle": {"color": GOLD, "width": 1.5}, "itemStyle": {"color": GOLD},
            },
            {
                "name": "DR001", "type": "line", "data": pts("fdr001"),
                "showSymbol": False, "smooth": False, "connectNulls": True,
                "lineStyle": {"color": BLUE, "width": 1.2}, "itemStyle": {"color": BLUE},
            },
        ],
    }
    return thin_option(opt)


def write_chart(fdr: pd.DataFrame, target: Path,
                overnight_rate: Optional[float] = None, years: int = 10) -> Path:
    from utils.json_io import write_json

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json(target, _clean(chart_option(fdr, overnight_rate=overnight_rate, years=years)))
    return target
