"""
解禁速览：月度解禁规模 × 大盘月度收益，加一张由近及远的个股解禁表。

三件容易读错的事，先写在这里：

1. **家次不是家数**。汇总接口给的是「当日解禁股票家数」，一个月里同一只股票分批
   解禁会被累加多次。月度图上的柱子高度不受影响（市值是真金白银），但「家次」
   只能当活跃度看，不能当「多少家公司解禁」。
2. **市值按解禁前收盘价计**。这是东财的口径，和真实可减持规模差一个折价——
   大股东不会按市价砸，实际冲击通常小于名义市值。所以图是「压力刻度」，
   不是「一定会卖出的金额」。
3. **本月未结束**。最后一根柱按半透明画，否则月度对比会被一个残缺月拉低。

收益率用月末收盘对上一月末，指数取沪深300 / 上证综指 / 创业板指 / 中证500。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

import pandas as pd

from generators.chart_gen import (
    COLOR_ACCENT, COLOR_AXIS, COLOR_INK, COLOR_INK_2, COLOR_SPLIT,
    COLOR_SURFACE, COLOR_TEXT, _axis_line, _split_line,
)

MONTH_LABELS = {
    "hs300": "沪深300",
    "sse": "上证综指",
    "cyb": "创业板指",
    "csi500": "中证500",
}

# 收益率线不套红涨绿跌：这几条线是「同一件事的不同口径」，颜色只用来区分指数。
# 金色留给解禁柱，指数线用冷色，避免和柱的语义打架。
LINE_COLORS = {
    "hs300": "#8ea3b8",
    "sse": "#c2532f",
    "cyb": "#b08bd0",
    "csi500": "#7f8b99",
}

# 表格只列单只解禁市值 ≥ 这个数的批次：176 只里 115 只合计不到 170 亿，
# 全列出来页面 8000px、信息密度极低。阈值以下的在页面用一行汇总说明。
MIN_LIST_MV_YI = 5.0

BAR_COLOR = "#b8912f"
BAR_COLOR_PARTIAL = "rgba(184,145,47,0.45)"
# 已公告但未发生的月份：再淡一档，别和历史月份混成一样的实心柱
BAR_COLOR_FUTURE = "rgba(184,145,47,0.20)"


def _monthly_index_ret(df: Optional[pd.DataFrame]) -> pd.Series:
    """月末收盘对上一月末的涨跌幅（%）。"""
    if df is None or not len(df):
        return pd.Series(dtype=float)
    s = df.dropna(subset=["close"]).set_index("date")["close"].sort_index()
    last = s.groupby(s.index.to_period("M")).last()
    return (last.pct_change() * 100).round(2)


def build(
    summary: pd.DataFrame,
    detail: pd.DataFrame,
    indexes: Dict[str, pd.DataFrame],
    *,
    today: Optional[datetime] = None,
    months: int = 60,
    recent_days: int = 30,
    updated: Optional[str] = None,
) -> Dict[str, Any]:
    if summary is None or summary.empty:
        raise ValueError("解禁汇总为空")

    today_ts = pd.Timestamp(today or datetime.now()).normalize()
    cur = today_ts.to_period("M")

    s = summary.copy()
    s["date"] = pd.to_datetime(s["date"])
    s["month"] = s["date"].dt.to_period("M")
    g = s.groupby("month").agg(
        count=("count", "sum"),
        mv=("market_value", "sum"),
        shares=("actual_shares", "sum"),
    )

    rets = {k: _monthly_index_ret(v) for k, v in (indexes or {}).items()}

    all_months = sorted(g.index)
    end = all_months[-1]
    start = end - (months - 1)
    sel = [m for m in all_months if m >= start]

    monthly: List[Dict[str, Any]] = []
    for m in sel:
        key = str(m)
        row = g.loc[m]
        monthly.append({
            "month": key,
            "count": int(row["count"]),
            "mv": round(float(row["mv"]) / 1e8, 1),
            "shares": round(float(row["shares"]) / 1e8, 2),
            "ret": {
                k: (None if key not in rets[k].index or pd.isna(rets[k].get(key))
                    else round(float(rets[k].get(key)), 2))
                for k in MONTH_LABELS if k in rets
            },
            # partial=当月未走完（柱子半透明）；future=已公告但还没发生（更淡，且没有收益）
            "partial": (m == cur) and today_ts.day < cur.days_in_month,
            "future": m > cur,
        })

    # ---------- 未来窗口 ----------
    d = detail.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d[d["date"] >= today_ts]

    def _agg(df: pd.DataFrame) -> Dict[str, Any]:
        return {
            "n": int(len(df)),
            "mv": round(float(df["market_value"].sum()) / 1e8, 1),
        }

    d30 = d[d["date"] <= today_ts + pd.Timedelta(days=30)]
    d90 = d[d["date"] <= today_ts + pd.Timedelta(days=90)]

    peak = None
    if len(d90):
        daily = d90.groupby("date").agg(n=("code", "count"), mv=("market_value", "sum"))
        if len(daily):
            idx = daily["mv"].idxmax()
            peak = {
                "date": idx.strftime("%Y-%m-%d"),
                "n": int(daily.loc[idx, "n"]),
                "mv": round(float(daily.loc[idx, "mv"]) / 1e8, 1),
            }

    this_row = g.loc[cur] if cur in g.index else None
    if this_row is not None:
        cur_month = {
            "month": str(cur),
            "count": int(this_row["count"]),
            "mv": round(float(this_row["mv"]) / 1e8, 1),
        }
    else:
        cur_month = None

    l12_months = [m for m in all_months if cur - 11 <= m <= cur]
    l12_mv = round(float(g.loc[l12_months, "mv"].sum()) / 1e8, 1) if l12_months else 0.0
    last12 = {
        "months": len(l12_months),
        "count": int(g.loc[l12_months, "count"].sum()) if l12_months else 0,
        "mv": l12_mv,
        # 月均在生成器里算好，模板里不做浮点除法（Hugo 的 div 只吃整数）
        "avg": round(l12_mv / len(l12_months), 0) if l12_months else 0.0,
    }

    # 本月对去年同月
    yoy = None
    prev = cur - 12
    if this_row is not None and prev in g.index:
        base = float(g.loc[prev, "mv"])
        if base:
            yoy = round((float(this_row["mv"]) / base - 1) * 100, 1)

    # ---------- 逐只明细（由近及远） ----------
    win = d[d["date"] <= today_ts + pd.Timedelta(days=recent_days)]
    win = win.sort_values(["date", "market_value"], ascending=[True, False])

    keep = win[win["market_value"] >= MIN_LIST_MV_YI * 1e8]
    rest = win[win["market_value"] < MIN_LIST_MV_YI * 1e8]
    # 日期格只在换日时显示，顺带给出「本日列示的只数与合计」——与表内行严格对得上，
    # 不掺没列出来的小额批次，否则日期格说 11 只、下面只有 3 行，读着别扭
    daily_meta = keep.groupby("date").agg(n=("code", "count"), mv=("market_value", "sum"))
    rows: List[Dict[str, Any]] = []
    for _, r in keep.iterrows():
        mv = float(r["market_value"]) if pd.notna(r["market_value"]) else 0.0
        shares = float(r["shares"]) if pd.notna(r["shares"]) else 0.0
        ratio = float(r["ratio"]) if pd.notna(r["ratio"]) else 0.0
        rows.append({
            "date": r["date"].strftime("%Y-%m-%d"),
            "day_n": int(daily_meta.loc[r["date"], "n"]),
            "day_mv": round(float(daily_meta.loc[r["date"], "mv"]) / 1e8, 1),
            "code": str(r["code"]),
            "name": str(r["name"]),
            "type": str(r["type"]).replace(",", " / "),
            "mv": round(mv / 1e8, 2),
            "shares": round(shares / 1e8, 2),
            "ratio": round(ratio * 100, 2),
            "pre20": None if pd.isna(r.get("pre20")) else round(float(r["pre20"]), 1),
        })

    # ---------- 一句话判读 ----------
    bits: List[str] = []
    if len(d30):
        bits.append(f"未来 30 天 {int(len(d30))} 只、合计 "
                    f"{float(d30['market_value'].sum()) / 1e8:.0f} 亿元")
    if peak:
        bits.append(f"最挤的是 {peak['date']} 一天（{peak['n']} 只 / {peak['mv']:.0f} 亿元）")
    if cur_month and yoy is not None:
        bits.append(f"本月 {cur_month['mv']:.0f} 亿元，同比 {yoy:+.0f}%")
    judge = ("；".join(bits) + "。" if bits else "") + \
        "解禁是供给压力、不是利空本身：规模大、解禁前涨幅已经走高的批次，才更容易在解禁前后被兑现。"

    payload: Dict[str, Any] = {
        "as_of": today_ts.strftime("%Y-%m-%d"),
        "updated": updated or datetime.now().strftime("%Y-%m-%d %H:%M"),
        "judge": judge,
        "window": {"start": str(sel[0]), "end": str(sel[-1]), "months": len(sel)},
        "monthly": monthly,
        "stats": {
            "next30": {**_agg(d30), "days": 30},
            "next90": {**_agg(d90), "days": 90},
            "current": cur_month,
            "last12": last12,
            "peak": peak,
            "yoy": yoy,
            "recent_days": recent_days,
        },
        "upcoming": rows,
        "upcoming_threshold": MIN_LIST_MV_YI,
        "upcoming_rest": {
            "n": int(len(rest)),
            "mv": round(float(rest["market_value"].sum()) / 1e8, 1) if len(rest) else 0.0,
        },
        "note": (
            "解禁家次为每日公告家数之和，同一只股票同月分批解禁会重复计入；"
            "市值为实际解禁市值（按解禁前收盘价计），不是流通市值，也不等于实际减持金额；"
            "月度收益为指数月末收盘对上一月末的涨跌幅；"
            "本月未结束，柱形按半透明处理。数据源：东方财富限售解禁统计、新浪指数日线。"
        ),
    }
    return payload


def chart_option(payload: Dict[str, Any]) -> Dict[str, Any]:
    """月度解禁市值（柱）+ 四个指数月度收益（线），双 Y 轴。"""
    monthly = payload["monthly"]
    labels = [m["month"][2:] for m in monthly]

    def _bar_color(m: Dict[str, Any]) -> str:
        if m.get("future"):
            return BAR_COLOR_FUTURE
        if m.get("partial"):
            return BAR_COLOR_PARTIAL
        return BAR_COLOR

    bars = [
        {
            "value": m["mv"],
            "itemStyle": {"color": _bar_color(m), "borderRadius": [2, 2, 0, 0]},
        }
        for m in monthly
    ]

    series: List[Dict[str, Any]] = [{
        "name": "解禁市值（亿元）",
        "type": "bar",
        "yAxisIndex": 0,
        "data": bars,
        "barMaxWidth": 14,
        "itemStyle": {"color": BAR_COLOR, "borderRadius": [2, 2, 0, 0]},
    }]

    for key, name in MONTH_LABELS.items():
        if not any(m["ret"].get(key) is not None for m in monthly):
            continue
        series.append({
            "name": f"{name}（%）",
            "type": "line",
            "yAxisIndex": 1,
            "data": [m["ret"].get(key) for m in monthly],
            "smooth": False,
            "showSymbol": False,
            "connectNulls": False,
            "lineStyle": {"width": 1.4, "color": LINE_COLORS[key]},
            "itemStyle": {"color": LINE_COLORS[key]},
        })

    return {
        "backgroundColor": "transparent",
        "animation": False,
        "textStyle": {"color": COLOR_TEXT, "fontFamily": "Consolas, ui-monospace, monospace"},
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": COLOR_SURFACE,
            "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2},
        },
        "legend": {
            "data": [s["name"] for s in series],
            "textStyle": {"color": COLOR_TEXT, "fontSize": 11},
            "top": 6,
            "itemGap": 14,
        },
        "grid": {"top": 46, "right": 52, "bottom": 40, "left": 54},
        "xAxis": {
            "type": "category",
            "data": labels,
            "axisLine": _axis_line(),
            "axisTick": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
        },
        "yAxis": [
            {
                "type": "value",
                "name": "亿元",
                "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
                "splitLine": _split_line(),
                "axisLine": {"show": False},
                "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
            },
            {
                "type": "value",
                "name": "%",
                "position": "right",
                "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
                "splitLine": {"show": False},
                "axisLine": {"show": False},
                "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
            },
        ],
        "series": series,
    }
