"""黄金 CFTC COT 净头寸 → 页面 payload + ECharts option。

三类持仓口径：
  - 非商业（大机构/投机盘）：对冲基金、资管等，净头寸 = 多 − 空
  - 商业（产业套保）：金矿、精炼、贸易商，方向通常与大机构相反
  - 非报告（散户/小单）：未达披露门槛的持仓

读数用「万手」，图表三条净头寸线 + 零轴参考线；另给总持仓。
所有数值来自 CFTC 公开报告，只做事实描述，不构成投资建议。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

import pandas as pd

from generators.chart_gen import (
    COLOR_ACCENT, COLOR_AXIS, COLOR_INK_2, COLOR_SURFACE, COLOR_SPLIT,
    COLOR_TEXT, _axis_line, _base_option, _split_line,
)

CJK_FONT = '"Noto Sans SC", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'

SERIES_META = (
    ("noncomm_net", "大机构净头寸（非商业）", COLOR_ACCENT),
    ("comm_net", "商业套保净头寸", "#8c939c"),
    ("nonrep_net", "散户净头寸（非报告）", "#f06057"),
)


def _num(v: Any) -> Optional[float]:
    try:
        if v is None or pd.isna(v):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _wan(v: Optional[float]) -> Optional[float]:
    return round(v / 10000, 2) if v is not None else None


def _rank(values: List[float], latest: Optional[float]) -> Optional[float]:
    """最新值在样本里的分位（0–100）。"""
    if latest is None or not values:
        return None
    return round(sum(1 for v in values if v <= latest) / len(values) * 100)


def build(df: pd.DataFrame, updated: Optional[str] = None) -> Dict[str, Any]:
    """把 COT 周度数据压成前端 payload。"""
    df = df.copy()
    df["date"] = df["date"].astype(str)
    df = df.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    if df.empty:
        raise ValueError("COT 数据为空")

    def norm(col: str) -> List[Optional[int]]:
        return [None if _num(v) is None else int(round(_num(v))) for v in df[col]]

    for col in ("open_interest", "noncomm_net", "comm_net", "nonrep_net",
                "noncomm_long", "noncomm_short", "nonrep_long", "nonrep_short",
                "comm_long", "comm_short"):
        df[col] = [None if _num(v) is None else float(_num(v)) for v in df[col]]

    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) > 1 else None

    def chg(col: str) -> Optional[int]:
        if prev is None or _num(last[col]) is None or _num(prev[col]) is None:
            return None
        return int(round(float(last[col]) - float(prev[col])))

    latest: Dict[str, Any] = {
        "date": str(last["date"]),
        "open_interest": int(round(float(last["open_interest"]))) if _num(last["open_interest"]) is not None else None,
        "noncomm_net": int(round(float(last["noncomm_net"]))) if _num(last["noncomm_net"]) is not None else None,
        "comm_net": int(round(float(last["comm_net"]))) if _num(last["comm_net"]) is not None else None,
        "nonrep_net": int(round(float(last["nonrep_net"]))) if _num(last["nonrep_net"]) is not None else None,
        "noncomm_long": int(round(float(last["noncomm_long"]))) if _num(last["noncomm_long"]) is not None else None,
        "noncomm_short": int(round(float(last["noncomm_short"]))) if _num(last["noncomm_short"]) is not None else None,
        "nonrep_long": int(round(float(last["nonrep_long"]))) if _num(last["nonrep_long"]) is not None else None,
        "nonrep_short": int(round(float(last["nonrep_short"]))) if _num(last["nonrep_short"]) is not None else None,
        "chg": {
            "noncomm": chg("noncomm_net"),
            "comm": chg("comm_net"),
            "nonrep": chg("nonrep_net"),
            "open_interest": chg("open_interest"),
        },
        "percentile": {
            "noncomm": _rank([v for v in df["noncomm_net"] if v is not None], _num(last["noncomm_net"])),
            "comm": _rank([v for v in df["comm_net"] if v is not None], _num(last["comm_net"])),
            "nonrep": _rank([v for v in df["nonrep_net"] if v is not None], _num(last["nonrep_net"])),
        },
        "weeks": len(df),
    }
    for key in ("noncomm", "comm", "nonrep", "open_interest"):
        w = _wan(_num(last.get(key if key == "open_interest" else f"{key}_net")))
        c = _wan(latest["chg"].get(key))
        latest[f"{key}_wan"] = w
        latest["chg_wan"] = latest.get("chg_wan") or {}
        latest["chg_wan"][key] = c

    series = {
        "dates": df["date"].tolist(),
        "open_interest": norm("open_interest"),
        "noncomm_net": norm("noncomm_net"),
        "comm_net": norm("comm_net"),
        "nonrep_net": norm("nonrep_net"),
        "noncomm_long": norm("noncomm_long"),
        "noncomm_short": norm("noncomm_short"),
    }
    return {
        "as_of": str(last["date"]),
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "contract": MARKET_LABEL,
        "source": "CFTC Commitments of Traders · Legacy Futures Only（COMEX 黄金）",
        "latest": latest,
        "series": series,
        "note": ("COT 为每周二持仓、周五公布的滞后数据。非商业净头寸反映大机构方向，"
                 "商业净头寸是产业套保盘，非报告净头寸近似散户；三者相加约为 0。"
                 "净头寸是仓位事实而非价格预测，极端分位意味着拥挤而非必然反转。"),
    }


MARKET_LABEL = "GOLD - COMMODITY EXCHANGE INC."


def chart_option(payload: Dict[str, Any]) -> Dict[str, Any]:
    """三条净头寸折线（万手）+ 零轴参考线 + 缩放。"""
    s = payload["series"]

    def wan(arr: List[Optional[int]]) -> List[Optional[float]]:
        return [_wan(v) for v in arr]

    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "cross"},
            "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
            "formatter": ("{b}<br/>{a0}：{c0} 万手<br/>{a1}：{c1} 万手<br/>{a2}：{c2} 万手"),
        },
        "legend": {
            "data": [m[1] for m in SERIES_META], "top": 4, "left": "center",
            "textStyle": {"color": COLOR_TEXT, "fontFamily": CJK_FONT, "fontSize": 11},
            "icon": "roundRect", "itemWidth": 12, "itemHeight": 6, "itemGap": 14,
        },
        "grid": {"top": 52, "right": 22, "bottom": 58, "left": 10, "containLabel": True},
        "xAxis": {
            "type": "category", "data": s["dates"], "boundaryGap": False,
            "axisLine": _axis_line(), "axisTick": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True},
            "splitLine": {"show": False},
        },
        "yAxis": {
            "type": "value", "scale": True, "name": "万手",
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
            "axisLine": _axis_line(), "splitLine": _split_line(),
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
        },
        "dataZoom": [
            {"type": "inside", "xAxisIndex": 0, "start": 35, "end": 100},
            {"type": "slider", "xAxisIndex": 0, "start": 35, "end": 100,
             "height": 18, "bottom": 6, "borderColor": COLOR_AXIS,
             "fillerColor": "rgba(221,186,78,0.08)",
             "handleStyle": {"color": COLOR_ACCENT},
             "textStyle": {"color": COLOR_TEXT, "fontSize": 9},
             "dataBackground": {"lineStyle": {"color": COLOR_AXIS},
                                "areaStyle": {"color": COLOR_SPLIT}}},
        ],
        "series": [],
    })
    # COLOR_SPLIT 未在图例里直接引用，记得导入
    for i, (key, name, color) in enumerate(SERIES_META):
        item: Dict[str, Any] = {
            "name": name, "type": "line", "data": wan(s[key]),
            "smooth": True, "showSymbol": False, "connectNulls": True,
            "lineStyle": {"width": 2 if i == 0 else 1.6, "color": color},
            "itemStyle": {"color": color},
        }
        if i == 0:
            item["markLine"] = {
                "silent": True, "symbol": "none",
                "data": [{"yAxis": 0}],
                "lineStyle": {"color": "#414a55", "type": "dashed", "width": 1},
                "label": {"show": False},
            }
        opt["series"].append(item)
    return opt
