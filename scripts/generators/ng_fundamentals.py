"""商品 · 天然气基本面 → 页面 payload + 两张 ECharts option。

库存（EIA，周度，BCF）：
  - 最新库存、周度增减、同比去年、较 5 年同期均值、5 年同期区间位置
  - 五大区域库存与周变化
  - 季节路径图：今年 vs 去年 vs 近 5 年区间（按 MM-DD 对齐，周度值向前沿用 7 天）

天气（NOAA CPC 度日，日频）：
  - 天然气需求的两个天气代理：公用燃气加权 HDD（采暖）+ 人口加权 CDD（制冷）
  - 最近 7 天与未来 7 天预测的度日合计，相对近 5 年同期正常值的偏离
  - 近两年周度度日（周合计）vs 近 5 年正常区间，末端接未来 7 天预测

所有数值来自公开数据，只做事实描述，不构成投资建议。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from generators.chart_gen import (
    COLOR_ACCENT, COLOR_AXIS, COLOR_INK_2, COLOR_SPLIT,
    COLOR_SURFACE, COLOR_TEXT, _axis_line, _base_option, _split_line,
)
from fetchers.ng_fundamentals import SERIES

CJK_FONT = '"Noto Sans SC", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'
BLUE = "#58a6ff"
GREY = "#8c939c"
RED = "#f06057"

REGION_NAMES = {
    "east": "东部",
    "midwest": "中西部",
    "south_central": "南中部",
    "mountain": "山地",
    "pacific": "太平洋",
}
REGION_KEYS = [k for k in SERIES if k != "total"]

STORAGE_NOTE = (
    "EIA 周度库存为地下储气库工作气量（Lower 48 Working Gas in Underground Storage），"
    "单位 BCF；截止日为每周五、下周四发布。5 年均值 / 区间取上年之前 5 个年度同一周（±4 天）的数值。"
    "库存是供需的结果，单周增减受天气与管道检修影响，不能单独作为价格方向的判断。"
)
WEATHER_NOTE = (
    "度日合计 = 公用燃气加权采暖度日（HDD）+ 人口加权制冷度日（CDD），基准 65°F，"
    "均为美国本土 48 州（CONUS）口径，取自 NOAA 气候预测中心。正常值取近 5 年同一日历日的均值，"
    "区间为近 5 年最小值到最大值；未来 7 天为 NOAA 逐日发布的度日预测累计。"
    "天气只解释天然气需求的一部分，进口 LNG 出口、发电燃料切换与产量同样影响供需。"
)


def _labels() -> List[str]:
    """非闰年 365 天的 MM-DD 标签（跳过 02-29），用于跨年对齐。"""
    days = pd.date_range("2025-01-01", "2025-12-31", freq="D")
    return [d.strftime("%m-%d") for d in days]


LABELS = _labels()


def _r(v: Any, nd: int = 1) -> Optional[float]:
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def _same_week(df: pd.DataFrame, target: pd.Timestamp, tol: int = 4):
    """返回日期最接近 target（±tol 天）的行位置与该行；没有则 (None, None)。"""
    diff = (df["date"] - target).abs()
    idx = diff.idxmin()
    if pd.isna(diff.loc[idx]) or diff.loc[idx] > pd.Timedelta(days=tol):
        return None, None
    pos = int(df.index.get_loc(idx))
    return pos, df.iloc[pos]


def _year_series(df: pd.DataFrame, year: int, col: str,
                 fill_head: bool = False) -> List[Optional[float]]:
    """把某年的周度值铺到 365 天 MM-DD 标签上（周度值向前沿用 7 天）。"""
    days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    sub = df[df["date"].dt.year == year]
    s = sub.set_index("date")[col].reindex(days)
    s = s.ffill(limit=7)
    if fill_head:
        s = s.bfill(limit=7)
    if not sub.empty:
        # 周度值代表截止日当周，向前沿用到下一周之前即可；最后一个观测之后不外推
        s[s.index > sub["date"].max()] = np.nan
    s = s.copy()
    s.index = pd.Index([d.strftime("%m-%d") for d in days])
    s = s[~s.index.duplicated(keep="last")]
    return [_r(s.get(lb)) for lb in LABELS]


def build_storage(df: pd.DataFrame) -> Dict[str, Any]:
    """周度库存宽表 → 页面载荷。"""
    if df is None or df.empty:
        raise ValueError("天然气库存数据为空")
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date")
    df = df.drop_duplicates("date", keep="last").reset_index(drop=True)
    for c in SERIES:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["total"])
    if len(df) < 60:
        raise ValueError("天然气库存历史过短")

    last = df.iloc[-1]
    prev = df.iloc[-2]
    d = last["date"]

    def target(y: int) -> pd.Timestamp:
        try:
            return d.replace(year=y)
        except ValueError:  # 2 月 29 日
            return d.replace(year=y, day=28)

    yoy_pos, yoy_row = _same_week(df, target(d.year - 1))
    prior: List[tuple[int, pd.Series]] = []
    for y in range(d.year - 5, d.year):
        pos, row = _same_week(df, target(y))
        if row is not None:
            prior.append((pos, row))

    vals = [float(row["total"]) for _, row in prior]
    avg5 = float(np.mean(vals)) if vals else None
    min5 = float(np.min(vals)) if vals else None
    max5 = float(np.max(vals)) if vals else None
    chgs = []
    for pos, row in prior:
        if pos is not None and pos > 0:
            chgs.append(float(row["total"]) - float(df.iloc[pos - 1]["total"]))
    avg_chg5 = float(np.mean(chgs)) if chgs else None

    latest = float(last["total"])
    week_chg = latest - float(prev["total"])
    yoy = None if yoy_row is None else latest - float(yoy_row["total"])
    vs_avg = None if avg5 is None else latest - avg5
    vs_pct = None if not avg5 else vs_avg / avg5 * 100
    # 最新库存高于 / 等于近 5 年同期多少比例的年份（0–100）
    percentile = (round(sum(1 for v in vals if v <= latest) / len(vals) * 100)
                  if vals else None)

    regions = []
    for k in REGION_KEYS:
        v = _r(last.get(k))
        p = _r(prev.get(k))
        if v is None:
            continue
        regions.append({
            "key": k, "name": REGION_NAMES[k], "value": v,
            "chg": _r(v - p) if p is not None else None,
        })

    # 季节路径：近 5 年（不含今年）+ 去年 + 今年
    prior_years = list(range(d.year - 5, d.year))
    prior_series = [_year_series(df, y, "total", fill_head=True) for y in prior_years]
    avg_series, min_series, max_series = [], [], []
    for i in range(len(LABELS)):
        col = [s[i] for s in prior_series if s[i] is not None]
        if col:
            avg_series.append(_r(np.mean(col)))
            min_series.append(_r(np.min(col)))
            max_series.append(_r(np.max(col)))
        else:
            avg_series.append(None)
            min_series.append(None)
            max_series.append(None)
    last_year = _year_series(df, d.year - 1, "total", fill_head=True)
    current = _year_series(df, d.year, "total")

    return {
        "as_of": d.strftime("%Y-%m-%d"),
        "unit": "BCF",
        "latest": _r(latest),
        "week_chg": _r(week_chg),
        "yoy": _r(yoy),
        "yoy_pct": _r(yoy / float(yoy_row["total"]) * 100) if yoy_row is not None else None,
        "vs_5y_avg": _r(vs_avg),
        "vs_5y_pct": _r(vs_pct),
        "avg_5y": _r(avg5),
        "min_5y": _r(min5),
        "max_5y": _r(max5),
        "percentile": percentile,
        "week_chg_5y": _r(avg_chg5),
        "week_chg_vs_5y": _r(week_chg - avg_chg5) if avg_chg5 is not None else None,
        "regions": regions,
        "seasonal": {
            "labels": LABELS,
            "years": prior_years,
            "avg": avg_series,
            "min": min_series,
            "max": max_series,
            "last_year": last_year,
            "current": current,
        },
        "note": STORAGE_NOTE,
    }


def _weather_normals(df: pd.DataFrame, as_of_year: int, years: int = 5) -> Dict[str, Dict[str, float]]:
    """近 5 年每个 MM-DD 的度日均值 / 最小 / 最大。"""
    rows: List[pd.DataFrame] = []
    for y in range(as_of_year - years, as_of_year):
        sub = df[df["date"].dt.year == y].copy()
        if sub.empty:
            continue
        sub["md"] = sub["date"].dt.strftime("%m-%d")
        rows.append(sub[["md", "hdd", "cdd", "total"]])
    if not rows:
        return {}
    allr = pd.concat(rows, ignore_index=True)
    grp = allr.groupby("md")
    out: Dict[str, Dict[str, float]] = {}
    for md, g in grp:
        out[md] = {
            "hdd": float(g["hdd"].mean()),
            "cdd": float(g["cdd"].mean()),
            "total": float(g["total"].mean()),
            "min": float(g["total"].min()),
            "max": float(g["total"].max()),
            "n": int(len(g)),
        }
    return out


def _norm_sum(normals: Dict[str, Dict[str, float]], dates: pd.Series) -> Optional[Dict[str, float]]:
    picked = [normals.get(pd.Timestamp(d).strftime("%m-%d")) for d in dates]
    picked = [p for p in picked if p]
    if len(picked) < max(3, len(dates) - 2):
        return None
    return {
        "hdd": sum(p["hdd"] for p in picked),
        "cdd": sum(p["cdd"] for p in picked),
        "total": sum(p["total"] for p in picked),
    }


def _block(actual: pd.DataFrame, normal: Optional[Dict[str, float]]) -> Dict[str, Any]:
    hdd = float(actual["hdd"].sum())
    cdd = float(actual["cdd"].sum())
    total = hdd + cdd
    ntotal = normal["total"] if normal else None
    anom = total - ntotal if ntotal is not None else None
    anom_pct = anom / ntotal * 100 if ntotal else None
    return {
        "start": actual["date"].iloc[0].strftime("%Y-%m-%d"),
        "end": actual["date"].iloc[-1].strftime("%Y-%m-%d"),
        "hdd": _r(hdd),
        "cdd": _r(cdd),
        "total": _r(total),
        "normal": _r(ntotal),
        "normal_hdd": _r(normal["hdd"]) if normal else None,
        "normal_cdd": _r(normal["cdd"]) if normal else None,
        "anom": _r(anom),
        "anom_pct": _r(anom_pct),
    }


def build_weather(daily: pd.DataFrame, forecast: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    """日度度日 → 页面载荷；forecast 为 NOAA 未来 7 天预测。"""
    if daily is None or daily.empty:
        raise ValueError("天然气度日数据为空")
    df = daily.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for c in ("hdd", "cdd"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["date", "hdd", "cdd"]).sort_values("date")
    df = df.drop_duplicates("date", keep="last").reset_index(drop=True)
    if len(df) < 30:
        raise ValueError("度日历史过短")
    df["total"] = df["hdd"] + df["cdd"]
    as_of = df["date"].iloc[-1]
    normals = _weather_normals(df, as_of.year)

    tail = df.tail(7).reset_index(drop=True)
    latest_7d = _block(tail, _norm_sum(normals, tail["date"]))

    fc = None
    if forecast is not None and not forecast.empty:
        fc = forecast.copy()
        fc["date"] = pd.to_datetime(fc["date"], errors="coerce")
        for c in ("hdd", "cdd"):
            fc[c] = pd.to_numeric(fc[c], errors="coerce")
        fc = fc.dropna(subset=["date", "hdd", "cdd"]).sort_values("date")
        fc = fc.drop_duplicates("date", keep="last").reset_index(drop=True)
        if fc.empty:
            fc = None
    if fc is not None:
        fc["total"] = fc["hdd"] + fc["cdd"]
        forecast_7d = _block(fc, _norm_sum(normals, fc["date"]))
    else:
        forecast_7d = None

    # 周度序列（周日至周日），去掉不完整周
    indexed = df.set_index("date")[["hdd", "cdd", "total"]]
    counts = indexed["total"].resample("W-SUN").count()
    weekly = indexed.resample("W-SUN").sum()
    weekly = weekly[counts >= 7]

    # 近 5 年按 ISO 周编号的正常区间
    prior_frames = []
    for y in range(as_of.year - 5, as_of.year):
        w = weekly[weekly.index.year == y].copy()
        if w.empty:
            continue
        w["week"] = [d.isocalendar().week for d in w.index]
        prior_frames.append(w)
    if prior_frames:
        allw = pd.concat(prior_frames, ignore_index=False)
        gw = allw.groupby("week")["total"]
        wk_avg = gw.mean().to_dict()
        wk_min = gw.min().to_dict()
        wk_max = gw.max().to_dict()
    else:
        wk_avg, wk_min, wk_max = {}, {}, {}

    window = weekly.tail(104)
    labels: List[str] = []
    actual: List[Optional[float]] = []
    n_avg: List[Optional[float]] = []
    n_min: List[Optional[float]] = []
    n_max: List[Optional[float]] = []
    for d, row in window.iterrows():
        wk = d.isocalendar().week
        labels.append(d.strftime("%Y-%m-%d"))
        actual.append(_r(row["total"]))
        n_avg.append(_r(wk_avg.get(wk)))
        n_min.append(_r(wk_min.get(wk)))
        n_max.append(_r(wk_max.get(wk)))

    forecast_ext: List[Optional[float]] = [None] * len(labels)
    if fc is not None and not fc.empty:
        f_end = fc["date"].iloc[-1]
        f_total = float(fc["total"].sum())
        label = f_end.strftime("%Y-%m-%d")
        n_actual = len(actual)
        labels.append(label)
        actual.append(None)
        if n_actual:
            forecast_ext[n_actual - 1] = actual[n_actual - 1]
        forecast_ext.append(_r(f_total))
        wk = f_end.isocalendar().week
        wk_key = wk if wk in wk_avg else (max([k for k in wk_avg if k <= wk])
                                         if any(k <= wk for k in wk_avg) else wk)
        n_avg.append(_r(wk_avg.get(wk_key)))
        n_min.append(_r(wk_min.get(wk_key)))
        n_max.append(_r(wk_max.get(wk_key)))

    return {
        "as_of": as_of.strftime("%Y-%m-%d"),
        "forecast_issue": (fc["issue"].iloc[0] if fc is not None and "issue" in fc.columns
                           else None),
        "latest_7d": latest_7d,
        "forecast_7d": forecast_7d,
        "chart": {
            "labels": labels,
            "actual": actual,
            "forecast": forecast_ext,
            "normal_avg": n_avg,
            "normal_min": n_min,
            "normal_max": n_max,
        },
        "note": WEATHER_NOTE,
    }


def build(storage: pd.DataFrame, weather: pd.DataFrame,
          forecast: Optional[pd.DataFrame] = None,
          updated: Optional[str] = None) -> Dict[str, Any]:
    """合并库存与天气载荷。"""
    s = build_storage(storage)
    w = build_weather(weather, forecast)
    return {
        "as_of": min(s["as_of"], w["as_of"]),
        "storage_as_of": s["as_of"],
        "weather_as_of": w["as_of"],
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "source": "EIA Weekly Natural Gas Storage · NOAA CPC Degree Days",
        "storage": s,
        "weather": w,
    }


def _band(lo: List[Optional[float]], hi: List[Optional[float]]):
    """把区间拆成堆叠面积用的 base 与 diff。"""
    base, diff = [], []
    for a, b in zip(lo, hi):
        if a is None or b is None:
            base.append(None)
            diff.append(None)
        else:
            base.append(a)
            diff.append(_r(max(0.0, b - a)))
    return base, diff


def _axis_category(labels: List[str], interval: int = 0) -> Dict[str, Any]:
    ax = {
        "type": "category", "data": labels, "boundaryGap": False,
        "axisLine": _axis_line(), "axisTick": {"show": False},
        "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True},
        "splitLine": {"show": False},
    }
    if interval:
        ax["axisLabel"]["interval"] = interval
    return ax


def storage_chart(storage: Dict[str, Any]) -> Dict[str, Any]:
    """库存季节路径：今年 vs 去年 vs 近 5 年区间。"""
    s = storage["seasonal"]
    base, diff = _band(s["min"], s["max"])
    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "cross"},
            "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
            "formatter": "{b}<br/>{a4}：{c4} BCF<br/>{a3}：{c3} BCF<br/>{a2}：{c2} BCF",
        },
        "legend": {
            "data": ["5年均值", "去年", "今年"], "top": 4, "left": "center",
            "textStyle": {"color": COLOR_TEXT, "fontFamily": CJK_FONT, "fontSize": 11},
            "icon": "roundRect", "itemWidth": 12, "itemHeight": 6, "itemGap": 14,
        },
        "grid": {"top": 48, "right": 22, "bottom": 30, "left": 10, "containLabel": True},
        "xAxis": _axis_category(s["labels"]),
        "yAxis": {
            "type": "value", "scale": True, "name": "BCF",
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
            "axisLine": _axis_line(), "splitLine": _split_line(),
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
        },
        "series": [
            {
                "name": "5年下沿", "type": "line", "stack": "band",
                "data": base, "smooth": True, "symbol": "none", "silent": True,
                "lineStyle": {"opacity": 0}, "areaStyle": {"opacity": 0},
                "tooltip": {"show": False},
            },
            {
                "name": "5年区间", "type": "line", "stack": "band",
                "data": diff, "smooth": True, "symbol": "none", "silent": True,
                "lineStyle": {"opacity": 0},
                "areaStyle": {"color": "rgba(140,147,156,0.14)"},
                "tooltip": {"show": False},
            },
            {
                "name": "5年均值", "type": "line", "data": s["avg"],
                "smooth": True, "showSymbol": False,
                "lineStyle": {"width": 1.4, "color": GREY, "type": "dashed"},
                "itemStyle": {"color": GREY},
            },
            {
                "name": "去年", "type": "line", "data": s["last_year"],
                "smooth": True, "showSymbol": False,
                "lineStyle": {"width": 1.4, "color": BLUE},
                "itemStyle": {"color": BLUE},
            },
            {
                "name": "今年", "type": "line", "data": s["current"],
                "smooth": True, "showSymbol": False,
                "lineStyle": {"width": 2.2, "color": COLOR_ACCENT},
                "itemStyle": {"color": COLOR_ACCENT},
            },
        ],
    })
    return opt


def weather_chart(weather: Dict[str, Any]) -> Dict[str, Any]:
    """周度度日：实际 vs 近 5 年正常区间，末端接未来 7 天预测。"""
    c = weather["chart"]
    base, diff = _band(c["normal_min"], c["normal_max"])
    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "cross"},
            "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
            "formatter": "{b}<br/>{a3}：{c3} 度日<br/>{a2}：{c2} 度日<br/>{a4}：{c4} 度日",
        },
        "legend": {
            "data": ["正常均值", "实际周度", "未来7天"], "top": 4, "left": "center",
            "textStyle": {"color": COLOR_TEXT, "fontFamily": CJK_FONT, "fontSize": 11},
            "icon": "roundRect", "itemWidth": 12, "itemHeight": 6, "itemGap": 14,
        },
        "grid": {"top": 48, "right": 22, "bottom": 30, "left": 10, "containLabel": True},
        "xAxis": _axis_category(c["labels"]),
        "yAxis": {
            "type": "value", "scale": False, "name": "度日",
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
            "axisLine": _axis_line(), "splitLine": _split_line(),
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
        },
        "series": [
            {
                "name": "正常下沿", "type": "line", "stack": "normal",
                "data": base, "smooth": True, "symbol": "none", "silent": True,
                "lineStyle": {"opacity": 0}, "areaStyle": {"opacity": 0},
                "tooltip": {"show": False},
            },
            {
                "name": "正常区间", "type": "line", "stack": "normal",
                "data": diff, "smooth": True, "symbol": "none", "silent": True,
                "lineStyle": {"opacity": 0},
                "areaStyle": {"color": "rgba(88,166,255,0.10)"},
                "tooltip": {"show": False},
            },
            {
                "name": "正常均值", "type": "line", "data": c["normal_avg"],
                "smooth": True, "showSymbol": False,
                "lineStyle": {"width": 1.4, "color": GREY, "type": "dashed"},
                "itemStyle": {"color": GREY},
            },
            {
                "name": "实际周度", "type": "line", "data": c["actual"],
                "smooth": True, "showSymbol": False,
                "lineStyle": {"width": 2.0, "color": COLOR_ACCENT},
                "itemStyle": {"color": COLOR_ACCENT},
            },
            {
                "name": "未来7天", "type": "line", "data": c["forecast"],
                "smooth": True, "showSymbol": True, "symbol": "circle", "symbolSize": 6,
                "lineStyle": {"width": 1.8, "color": RED, "type": "dashed"},
                "itemStyle": {"color": RED},
            },
        ],
    })
    return opt
