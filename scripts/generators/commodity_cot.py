"""商品 CFTC COT 持仓 → 页面 payload + 两组 ECharts option。

五个品种：黄金 / 白银 / 铜 / WTI 原油 / 天然气（口径见 fetchers/commodity_cot.py）。
每个品种输出：
  - latest：三类持仓净头寸（万手）、周变化、近 5 年分位、总持仓
  - series：周度净头寸序列 + 对齐到 COT 日的价格序列
  - osc：净头寸周度变化的 14 周 Wilder RSI（0–100），看加仓/减仓的动能
  - 图表一「净头寸与价格」：三条净头寸折线（左轴，万手）+ 价格（右轴）
  - 图表二「持仓加速度」：三类持仓的 RSI 曲线，50 为均衡线，70/30 为强弱区

另外用五个品种的日线收盘价算四个比价锚（金银比 / 金铜比 / 金油比 / 油气比），
写成 root.ratios，供金属、能源页面的「定价锚」卡片读取。所有数值来自公开数据，
只做事实描述，不构成投资建议。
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
from fetchers.commodity_cot import MARKETS

CJK_FONT = '"Noto Sans SC", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'
PRICE_COLOR = "#58a6ff"
RSI_PERIOD = 14

# (series 字段, latest 短名, 图例名, 颜色)
GROUPS = (
    ("noncomm_net", "noncomm", "大机构净头寸（非商业）", COLOR_ACCENT),
    ("comm_net", "comm", "商业套保净头寸", "#8c939c"),
    ("nonrep_net", "nonrep", "散户净头寸（非报告）", "#f06057"),
)

NOTE = (
    "COT 为每周二持仓、周五公布的滞后数据，净头寸单位为万手（总持仓为多空合计）。"
    "非商业净头寸反映大机构方向，商业净头寸是产业套保盘，非报告净头寸近似散户；三者相加约为 0。"
    "持仓加速度为净头寸周度变化的 14 周 Wilder RSI：50 附近表示加减仓力度均衡，"
    "越高说明净头寸上行（加仓/减空）越集中，越低说明下行（减仓/加空）越集中；它是持仓动能，不预测价格。"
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


def _rsi(values: List[Optional[float]], period: int = RSI_PERIOD) -> List[Optional[float]]:
    """Wilder RSI：对净头寸的周度变化算多空力度比，输出 0–100。"""
    s = pd.Series([np.nan if v is None else float(v) for v in values], dtype="float64")
    delta = s.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    out: List[Optional[float]] = []
    for g, l in zip(avg_gain, avg_loss):
        if pd.isna(g) or pd.isna(l):
            out.append(None)
        elif l == 0:
            out.append(100.0 if g > 0 else 50.0)
        else:
            out.append(round(100 - 100 / (1 + g / l), 1))
    return out


def _close_series(df: Optional[pd.DataFrame]) -> Optional[pd.Series]:
    """把商品价格表（日期/收盘 或 date/close）转成 index=日期 的收盘价序列。"""
    if df is None or len(df) == 0:
        return None
    cols = {str(c).lower(): c for c in df.columns}
    date_col = cols.get("日期") or cols.get("date")
    close_col = cols.get("收盘") or cols.get("close")
    if date_col is None or close_col is None:
        return None
    out = pd.DataFrame({
        "date": pd.to_datetime(df[date_col], errors="coerce"),
        "close": pd.to_numeric(df[close_col], errors="coerce"),
    }).dropna()
    if out.empty:
        return None
    out = out.drop_duplicates("date", keep="last").sort_values("date")
    return out.set_index("date")["close"]


def _weekly_prices(price_df: Optional[pd.DataFrame], dates: List[str]) -> List[Optional[float]]:
    """把日线收盘价对齐到 COT 周度日期（取当日及之前 10 天内最近一个收盘）。"""
    s = _close_series(price_df)
    if s is None or not dates:
        return [None] * len(dates)
    left = pd.DataFrame({"date": pd.to_datetime(dates)})
    right = s.reset_index()
    right.columns = ["date", "close"]
    right = right.sort_values("date")
    merged = pd.merge_asof(left, right, on="date", direction="backward",
                           tolerance=pd.Timedelta("10D"))
    return [None if pd.isna(v) else round(float(v), 2) for v in merged["close"]]


def build_ratios(prices: Optional[Dict[str, pd.DataFrame]]) -> Dict[str, Any]:
    """用五个品种的日线价格算比价锚（近 5 年分位）。"""
    if not prices:
        return {}

    def ratio(num: str, den: str, den_div: float = 1.0) -> Optional[pd.Series]:
        a, b = _close_series(prices.get(num)), _close_series(prices.get(den))
        if a is None or b is None:
            return None
        joined = pd.concat([a, b / den_div], axis=1, join="inner").dropna()
        if len(joined) < 60:
            return None
        return (joined.iloc[:, 0] / joined.iloc[:, 1]).dropna()

    def metric(r: Optional[pd.Series], key: str, name: str, note: str,
               digits: int = 1) -> Optional[Dict[str, Any]]:
        if r is None or r.empty:
            return None
        last = float(r.iloc[-1])
        last_date = r.index[-1]
        cutoff = last_date - pd.Timedelta(days=5 * 365 + 2)
        recent = r[r.index >= cutoff]
        if len(recent) < 30:
            recent = r
        pct = round(float((recent <= last).mean() * 100))
        return {
            "key": key, "name": name, "value": round(last, 2),
            "display": f"{last:.{digits}f}", "percentile": pct,
            "window": "近 5 年", "as_of": last_date.strftime("%Y-%m-%d"),
            "note": note.format(v=f"{last:.{digits}f}"),
        }

    out: Dict[str, Any] = {}
    items = [
        (metric(ratio("gold", "silver"), "gold_silver", "金银比",
                "1 盎司黄金 ≈ {v} 盎司白银；越高说明白银相对黄金越便宜"), "gold_silver"),
        (metric(ratio("gold", "copper", 100.0), "gold_copper", "金铜比",
                "1 盎司黄金 ≈ {v} 磅铜（铜价折美元/磅）；越高说明增长预期偏弱、避险占优"), "gold_copper"),
        (metric(ratio("gold", "oil"), "gold_oil", "金油比",
                "1 盎司黄金 ≈ {v} 桶原油；越高通常对应避险占优或需求走弱"), "gold_oil"),
        (metric(ratio("oil", "ng"), "oil_gas", "油气比",
                "1 桶原油 ≈ {v} 百万英热天然气；越高说明天然气相对原油越便宜"), "oil_gas"),
    ]
    for m, k in items:
        if m is not None:
            out[k] = m
    return out


def _market_payload(key: str, sub: pd.DataFrame,
                    prices: Optional[Dict[str, pd.DataFrame]]) -> Dict[str, Any]:
    meta = MARKETS[key]
    sub = (sub.sort_values("date").drop_duplicates("date", keep="last")
              .reset_index(drop=True).copy())
    dates = sub["date"].astype(str).tolist()

    def ints(col: str) -> List[Optional[int]]:
        return [None if _num(v) is None else int(round(_num(v))) for v in sub[col]]

    for col in ("open_interest", "noncomm_net", "comm_net", "nonrep_net",
                "noncomm_long", "noncomm_short", "nonrep_long", "nonrep_short",
                "comm_long", "comm_short"):
        sub[col] = [None if _num(v) is None else float(_num(v)) for v in sub[col]]

    last = sub.iloc[-1]
    prev = sub.iloc[-2] if len(sub) > 1 else None

    def chg(col: str) -> Optional[int]:
        if prev is None or _num(last[col]) is None or _num(prev[col]) is None:
            return None
        return int(round(float(last[col]) - float(prev[col])))

    latest: Dict[str, Any] = {
        "date": str(last["date"]),
        "open_interest": ints("open_interest")[-1],
        "noncomm_net": ints("noncomm_net")[-1],
        "comm_net": ints("comm_net")[-1],
        "nonrep_net": ints("nonrep_net")[-1],
        "chg": {short: chg(col) for col, short, _, _ in GROUPS},
        "percentile": {
            short: _rank([v for v in sub[col].tolist() if v is not None], _num(last[col]))
            for col, short, _, _ in GROUPS
        },
        "weeks": len(sub),
        "chg_wan": {},
    }
    latest["chg"]["open_interest"] = chg("open_interest")
    latest["chg_wan"] = {}
    for col, short, _, _ in GROUPS:
        latest[f"{short}_wan"] = _wan(_num(last[col]))
        latest["chg_wan"][short] = _wan(latest["chg"].get(short))
    latest["open_interest_wan"] = _wan(_num(last["open_interest"]))
    latest["chg_wan"]["open_interest"] = _wan(latest["chg"].get("open_interest"))

    net_series = {col: ints(col) for col, _, _, _ in GROUPS}
    osc = {
        "period": RSI_PERIOD,
        "dates": dates,
    }
    for col, short, _, _ in GROUPS:
        vals = _rsi(sub[col].tolist())
        osc[short] = vals
    osc["latest"] = {short: (osc[short][-1] if osc[short] else None) for _, short, _, _ in GROUPS}

    series = {
        "dates": dates,
        "open_interest": ints("open_interest"),
        "noncomm_long": ints("noncomm_long"),
        "noncomm_short": ints("noncomm_short"),
        "price": _weekly_prices(prices.get(key) if prices else None, dates),
        **net_series,
    }
    return {
        "key": key,
        "name": meta["name"],
        "contract": meta["contract"],
        "venue": meta["venue"],
        "price_unit": meta["price_unit"],
        "as_of": dates[-1],
        "latest": latest,
        "series": series,
        "osc": osc,
        "note": NOTE,
    }


def build(df: pd.DataFrame, prices: Optional[Dict[str, pd.DataFrame]] = None,
          updated: Optional[str] = None) -> Dict[str, Any]:
    """把五品种 COT 合并表压成页面 payload（markets + ratios）。"""
    if df is None or df.empty or "key" not in df.columns:
        raise ValueError("COT 数据为空")
    df = df.copy()
    df["date"] = df["date"].astype(str)
    markets: Dict[str, Any] = {}
    for key in MARKETS:
        sub = df[df["key"] == key]
        if sub.empty:
            continue
        markets[key] = _market_payload(key, sub, prices)
    if not markets:
        raise ValueError("COT 数据不含目标品种")
    return {
        "as_of": max(m["as_of"] for m in markets.values()),
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "source": "CFTC Commitments of Traders · Legacy Futures Only（COMEX / NYMEX）",
        "markets": markets,
        "ratios": build_ratios(prices),
        "note": NOTE,
    }


def _zoom(total: int) -> List[Dict[str, Any]]:
    """默认展示近两年（约 104 周），保留全量缩放。"""
    start = max(0, round(100 - 10400 / total)) if total > 104 else 0
    return [
        {"type": "inside", "xAxisIndex": 0, "start": start, "end": 100},
        {"type": "slider", "xAxisIndex": 0, "start": start, "end": 100,
         "height": 16, "bottom": 6, "borderColor": COLOR_AXIS,
         "fillerColor": "rgba(221,186,78,0.08)",
         "handleStyle": {"color": COLOR_ACCENT},
         "textStyle": {"color": COLOR_TEXT, "fontSize": 9},
         "dataBackground": {"lineStyle": {"color": COLOR_AXIS},
                            "areaStyle": {"color": COLOR_SPLIT}}},
    ]


def position_chart(payload: Dict[str, Any]) -> Dict[str, Any]:
    """净头寸（左轴，万手）+ 价格（右轴）双轴图。"""
    s = payload["series"]
    dates = s["dates"]
    price = s.get("price") or []
    has_price = any(v is not None for v in price)
    price_name = f"{payload['name']}价格"
    unit = payload["price_unit"]

    opt = _base_option()
    names = [name for _, _, name, _ in GROUPS] + ([price_name] if has_price else [])
    tooltip_fmt = "{b}" + "".join(
        f"<br/>{{a{i}}}：{{c{i}}} 万手" for i in range(len(GROUPS))
    )
    if has_price:
        tooltip_fmt += f"<br/>{{a{len(GROUPS)}}}：{{c{len(GROUPS)}}} {unit}"

    opt.update({
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "cross"},
            "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
            "formatter": tooltip_fmt,
        },
        "legend": {
            "data": names, "top": 4, "left": "center",
            "textStyle": {"color": COLOR_TEXT, "fontFamily": CJK_FONT, "fontSize": 11},
            "icon": "roundRect", "itemWidth": 12, "itemHeight": 6, "itemGap": 14,
        },
        "grid": {"top": 52, "right": 62, "bottom": 58, "left": 10, "containLabel": True},
        "xAxis": {
            "type": "category", "data": dates, "boundaryGap": False,
            "axisLine": _axis_line(), "axisTick": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True},
            "splitLine": {"show": False},
        },
        "yAxis": [
            {"type": "value", "scale": True, "name": "万手",
             "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
             "axisLine": _axis_line(), "splitLine": _split_line(),
             "axisLabel": {"color": COLOR_TEXT, "fontSize": 10}},
        ],
        "dataZoom": _zoom(len(dates)),
        "series": [],
    })
    for i, (key, _, name, color) in enumerate(GROUPS):
        item: Dict[str, Any] = {
            "name": name, "type": "line", "yAxisIndex": 0,
            "data": [_wan(v) for v in s[key]],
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

    if has_price:
        opt["yAxis"].append({
            "type": "value", "scale": True, "name": unit, "position": "right",
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
            "axisLine": _axis_line(), "splitLine": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
        })
        opt["series"].append({
            "name": price_name, "type": "line", "yAxisIndex": 1,
            "data": price, "smooth": True, "showSymbol": False, "connectNulls": True,
            "lineStyle": {"width": 1.8, "color": PRICE_COLOR},
            "itemStyle": {"color": PRICE_COLOR},
        })
    return opt


def osc_chart(payload: Dict[str, Any]) -> Dict[str, Any]:
    """持仓加速度：三类持仓的 14 周 Wilder RSI（0–100）。"""
    osc = payload["osc"]
    names = [name for _, _, name, _ in GROUPS]
    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "cross"},
            "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
            "formatter": "{b}<br/>{a0}：{c0}<br/>{a1}：{c1}<br/>{a2}：{c2}",
        },
        "legend": {
            "data": names, "top": 4, "left": "center",
            "textStyle": {"color": COLOR_TEXT, "fontFamily": CJK_FONT, "fontSize": 11},
            "icon": "roundRect", "itemWidth": 12, "itemHeight": 6, "itemGap": 14,
        },
        "grid": {"top": 50, "right": 22, "bottom": 50, "left": 10, "containLabel": True},
        "xAxis": {
            "type": "category", "data": osc["dates"], "boundaryGap": False,
            "axisLine": _axis_line(), "axisTick": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True},
            "splitLine": {"show": False},
        },
        "yAxis": {
            "type": "value", "min": 0, "max": 100, "interval": 25,
            "axisLine": _axis_line(), "splitLine": _split_line(),
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
        },
        "dataZoom": _zoom(len(osc["dates"])),
        "series": [],
    })
    for i, (_, short, name, color) in enumerate(GROUPS):
        item: Dict[str, Any] = {
            "name": name, "type": "line", "data": osc[short],
            "smooth": True, "showSymbol": False, "connectNulls": False,
            "lineStyle": {"width": 2 if i == 0 else 1.6, "color": color},
            "itemStyle": {"color": color},
        }
        if i == 0:
            item["markLine"] = {
                "silent": True, "symbol": "none",
                "data": [{"yAxis": 50}],
                "lineStyle": {"color": "#414a55", "type": "dashed", "width": 1},
                "label": {"show": False},
            }
            item["markArea"] = {
                "silent": True,
                "data": [
                    [{"yAxis": 70, "itemStyle": {"color": "rgba(240,96,87,0.06)"}},
                     {"yAxis": 100}],
                    [{"yAxis": 0, "itemStyle": {"color": "rgba(70,191,136,0.07)"}},
                     {"yAxis": 30}],
                ],
            }
        opt["series"].append(item)
    return opt


def chart_options(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {"position": position_chart(payload), "osc": osc_chart(payload)}
