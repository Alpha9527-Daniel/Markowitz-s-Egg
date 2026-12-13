"""指数速览：把分时/日线压成卡片摘要 + 两张 ECharts option。

卡片上只留「点位 + 涨跌 + 一条当日走势」，所以这里把 239 个分钟点降采样到
约 120 点再画 SVG——200px 宽的缩略图用不到更多点，HTML 也能小一半。
详情页的两张图是独立 option 文件，交给全站 charts.js 按需加载。

口径约定：
- 涨跌相对「昨收」，昨收取日线里严格早于分时交易日的最后一根收盘。
- 涨红跌绿（A 股惯例），与站点其它图表同一套 token。
- 详情页分时图不再画均价线：新浪指数分时没有可靠均价，硬算 VWAP 会得到
  与行情软件不一致的数，宁可不画。
"""
from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from generators.chart_gen import (
    COLOR_ACCENT, COLOR_AXIS, COLOR_DOWN, COLOR_INK_2, COLOR_SPLIT,
    COLOR_SURFACE, COLOR_TEXT, COLOR_UP, _axis_line, _split_line,
)
from utils.json_io import write_json

CJK_FONT = '"Noto Sans SC", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'

SPARK_W, SPARK_H = 200.0, 56.0
SPARK_PAD_X, SPARK_PAD_Y = 2.0, 5.0
SPARK_POINTS = 120


def _num(v: Any) -> Optional[float]:
    try:
        if v is None or pd.isna(v):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _downsample(values: List[float], target: int = SPARK_POINTS) -> List[float]:
    """等距降采样，始终保留最后一个点（收盘价必须落在右侧边缘）。"""
    n = len(values)
    if n <= target:
        return values
    step = (n - 1) / (target - 1)
    out = [values[int(round(i * step))] for i in range(target - 1)]
    out.append(values[-1])
    return out


def _spark(values: List[float], prev_close: float) -> Dict[str, Any]:
    """把收盘序列画成 200×56 的 path：折线 + 面积 + 昨收虚线 + 末点坐标。"""
    pts = _downsample(values)
    lo = min(min(pts), prev_close)
    hi = max(max(pts), prev_close)
    if hi - lo < 1e-9:                      # 全天一条直线时给个最小值域，避免除零
        hi, lo = hi + 1, lo - 1
    span = hi - lo
    usable_w = SPARK_W - 2 * SPARK_PAD_X
    usable_h = SPARK_H - 2 * SPARK_PAD_Y

    def _y(v: float) -> float:
        return round(SPARK_PAD_Y + (hi - v) / span * usable_h, 2)

    xs = [round(SPARK_PAD_X + i * usable_w / max(1, len(pts) - 1), 2)
          for i in range(len(pts))]
    ys = [_y(v) for v in pts]
    line = "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in zip(xs, ys))
    bottom = SPARK_H
    area = f"{line} L{xs[-1]:.2f},{bottom:.1f} L{xs[0]:.2f},{bottom:.1f} Z"
    return {
        "line": line,
        "area": area,
        "base_y": _y(prev_close),
        "last_x": xs[-1],
        "last_y": ys[-1],
        "t0": "09:30",
        "t1": "11:30",
        "t2": "15:00",
    }


def _daily_stats(daily: pd.DataFrame, day: str) -> Dict[str, Optional[float]]:
    """从日线里取当日 OHLC 与前收；缺当日行时返回空 dict 由分时兜底。"""
    if daily is None or daily.empty:
        return {}
    rows = daily[daily["date"].astype(str) <= day]
    if rows.empty:
        return {}
    today = rows.iloc[-1]
    before = rows.iloc[:-1]
    prev = _num(before.iloc[-1]["close"]) if len(before) else None
    return {
        "open": _num(today.get("open")),
        "high": _num(today.get("high")),
        "low": _num(today.get("low")),
        "close": _num(today.get("close")),
        "prev_close": prev,
    }


def _nice_bounds(lo: float, hi: float, target: int = 4) -> tuple[float, float]:
    """把轴范围扩到 1/2/2.5/5×10^k 的刻度上，避免 3600.93 这种毛边标签。"""
    if hi <= lo:
        hi, lo = lo + 1.0, lo - 1.0
    raw = (hi - lo) / max(1, target)
    exp = math.floor(math.log10(raw)) if raw > 0 else 0
    base = raw / (10 ** exp) if exp else raw
    step = 10 ** exp
    for cand in (1, 2, 2.5, 5, 10):
        if base <= cand:
            step = cand * (10 ** exp)
            break
    return math.floor(lo / step) * step, math.ceil(hi / step) * step


def _perf(closes: List[float]) -> Dict[str, Optional[float]]:
    """区间涨跌幅：按交易日回溯 1/5/20/60 个点，最后一个点为最新。"""
    out: Dict[str, Optional[float]] = {}
    if len(closes) < 2:
        return {"1d": None, "5d": None, "20d": None, "60d": None}
    last = closes[-1]
    for label, back in (("1d", 1), ("5d", 5), ("20d", 20), ("60d", 60)):
        idx = len(closes) - 1 - back
        base = closes[max(0, idx)]
        out[label] = round((last / base - 1) * 100, 2) if base else None
    return out


def build_one(item: Dict[str, str], minute: pd.DataFrame,
              daily: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """一只指数 → 卡片摘要。分时缺失时退化用日线收盘，连收盘都没有就放弃。"""
    if minute is None or minute.empty:
        return None
    day = str(minute["time"].iloc[0])[:10]
    times = [str(t)[11:16] for t in minute["time"]]
    if times:
        times[0] = "09:30"                  # 首根是 09:30–09:31 的收盘，标 09:30 更符合看盘习惯
    prices = [_num(v) for v in minute["close"]]
    vols = [_num(v) or 0 for v in minute["volume"]]

    stats = _daily_stats(daily, day)
    close = stats.get("close") or prices[-1]
    prev_close = stats.get("prev_close")
    if prev_close is None:
        prev_close = prices[0]
    if not close or not prev_close:
        return None

    high = stats.get("high") or max(prices)
    low = stats.get("low") or min(prices)
    open_ = stats.get("open") or prices[0]
    amount = float(pd.to_numeric(minute["amount"], errors="coerce").fillna(0).sum())
    chg = close - prev_close
    chg_pct = chg / prev_close * 100 if prev_close else 0.0
    amplitude = (high - low) / prev_close * 100 if prev_close else 0.0

    daily_rows: List[Dict[str, Any]] = []
    if daily is not None and not daily.empty:
        tail = daily[daily["date"].astype(str) <= day].tail(60)
        daily_rows = [{"date": str(r["date"]), "close": _num(r["close"])}
                      for _, r in tail.iterrows() if _num(r["close"]) is not None]

    return {
        "key": item["key"], "symbol": item["symbol"], "code": item["code"],
        "name": item["name"], "short": item["short"],
        "date": day, "time": times[-1] if times else "15:00",
        "close": round(close, 2),
        "prev_close": round(prev_close, 2),
        "chg": round(chg, 2),
        "chg_pct": round(chg_pct, 2),
        "open": round(open_, 2),
        "high": round(high, 2),
        "low": round(low, 2),
        "amount": round(amount, 0),
        "amount_yi": round(amount / 1e8, 0),
        "amplitude": round(amplitude, 2),
        "up": chg >= 0,
        "spark": _spark(prices, prev_close),
        "perf": _perf([r["close"] for r in daily_rows] or prices),
        "minute": {"times": times, "prices": [round(p, 3) for p in prices],
                   "volumes": [round(v, 0) for v in vols]},
        "daily": daily_rows,
    }


def intraday_option(it: Dict[str, Any]) -> Dict[str, Any]:
    """当日分时：上格价格线 + 下格成交量，共享时间轴。"""
    main, sub = COLOR_UP if it["up"] else COLOR_DOWN, COLOR_DOWN if it["up"] else COLOR_UP
    prices = it["minute"]["prices"]
    lo, hi = _nice_bounds(min(min(prices), it["prev_close"]),
                          max(max(prices), it["prev_close"]))
    vols = it["minute"]["volumes"]
    # 收盘集合竞价那根量常是平时的几十倍，按 97 分位封顶把下方量柱撑开
    vol_cap = sorted(vols)[int(len(vols) * 0.97)] if vols else None
    return {
        "animation": False,
        "backgroundColor": "transparent",
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": COLOR_SURFACE, "borderColor": COLOR_AXIS,
            "borderWidth": 1, "padding": [6, 10],
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
            "formatter": "{b}<br/>{a0}：{c0}",
            "axisPointer": {"type": "line", "lineStyle": {"color": COLOR_AXIS}},
        },
        "grid": [
            {"top": 18, "left": 10, "right": 18, "height": "62%", "containLabel": True},
            {"top": "80%", "left": 10, "right": 18, "height": "15%", "containLabel": True},
        ],
        "xAxis": [
            {"type": "category", "data": it["minute"]["times"], "boundaryGap": False,
             "axisLine": _axis_line(), "axisTick": {"show": False},
             "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "interval": 0,
                           "formatter": "market-clock",
                           "fontFamily": CJK_FONT, "margin": 10}},
            {"type": "category", "data": it["minute"]["times"], "gridIndex": 1,
             "boundaryGap": False, "axisLine": _axis_line(), "axisTick": {"show": False},
             "axisLabel": {"show": False}},
        ],
        "yAxis": [
            {"scale": True, "min": lo, "max": hi,
             "splitNumber": 4, "axisLine": {"show": False}, "axisTick": {"show": False},
             "splitLine": _split_line(),
             "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "margin": 8}},
            {"gridIndex": 1, "splitNumber": 2, "max": vol_cap, "axisLine": {"show": False},
             "axisTick": {"show": False}, "axisLabel": {"show": False},
             "splitLine": {"show": False}},
        ],
        "series": [
            {"name": "点位", "type": "line", "data": prices, "showSymbol": False,
             "lineStyle": {"width": 1.6, "color": main},
             "itemStyle": {"color": main},
             "areaStyle": {"color": main, "opacity": 0.10},
             "markLine": {"silent": True, "symbol": "none",
                          "lineStyle": {"color": COLOR_ACCENT, "type": "dashed", "width": 1},
                          "label": {"show": False},
                          "data": [{"yAxis": it["prev_close"]}]}},
            {"name": "成交量", "type": "bar", "xAxisIndex": 1, "yAxisIndex": 1,
             "data": it["minute"]["volumes"],
             "itemStyle": {"color": "#8c939c", "opacity": 0.45},
             "tooltip": {"show": False}},
        ],
    }


def daily_option(it: Dict[str, Any]) -> Dict[str, Any]:
    """近 60 个交易日收盘走势：点位少，用折线+面积，标出最新点。"""
    rows = it.get("daily") or []
    main = COLOR_UP if it["up"] else COLOR_DOWN
    closes = [r["close"] for r in rows]
    lo, hi = _nice_bounds(min(closes), max(closes)) if closes else (0, 1)
    return {
        "animation": False,
        "backgroundColor": "transparent",
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": COLOR_SURFACE, "borderColor": COLOR_AXIS,
            "borderWidth": 1, "padding": [6, 10],
            "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
            "formatter": "{b}<br/>收盘：{c}",
        },
        "grid": {"top": 16, "left": 10, "right": 18, "bottom": 26, "containLabel": True},
        "xAxis": {"type": "category", "data": [r["date"] for r in rows],
                  "boundaryGap": False, "axisLine": _axis_line(),
                  "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "interval": 14,
                                "fontFamily": CJK_FONT, "margin": 10}},
        "yAxis": {"scale": True, "min": lo, "max": hi, "splitNumber": 4,
                  "axisLine": {"show": False}, "axisTick": {"show": False},
                  "splitLine": _split_line(),
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "margin": 8}},
        "series": [{
            "name": "收盘", "type": "line", "data": [r["close"] for r in rows],
            "showSymbol": False, "smooth": False,
            "lineStyle": {"width": 1.6, "color": main},
            "itemStyle": {"color": main},
            "areaStyle": {"color": main, "opacity": 0.10},
            "markPoint": {"symbol": "circle", "symbolSize": 6,
                          "itemStyle": {"color": main},
                          "label": {"show": False},
                          "data": [{"coord": [len(rows) - 1, rows[-1]["close"]]}] if rows else []},
        }],
    }


def build(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """四个指数的抓取结果 → data/index-quotes.json 的 payload（保持 INDEXES 顺序）。"""
    indices: Dict[str, Any] = {}
    order: List[str] = []
    for row in rows:
        item = row["meta"]
        it = build_one(item, row["minute"], row["daily"])
        if it is None:
            continue
        indices[item["key"]] = it
        order.append(item["key"])
    dates = [indices[k]["date"] for k in order]
    return {
        "as_of": max(dates) if dates else "",
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source": "新浪财经 · 指数 1 分钟分时 / 日线",
        "note": ("分时取最近交易日 1 分钟收盘，涨跌相对昨收；"
                 "盘中运行时最后一天尚未收盘，收盘后数据才稳定。"),
        "order": order,
        "indices": indices,
    }


def write_outputs(payload: Dict[str, Any], data_path: Path, charts_dir: Path) -> List[Path]:
    """写每只指数的两张 option 与卡片数据，返回写出的文件清单。"""
    written: List[Path] = []
    charts_dir = Path(charts_dir) / "equity" / "index"
    charts_dir.mkdir(parents=True, exist_ok=True)
    for key in payload["order"]:
        it = payload["indices"][key]
        written.append(write_json(charts_dir / f"{key}-intraday.json", intraday_option(it)))
        written.append(write_json(charts_dir / f"{key}-daily.json", daily_option(it)))
    # 卡片不需要完整分时/日线数组：图表数据已经落到 option 里，避免首屏 JSON 翻倍
    for it in payload["indices"].values():
        it.pop("minute", None)
        it.pop("daily", None)
    written.insert(0, write_json(Path(data_path), payload))
    return written
