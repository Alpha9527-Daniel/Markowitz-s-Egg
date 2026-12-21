"""美国科技公司 5Y CDS 利差 → 页面 payload + ECharts 折线。

读数为 5 年期单名 CDS 利差（bp）：越高说明市场为违约保护付的价越贵。
页面只做事实陈列：横向比较（谁贵谁便宜）、纵向变化（自身走阔/收窄）、历史分位。
每家公司只在有成交的交易日有点，走势按原始日期连线，不补插值。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import pandas as pd

from fetchers.tech_credit import COMPANIES
from generators.chart_gen import (
    COLOR_AXIS, COLOR_INK_2, COLOR_SURFACE, COLOR_SPLIT, COLOR_TEXT,
    _axis_line, _base_option, _split_line,
)

CJK_FONT = '"Noto Sans SC", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'
NAME = {c[0]: c[1] for c in COMPANIES}
GROUP = {c[0]: c[2] for c in COMPANIES}
# 11 条线的配色（暗底对比度足够）
COLORS = ["#ddba4e", "#f06057", "#5aa9e6", "#46bf88", "#c678dd",
          "#f0a35e", "#61c3b0", "#e07b9a", "#9fb3c8", "#b8912f", "#7dd3fc"]


def _signed(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return ("+" if v > 0 else "") + f"{v:.1f}"


def _cls(v: Optional[float]) -> str:
    """利差走阔记红（+）、收窄记绿（-），与全站红涨绿跌的数值方向一致。"""
    if v is None or abs(v) < 0.05:
        return ""
    return "up" if v > 0 else "down"


def _pct_text(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.0f}%"


def build(df: pd.DataFrame, updated: Optional[str] = None) -> Dict[str, Any]:
    """把 (code, date, spread) 长表压成前端 payload。"""
    df = df.copy()
    df["code"] = df["code"].astype(str)
    df["date"] = df["date"].astype(str)
    df["spread"] = pd.to_numeric(df["spread"], errors="coerce")
    df = df.dropna(subset=["date", "spread"])
    if df.empty:
        raise ValueError("CDS 数据为空")

    rows: List[Dict[str, Any]] = []
    history: Dict[str, List[List[Any]]] = {}
    for code, g in df.groupby("code"):
        g = (g.drop_duplicates("date", keep="last")
              .sort_values("date").reset_index(drop=True))
        last = g.iloc[-1]
        date_last = str(last["date"])
        spread = float(last["spread"])
        prev = float(g.iloc[-2]["spread"]) if len(g) > 1 else None
        chg = round(spread - prev, 1) if prev is not None else None

        cutoff = (datetime.strptime(date_last, "%Y-%m-%d")
                  - timedelta(days=30)).strftime("%Y-%m-%d")
        before = g[g["date"] <= cutoff]
        base = float(before.iloc[-1]["spread"]) if len(before) else None
        chg_1m = round(spread - base, 1) if base is not None else None

        vals = g["spread"].astype(float)
        pct = round(float((vals <= spread).mean()) * 100) if len(vals) >= 5 else None
        rows.append({
            "code": code,
            "name": NAME.get(code, code),
            "group": GROUP.get(code, ""),
            "spread": round(spread, 1),
            "date": date_last,
            "prev": None if prev is None else round(prev, 1),
            "chg": chg,
            "chg_text": _signed(chg),
            "chg_cls": _cls(chg),
            "chg_1m": chg_1m,
            "chg_1m_text": _signed(chg_1m),
            "chg_1m_cls": _cls(chg_1m),
            "pct": pct,
            "pct_text": _pct_text(pct),
            "low": round(float(vals.min()), 1),
            "high": round(float(vals.max()), 1),
            "points": int(len(g)),
            "start": str(g["date"].iloc[0]),
        })
        history[code] = [[str(r.date), round(float(r.spread), 1)]
                         for r in g.itertuples(index=False)]

    rows.sort(key=lambda r: (-r["spread"], r["code"]))
    spreads = [r["spread"] for r in rows]
    n = len(rows)
    avg = round(sum(spreads) / n, 1)
    median = round(float(pd.Series(spreads).median()), 1)
    tightest = min(rows, key=lambda r: r["spread"])
    widest = max(rows, key=lambda r: r["spread"])

    moved = [r for r in rows if r["chg_1m"] is not None]
    widened = sum(1 for r in moved if r["chg_1m"] > 0)
    narrowed = sum(1 for r in moved if r["chg_1m"] < 0)
    top_1m = max(moved, key=lambda r: r["chg_1m"]) if moved else None

    judge = (f"{n} 家美国科技公司 5Y CDS 利差中位数 {median:.1f}bp，"
             f"区间 {tightest['spread']:.1f}–{widest['spread']:.1f}bp；"
             f"最高 {widest['name']}（{widest['code']}）、最低 {tightest['name']}（{tightest['code']}）。"
             f"近 30 日 {widened} 家走阔、{narrowed} 家收窄")
    if top_1m is not None and top_1m["chg_1m"] > 0:
        judge += f"，走阔最多为 {top_1m['name']}（{top_1m['chg_1m']:+.1f}bp）。"
    else:
        judge += "。"

    as_of = max(r["date"] for r in rows)
    return {
        "as_of": as_of,
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "source": "DTCC 掉期数据仓库（SDR）成交回报 · 5Y 单名 CDS 利差（MacroFinance 免费接口）",
        "unit": "bp",
        "summary": {
            "n": n,
            "avg": avg,
            "median": median,
            "min": {"code": tightest["code"], "name": tightest["name"],
                    "spread": tightest["spread"]},
            "max": {"code": widest["code"], "name": widest["name"],
                    "spread": widest["spread"]},
            "widest_1m": None if top_1m is None or top_1m["chg_1m"] <= 0 else {
                "code": top_1m["code"], "name": top_1m["name"], "chg_1m": top_1m["chg_1m"]},
            "widened": widened,
            "narrowed": narrowed,
            "judge": judge,
        },
        "companies": rows,
        "history": history,
        "note": (
            "口径：5 年期单名 CDS 利差（bp），来自 DTCC 掉期数据仓库（SDR）的成交回报，"
            "由 MacroFinance 免费接口按日汇总；利差越高说明市场要求的违约保护成本越高。"
            "数据点只在有成交的交易日出现，未成交日没有记录、不做插值；"
            "部分公司（AAPL、MSFT 等）历史仅从 2026-06 起，ORCL、IBM、AMD 等有约 5 年。"
            "5Y CDS 反映的是债券违约保护定价，不是股价预测，也不构成投资建议；"
            "「较前值」是相对上一个有数据的观测日，时间间隔因公司而异；"
            "「近 30 日」是相对约 30 天前最近一个有数据的观测日。"
            "TSLA、NFLX、QCOM 等在 DTCC SDR 口径下暂无稳定 5Y 单名序列，未纳入本页。"
        ),
    }


def chart_option(payload: Dict[str, Any]) -> Dict[str, Any]:
    """11 家科技公司 5Y CDS 利差折线（时间轴，可缩放，默认显示近一年）。"""
    history = payload["history"]
    companies = payload["companies"]
    ds = [pt[0] for code in history for pt in history[code]]
    d_min, d_max = min(ds), max(ds)
    span = (datetime.strptime(d_max, "%Y-%m-%d") - datetime.strptime(d_min, "%Y-%m-%d")).days
    cutoff = (datetime.strptime(d_max, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    if span > 0 and cutoff > d_min:
        start_pct = max(0.0, min(90.0, (datetime.strptime(cutoff, "%Y-%m-%d")
                                        - datetime.strptime(d_min, "%Y-%m-%d")).days
                                     / span * 100))
    else:
        start_pct = 0.0

    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "cross"},
            "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
        },
        "legend": {
            "type": "scroll",
            "data": [f"{c['code']} {c['name']}" for c in companies],
            "top": 4, "left": "center",
            "textStyle": {"color": COLOR_TEXT, "fontFamily": CJK_FONT, "fontSize": 11},
            "icon": "roundRect", "itemWidth": 12, "itemHeight": 6, "itemGap": 12,
            "pageIconColor": COLOR_TEXT, "pageIconInactiveColor": "#5a6068",
            "pageTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
        },
        "grid": {"top": 58, "right": 24, "bottom": 60, "left": 10, "containLabel": True},
        "xAxis": {
            "type": "time", "axisLine": _axis_line(), "axisTick": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True},
            "splitLine": {"show": False},
        },
        "yAxis": {
            "type": "value", "scale": True, "name": "bp",
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
            "axisLine": _axis_line(), "splitLine": _split_line(),
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
        },
        "dataZoom": [
            {"type": "inside", "xAxisIndex": 0,
             "start": round(start_pct, 1), "end": 100},
            {"type": "slider", "xAxisIndex": 0,
             "start": round(start_pct, 1), "end": 100,
             "height": 18, "bottom": 6, "borderColor": COLOR_AXIS,
             "fillerColor": "rgba(221,186,78,0.08)",
             "handleStyle": {"color": "#ddba4e"},
             "textStyle": {"color": COLOR_TEXT, "fontSize": 9},
             "dataBackground": {"lineStyle": {"color": COLOR_AXIS},
                                "areaStyle": {"color": COLOR_SPLIT}}},
        ],
        "series": [],
    })
    for i, c in enumerate(companies):
        code, name, color = c["code"], c["name"], COLORS[i % len(COLORS)]
        opt["series"].append({
            "name": f"{code} {name}",
            "type": "line",
            "data": history.get(code, []),
            "smooth": True, "showSymbol": False, "connectNulls": True,
            "lineStyle": {"width": 1.8, "color": color},
            "itemStyle": {"color": color},
        })
    return opt
