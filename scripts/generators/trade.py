"""进出口贸易：把海关月度数据压成一组读数 + 一张同比图。

页面上只留四个数：出口当月同比、进口当月同比、当月顺差、出口累计同比。
顺差是「出口−进口」，注意 1、2 月合并发布会让单月顺差失真，所以另给累计口径。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

import pandas as pd


def _judge(export_yoy: float, import_yoy: float) -> str:
    if export_yoy > 0 and import_yoy < 0:
        return "出口正增长、进口收缩：外需强于内需，顺差被动扩大。"
    if export_yoy > 0 and import_yoy > 0:
        if import_yoy > export_yoy:
            return "进出口同增、进口更快：内需修复强于外需，顺差收窄。"
        return "进出口同增、出口更快：外需仍是主要拉动。"
    if export_yoy < 0 and import_yoy < 0:
        return "进出口双降：外需与内需同时走弱。"
    return "出口收缩、进口回升：外需走弱而内需在修复。"


def build(df: pd.DataFrame, updated: Optional[str] = None, months: int = 120) -> Dict[str, Any]:
    d = df.dropna(subset=["export", "import"]).sort_values("date")
    if len(d) < 24:
        raise ValueError("进出口序列不足 24 个月")

    last = d.iloc[-1]
    prev = d.iloc[-2]
    export_yoy = round(float(last["export_yoy"]), 1) if pd.notna(last["export_yoy"]) else None
    import_yoy = round(float(last["import_yoy"]), 1) if pd.notna(last["import_yoy"]) else None
    balance = round(float(last["export"]) - float(last["import"]), 1)
    balance_prev = round(float(prev["export"]) - float(prev["import"]), 1)

    history = [
        {
            "date": row["date"].strftime("%Y-%m"),
            "export": round(float(row["export_yoy"]), 2) if pd.notna(row["export_yoy"]) else None,
            "import": round(float(row["import_yoy"]), 2) if pd.notna(row["import_yoy"]) else None,
        }
        for _, row in d.tail(months).iterrows()
    ]

    return {
        "as_of": last["date"].strftime("%Y-%m"),
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "exports": {
            "yoy": export_yoy,
            "cum_yoy": round(float(last["cum_export_yoy"]), 1) if pd.notna(last["cum_export_yoy"]) else None,
            "amount": round(float(last["export"]), 1),
        },
        "imports": {
            "yoy": import_yoy,
            "cum_yoy": round(float(last["cum_import_yoy"]), 1) if pd.notna(last["cum_import_yoy"]) else None,
            "amount": round(float(last["import"]), 1),
        },
        "balance": {"value": balance, "prev": balance_prev, "chg": round(balance - balance_prev, 1)},
        "history": history,
        "judge": _judge(export_yoy or 0.0, import_yoy or 0.0),
        "note": "金额由海关千美元口径换算为亿美元；同比为海关公布的当月同比，1、2 月合并发布时单月读数会跳。图中为近十年月度同比。",
        "source": "海关总署（东财）",
    }


def chart_option(payload: Dict[str, Any]) -> Dict[str, Any]:
    """出口/进口当月同比双线，近十年。"""
    from generators.chart_gen import (
        COLOR_ACCENT, COLOR_DOWN, COLOR_INK_2, COLOR_SURFACE, COLOR_UP,
        _axis_line, _base_option, _split_line, COLOR_TEXT, COLOR_AXIS,
    )

    hist = [h for h in payload["history"] if h["export"] is not None or h["import"] is not None]
    dates = [h["date"] for h in hist]

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "backgroundColor": COLOR_SURFACE,
                    "borderColor": "#414a55", "borderWidth": 1,
                    "textStyle": {"color": COLOR_INK_2},
                    "axisPointer": {"type": "none"},
                    # valueFormatter 在 ECharts 里必须是函数，JSON 存不了；
                    # 原来写成字符串 "{value}%" 会让提示框渲染时抛 f is not a function，
                    # 表现就是「有准线、没提示框」。改用模板字符串。
                    "formatter": "{b}<br/>{a0}  {c0}%<br/>{a1}  {c1}%"},
        "grid": {"top": 44, "right": 26, "bottom": 34, "left": 52},
        "legend": {"data": ["出口同比", "进口同比"], "textStyle": {"color": COLOR_TEXT}, "top": 6},
        "xAxis": {"type": "category", "data": dates,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": {"type": "value", "scale": True,
                  "splitLine": _split_line(), "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "formatter": "{value}%"}},
        "series": [
            {"name": "出口同比", "type": "line", "smooth": True, "showSymbol": False,
             "data": [h["export"] for h in hist],
             "lineStyle": {"width": 1.8, "color": COLOR_UP}, "itemStyle": {"color": COLOR_UP}},
            {"name": "进口同比", "type": "line", "smooth": True, "showSymbol": False,
             "data": [h["import"] for h in hist],
             "lineStyle": {"width": 1.8, "color": COLOR_ACCENT}, "itemStyle": {"color": COLOR_ACCENT}},
        ],
    })
    return opt
