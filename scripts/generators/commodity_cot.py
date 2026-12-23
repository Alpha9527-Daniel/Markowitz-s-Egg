"""商品 CFTC COT 持仓 → 页面 payload + 两组 ECharts option。

五个品种：黄金 / 白银 / 铜 / WTI 原油 / 天然气（口径见 fetchers/commodity_cot.py）。
每个品种输出：
  - latest：三类持仓净头寸（万手）、周变化、近 5 年分位、总持仓
  - series：周度净头寸序列 + 对齐到 COT 日的周度价格（收盘序列 + 周 K 线 OHLC）
  - osc：净头寸 1 周 / 1 月（4 周）变化的 14 周 Wilder RSI（0–100），看加仓/减仓动能
  - 图表一「净头寸与价格」：三条净头寸均为实线（颜色区分，左轴，万手）+
    价格周度蜡烛图（红涨绿跌，右轴，退到背景层）
  - 图表二「持仓加速度」：两种变化口径（1 周 / 1 月）的 RSI，50 均衡线、70/30 强弱区，
    与上图共用 grid 与时间轴并联动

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
PRICE_AXIS_COLOR = "#8fb7dd"
CANDLE_UP = "#e2574c"
CANDLE_DOWN = "#3fa97a"
RSI_PERIOD = 14

# RSI 的变化口径：(内部键, 标签, 间隔周数)。1 月按 4 周计
RSI_DIMS = (
    ("week", "1 周", 1),
    ("month", "1 月", 4),
)

# 两张图共用同一套 grid，保证时间轴逐日上下对齐
GRID = {"top": 38, "right": 60, "bottom": 60, "left": 56, "containLabel": False}

# 三条净头寸都用实线，只靠颜色与线宽区分（价格改用蜡烛图，不再需要线型编码）
STYLES = {
    "noncomm": {"line": 2.2, "type": "solid"},
    "comm": {"line": 1.7, "type": "solid"},
    "nonrep": {"line": 1.8, "type": "solid"},
}

# (series 字段, latest 短名, 图例名, 颜色)
GROUPS = (
    ("noncomm_net", "noncomm", "大机构净头寸（非商业）", COLOR_ACCENT),
    ("comm_net", "comm", "商业套保净头寸", "#9aa6b2"),
    ("nonrep_net", "nonrep", "散户净头寸（非报告）", "#f06057"),
)

NOTE = (
    "COT 为每周二持仓、周五公布的滞后数据，净头寸单位为万手（总持仓为多空合计）。"
    "非商业净头寸反映大机构方向，商业净头寸是产业套保盘，非报告净头寸近似散户；三者相加约为 0。"
    "净头寸占总持仓比重（净头寸 ÷ 总持仓）与近 3 年（156 周）滚动 z-score 是作者衍生指标："
    "原始字段来自 CFTC，占比与标准化由本站计算，只用于跨品种/跨时间比较，不是 CFTC 口径。"
    "持仓加速度为净头寸变化的 14 周 Wilder RSI，可选 1 周变化或 1 月（4 周）变化两种口径："
    "50 附近表示加减仓力度均衡，越高说明净头寸上行（加仓/减空）越集中，"
    "越低说明下行（减仓/加空）越集中；它是持仓动能，不预测价格。"
)

ZSCORE_WEEKS = 156  # 3 年滚动窗口


def _pct_oi(values: List[Optional[float]], oi: List[Optional[float]],
            oi_wan: bool = False) -> List[Optional[float]]:
    """净头寸 ÷ 总持仓 × 100（%）；总持仓缺失或为 0 时留空。"""
    out: List[Optional[float]] = []
    for net, total in zip(values, oi):
        if net is None or total in (None, 0):
            out.append(None)
        else:
            out.append(round(net / total * 100, 2))
    return out


def _zscore(values: List[Optional[float]], window: int = ZSCORE_WEEKS) -> Optional[float]:
    """最新值相对近 window 周均值/标准差的 z-score（ddof=0），样本不足 26 周不计算。"""
    s = pd.Series([np.nan if v is None else float(v) for v in values], dtype="float64").dropna()
    if len(s) < 26:
        return None
    tail = s.tail(window)
    std = tail.std(ddof=0)
    if not std or np.isnan(std) or std == 0:
        return None
    return round(float((s.iloc[-1] - tail.mean()) / std), 2)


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


def _rsi(values: List[Optional[float]], period: int = RSI_PERIOD,
         change: int = 1) -> List[Optional[float]]:
    """Wilder RSI：对净头寸的 change 周变化算多空力度比，输出 0–100。"""
    s = pd.Series([np.nan if v is None else float(v) for v in values], dtype="float64")
    delta = s.diff(change)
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


def _ohlc_frame(df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
    """日线 OHLC 表（index=日期）。没有开高低列时用收盘价兜底成一字线。"""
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
    })
    for name, keys in (("open", ("open", "开盘")), ("high", ("high", "最高")),
                       ("low", ("low", "最低"))):
        col = next((cols[k] for k in keys if k in cols), None)
        out[name] = pd.to_numeric(df[col], errors="coerce") if col is not None else np.nan
    out = out.dropna(subset=["date", "close"])
    if out.empty:
        return None
    out = out.drop_duplicates("date", keep="last").sort_values("date").set_index("date")
    out["open"] = out["open"].fillna(out["close"])
    out["high"] = out[["high", "open", "close"]].max(axis=1)
    out["low"] = out[["low", "open", "close"]].min(axis=1)
    return out[["open", "high", "low", "close"]]


def _weekly_candles(price_df: Optional[pd.DataFrame],
                    dates: List[str]) -> tuple[List[Optional[List[float]]], List[Optional[float]]]:
    """把日线 OHLC 聚合成对齐到 COT 周度日期的周 K（ECharts 顺序 open, close, low, high）。

    一周窗口取「COT 日往前 6 天到当天」（周三至周二共 7 天，含两端）：开=首日开，
    高=周内最高，低=周内最低，收=末日收。窗口内没有成交时回退到近 10 天最近收盘的一字线。
    """
    f = _ohlc_frame(price_df)
    if f is None or not dates:
        return [None] * len(dates), [None] * len(dates)
    candles: List[Optional[List[float]]] = []
    closes: List[Optional[float]] = []
    for d in dates:
        ts = pd.Timestamp(d)
        win = f.loc[(f.index >= ts - pd.Timedelta(days=6)) & (f.index <= ts)]
        if win.empty:
            prev = f.loc[f.index <= ts]
            if not prev.empty and (ts - prev.index[-1]) <= pd.Timedelta(days=10):
                c = round(float(prev["close"].iloc[-1]), 2)
                candles.append([c, c, c, c])
                closes.append(c)
            else:
                candles.append(None)
                closes.append(None)
            continue
        o = round(float(win["open"].iloc[0]), 2)
        h = round(float(win["high"].max()), 2)
        l = round(float(win["low"].min()), 2)
        c = round(float(win["close"].iloc[-1]), 2)
        candles.append([o, c, l, h])
        closes.append(c)
    return candles, closes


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

    # 标准化口径（作者衍生指标）：净头寸 ÷ 总持仓 ×100，以及该占比的 3 年滚动 z-score。
    # 原始净头寸随总持仓规模膨胀，跨品种比较（黄金 vs 铜）和跨时间比较都失真；
    # 占比消掉规模，z-score 再消掉品种自身波动的量纲。
    oi_list = sub["open_interest"].tolist()
    latest["net_oi_pct"] = {}
    latest["zscore"] = {}
    for col, short, _, _ in GROUPS:
        ratio = _pct_oi(sub[col].tolist(), oi_list)
        latest["net_oi_pct"][short] = ratio[-1] if ratio else None
        latest["zscore"][short] = _zscore(ratio, ZSCORE_WEEKS)
    latest["zscore_weeks"] = ZSCORE_WEEKS

    net_series = {col: ints(col) for col, _, _, _ in GROUPS}
    osc: Dict[str, Any] = {"period": RSI_PERIOD}
    for dim, _, change in RSI_DIMS:
        dim_payload: Dict[str, Any] = {"change": change, "dates": dates, "latest": {}}
        for col, short, _, _ in GROUPS:
            vals = _rsi(sub[col].tolist(), change=change)
            dim_payload[short] = vals
            dim_payload["latest"][short] = vals[-1] if vals else None
        osc[dim] = dim_payload

    candles, price_series = _weekly_candles(prices.get(key) if prices else None, dates)
    series = {
        "dates": dates,
        "open_interest": ints("open_interest"),
        "noncomm_long": ints("noncomm_long"),
        "noncomm_short": ints("noncomm_short"),
        "price": price_series,
        "candles": candles,
        **net_series,
    }
    latest["price"] = next((v for v in reversed(price_series) if v is not None), None)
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
        "derived": {
            "net_oi_pct": "净头寸 ÷ 总持仓 × 100（%）",
            "zscore": f"净头寸占比相对近 {ZSCORE_WEEKS} 周（约 3 年）均值偏离的标准差倍数",
            "publisher": "作者衍生指标（原始数据来自 CFTC）",
        },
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


def _cross_tooltip() -> Dict[str, Any]:
    """只保留十字线、不弹说明浮层（浮层会遮挡 K 线与持仓线）。"""
    return {
        "trigger": "axis",
        "showContent": False,
        "axisPointer": {
            "type": "cross",
            "lineStyle": {"color": "#4b5561", "type": "dashed", "width": 1},
            "crossStyle": {"color": "#4b5561", "type": "dashed", "width": 1},
            "label": {"show": False},
        },
    }


def _x_axis(dates: List[str]) -> Dict[str, Any]:
    return {
        "type": "category", "data": dates, "boundaryGap": False,
        "axisLine": _axis_line(), "axisTick": {"show": False},
        "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True, "margin": 10},
        "splitLine": {"show": False},
        "axisPointer": {"label": {"show": False}},
    }


def position_chart(payload: Dict[str, Any]) -> Dict[str, Any]:
    """净头寸（左轴，万手）+ 周度价格蜡烛图（右轴）双轴图。

    三条净头寸都用实线（颜色 + 线宽区分）；价格用周 K 蜡烛图（红涨绿跌）退到背景层，
    右轴刻度染蓝，图例由模板用同款线型 / K 线样本渲染。
    """
    s = payload["series"]
    dates = s["dates"]
    candles = s.get("candles") or [None] * len(dates)
    has_price = any(v is not None for v in candles)
    price_name = f"{payload['name']}价格"
    unit = payload["price_unit"]

    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": _cross_tooltip(),
        "grid": dict(GRID),
        "xAxis": _x_axis(dates),
        "yAxis": [
            {"type": "value", "scale": True, "name": "万手", "nameGap": 12,
             "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
             "axisLine": {"show": True, "lineStyle": {"color": COLOR_AXIS}},
             "axisTick": {"show": False},
             "splitLine": {"lineStyle": {"color": COLOR_SPLIT}},
             "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "margin": 8},
             "axisPointer": {"label": {"show": False}}},
        ],
        "dataZoom": _zoom(len(dates)),
        "series": [],
    })
    for i, (key, short, name, color) in enumerate(GROUPS):
        style = STYLES[short]
        item: Dict[str, Any] = {
            "name": name, "type": "line", "yAxisIndex": 0,
            "data": [_wan(v) for v in s[key]],
            "smooth": True, "showSymbol": False, "connectNulls": True,
            "z": 3,
            "lineStyle": {"width": style["line"], "color": color, "type": style["type"]},
            "itemStyle": {"color": color},
            "emphasis": {"focus": "series", "lineStyle": {"width": style["line"] + 0.6}},
        }
        if i == 0:
            item["markLine"] = {
                "silent": True, "symbol": "none",
                "data": [{"yAxis": 0}],
                "lineStyle": {"color": "#4b5561", "type": "dashed", "width": 1},
                "label": {"show": False},
            }
        opt["series"].append(item)

    if has_price:
        opt["yAxis"].append({
            "type": "value", "scale": True, "name": unit, "nameGap": 12,
            "position": "right",
            "nameTextStyle": {"color": PRICE_AXIS_COLOR, "fontSize": 10},
            "axisLine": {"show": True, "lineStyle": {"color": "rgba(88,166,255,0.38)"}},
            "axisTick": {"show": False},
            "splitLine": {"show": False},
            "axisLabel": {"color": PRICE_AXIS_COLOR, "fontSize": 10, "margin": 8},
            "axisPointer": {"label": {"show": False}},
        })
        opt["series"].append({
            "name": price_name, "type": "candlestick", "yAxisIndex": 1,
            "data": candles, "z": 2, "barMaxWidth": 9,
            "itemStyle": {
                "color": CANDLE_UP, "color0": CANDLE_DOWN,
                "borderColor": CANDLE_UP, "borderColor0": CANDLE_DOWN,
                "borderWidth": 1,
            },
            "emphasis": {"itemStyle": {"borderWidth": 1.4}},
        })
    return opt


def osc_chart(payload: Dict[str, Any], dim: str = "week") -> Dict[str, Any]:
    """持仓加速度：三类持仓的 14 周 Wilder RSI（0–100），dim=week|month。

    与净头寸图共用 grid、时间轴和 dataZoom 区间；由页面把两张图连到同一 group，
    十字线与缩放可以上下同步。
    """
    osc_root = payload["osc"]
    osc = osc_root.get(dim) or osc_root["week"]
    dates = osc["dates"]
    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": _cross_tooltip(),
        "grid": dict(GRID),
        "xAxis": _x_axis(dates),
        "yAxis": {
            "type": "value", "min": 0, "max": 100, "interval": 25,
            "name": "RSI", "nameGap": 12,
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10},
            "axisLine": {"show": True, "lineStyle": {"color": COLOR_AXIS}},
            "axisTick": {"show": False},
            "splitLine": {"lineStyle": {"color": COLOR_SPLIT}},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "margin": 8},
            "axisPointer": {"label": {"show": False}},
        },
        "dataZoom": _zoom(len(dates)),
        "series": [],
    })
    for i, (_, short, name, color) in enumerate(GROUPS):
        style = STYLES[short]
        item: Dict[str, Any] = {
            "name": name, "type": "line", "data": osc[short],
            "smooth": True, "showSymbol": False, "connectNulls": False,
            "lineStyle": {"width": style["line"], "color": color, "type": style["type"]},
            "itemStyle": {"color": color},
            "emphasis": {"focus": "series", "lineStyle": {"width": style["line"] + 0.6}},
        }
        if i == 0:
            item["markLine"] = {
                "silent": True, "symbol": "none",
                "data": [{"yAxis": 50}],
                "lineStyle": {"color": "#4b5561", "type": "dashed", "width": 1},
                "label": {"show": True, "formatter": "50 均衡", "position": "insideEndTop",
                          "color": COLOR_TEXT, "fontSize": 9},
            }
            item["markArea"] = {
                "silent": True,
                "data": [
                    [{"yAxis": 70, "name": "偏强",
                      "itemStyle": {"color": "rgba(240,96,87,0.055)"},
                      "label": {"show": True, "position": "insideTopLeft",
                                "color": "#f06057", "fontSize": 9.5,
                                "padding": [4, 0, 0, 6]}},
                     {"yAxis": 100}],
                    [{"yAxis": 0, "name": "偏弱",
                      "itemStyle": {"color": "rgba(70,191,136,0.065)"},
                      "label": {"show": True, "position": "insideBottomLeft",
                                "color": "#46bf88", "fontSize": 9.5,
                                "padding": [0, 0, 4, 6]}},
                     {"yAxis": 30}],
                ],
            }
        opt["series"].append(item)
    return opt


def chart_options(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {
        "position": position_chart(payload),
        "osc": osc_chart(payload, "week"),
        "osc_month": osc_chart(payload, "month"),
    }
