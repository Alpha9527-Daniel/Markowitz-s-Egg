"""
商品轴：普林格模型的第三条腿

输出两份：
  data/commodity-axis.json            → 页面读的读数（Hugo 站点数据）
  static/charts/macro/commodity-index.json → 月度商品指数与 12 月均线

判断只用方向，不用点位：两条商品序列的基期不同，6 个月动量符号才是
可比的东西。PPI 与商品价格背离时，页面单独提示——这是这套模型最容易
自欺的一处。
"""
from __future__ import annotations

from utils.json_io import write_json as write_compact
from pathlib import Path

import pandas as pd


def _mom(s: pd.Series, months: int) -> float | None:
    """月度序列的 N 个月动量（%）"""
    if len(s) <= months:
        return None
    base = s.iloc[-1 - months]
    if not base:
        return None
    return round((float(s.iloc[-1]) / float(base) - 1) * 100, 1)


def _direction(value: float | None) -> str:
    if value is None:
        return "flat"
    return "up" if value > 0 else "down"


def build_payload(ccidx_daily: pd.DataFrame, spot_daily: pd.DataFrame,
                  ppi_yoy: float | None = None, updated: str = "") -> dict:
    from fetchers.commodity_index import to_monthly

    spot_m = to_monthly(spot_daily)
    ccidx_m = to_monthly(ccidx_daily)

    # 顶层 as_of 取两条腿（现货指数 / 中证商品期货指数）的最新月份，
    # 而非固定用现货指数日期，避免可投资指数比现货指数更新时被锁死。
    _asof_dates = [d for d in (
        f"{spot_m.index[-1]:%Y-%m}" if len(spot_m) else "",
        f"{ccidx_m.index[-1]:%Y-%m}" if len(ccidx_m) else "",
    ) if d]
    payload: dict = {
        "updated": updated,
        "as_of": max(_asof_dates) if _asof_dates else "",
        "note": ("商品轴只看方向：6 个月动量的符号决定「商品在涨还是在跌」，"
                 "绝对点位因两条序列基期不同不可比。长历史用现货价格指数，"
                 "当下位置用可投资的中证商品期货指数交叉验证。"),
    }

    if len(spot_m):
        spot6 = _mom(spot_m, 6)
        payload["spot"] = {
            "name": "大宗商品价格指数",
            "source": "东方财富",
            "since": f"{spot_m.index[0]:%Y-%m}",
            "as_of": f"{spot_m.index[-1]:%Y-%m}",
            "level": round(float(spot_m.iloc[-1]), 1),
            "mom3": _mom(spot_m, 3),
            "mom6": spot6,
            "mom12": _mom(spot_m, 12),
            "direction": _direction(spot6),
        }

    if len(ccidx_m):
        cc6 = _mom(ccidx_m, 6)
        payload["ccidx"] = {
            "name": "中证商品期货指数",
            "source": "中证指数公司",
            "since": f"{ccidx_m.index[0]:%Y-%m}",
            "as_of": f"{ccidx_m.index[-1]:%Y-%m}",
            "level": round(float(ccidx_m.iloc[-1]), 1),
            "mom3": _mom(ccidx_m, 3),
            "mom6": cc6,
            "mom12": _mom(ccidx_m, 12),
            "direction": _direction(cc6),
        }

    # 商品与 PPI 的背离：两边都有数才说
    if ppi_yoy is not None and "spot" in payload:
        com = payload["spot"]["mom6"]
        if com is not None:
            payload["ppi"] = {"yoy": round(float(ppi_yoy), 1)}
            diverge = (ppi_yoy > 0 and com < 0) or (ppi_yoy < 0 and com > 0)
            payload["divergence"] = diverge
            if diverge:
                payload["divergence_note"] = (
                    f"PPI 同比 {ppi_yoy:+.1f}%，商品价格指数 6 个月 {com:+.1f}%，"
                    "生产端价格与商品现货走反：PPI 里有基数与结构因素，"
                    "商品轴这一步按现货方向记，不追 PPI。"
                )
            else:
                payload["divergence_note"] = (
                    f"PPI 同比 {ppi_yoy:+.1f}%，商品价格指数 6 个月 {com:+.1f}%，方向一致。"
                )

    return payload


def axis_chart(spot_daily: pd.DataFrame, start: str = "2012-01") -> dict:
    """月度商品指数 + 12 月均线（单一 y 轴、单一强调色）"""
    from fetchers.commodity_index import to_monthly

    s = to_monthly(spot_daily)
    if s.empty:
        return {}
    s = s[s.index >= pd.Timestamp(start)]
    ma = s.rolling(12).mean()

    cats = [f"{d:%Y-%m}" for d in s.index]
    accent = "#90145f"
    muted = "#4d5359"
    rule = "#b1b9be"
    ink = "#232a30"

    return {
        "backgroundColor": "transparent",
        "animation": False,
        "textStyle": {"color": ink, "fontFamily": "Consolas, ui-monospace, monospace"},
        "grid": {"top": 28, "right": 58, "bottom": 34, "left": 52},
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": "#f1f4f7",
            "borderColor": "#363e44",
            "borderWidth": 1,
            "textStyle": {"color": ink, "fontSize": 12},
            "axisPointer": {"type": "line", "lineStyle": {"color": rule}},
        },
        "xAxis": {
            "type": "category",
            "data": cats,
            "boundaryGap": False,
            "axisLine": {"lineStyle": {"color": rule}},
            "axisTick": {"show": False},
            "axisLabel": {"color": muted, "fontSize": 11, "interval": 23},
            "splitLine": {"show": False},
        },
        "yAxis": {
            "type": "value",
            "scale": True,
            "axisLine": {"show": False},
            "axisTick": {"show": False},
            "axisLabel": {"color": muted, "fontSize": 11},
            "splitLine": {"lineStyle": {"color": rule, "width": 1, "type": "solid"}},
            "splitNumber": 4,
        },
        "series": [
            {
                "name": "商品价格指数",
                "type": "line",
                "data": [round(float(v), 1) for v in s],
                "symbol": "none",
                "lineStyle": {"width": 2, "color": accent},
                "itemStyle": {"color": accent},
                "endLabel": {
                    "show": True, "color": accent, "fontSize": 11,
                    "formatter": "{c}", "offset": [4, 0],
                },
                "emphasis": {"disabled": True},
            },
            {
                "name": "12 月均线",
                "type": "line",
                "data": [None if pd.isna(v) else round(float(v), 1) for v in ma],
                "symbol": "none",
                "lineStyle": {"width": 1, "color": muted},
                "itemStyle": {"color": muted},
                "emphasis": {"disabled": True},
            },
        ],
    }


def write_json(obj: dict, path: Path) -> Path:
    """保留 (obj, path) 的历史签名，落盘统一走 utils.json_io。"""
    return write_compact(path, obj)
