"""美债收益率曲线与信用利差长历史（FRED）。

数据源（均为 FRED CSV，免 key）：
  DGS2 / DGS5 / DGS10 / DGS30   美债 2/5/10/30 年到期收益率
  BAA10Y                        Moody's Baa 公司债收益率 − 10Y 国债（1986 起的长历史信用利差）
  BAMLC0A0CM / BAMLH0A0HYM2     美银美国投资级 / 高收益公司债期权调整利差（OAS，FRED 仅近 3 年）

为什么不是中国信用利差长历史：中债 AA 中票曲线接口只开放近 3 个月。
这里用美国信用利差做「长历史」补充，两套口径分开标注，不混成一条线。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from fetchers.rates_data import fetch_fred
from utils.chart_series import thin_option
from utils.json_io import write_json

TENORS = (("DGS2", "2Y"), ("DGS5", "5Y"), ("DGS10", "10Y"), ("DGS30", "30Y"))
CURVE_WINDOW_DAYS = 2520   # 图：近 10 年
PCT_WINDOW_DAYS = 2520     # 分位：近 10 年
LONG_START = "1990-01-01"

COLORS = {"2Y": "#8fb7dd", "5Y": "#9aa6b2", "10Y": "#ddba4e", "30Y": "#c2532f"}
GRID = "#171d26"
AXIS = "#2a3038"
TEXT = "#a8a090"


def _chg_bp(s: pd.Series, days: int = 21) -> Optional[float]:
    s = s.dropna()
    if len(s) <= days:
        return None
    return round(float(s.iloc[-1] - s.iloc[-1 - days]) * 100, 1)


def _pct(s: pd.Series, window: int = PCT_WINDOW_DAYS) -> Optional[float]:
    s = s.dropna()
    if s.empty:
        return None
    tail = s.tail(window)
    return round(float((tail <= s.iloc[-1]).mean() * 100), 1)


def _time_chart(series_map: Dict[str, pd.Series], yname: str,
                colors: Dict[str, str], tail_days: int = CURVE_WINDOW_DAYS) -> Dict[str, Any]:
    all_dates = sorted(set().union(*[set(s.dropna().index) for s in series_map.values()]))
    if not all_dates:
        raise ValueError("无可用序列")
    dates = all_dates[-tail_days:]
    start = dates[0]

    def pts(s: pd.Series) -> List[List[Any]]:
        s = s.dropna()
        s = s[s.index >= start]
        return [[d.strftime("%Y-%m-%d"), round(float(v), 2)] for d, v in s.items()]

    return {
        "animation": False,
        "backgroundColor": "transparent",
        "tooltip": {"trigger": "axis", "backgroundColor": "#141a21",
                    "borderColor": "#414a55", "borderWidth": 1,
                    "textStyle": {"color": "#d8d3c6", "fontSize": 12},
                    "axisPointer": {"type": "line", "lineStyle": {"color": "#4b5561"}}},
        "legend": {"top": 2, "left": "center", "icon": "roundRect", "itemHeight": 6,
                   "itemWidth": 12, "textStyle": {"color": TEXT, "fontSize": 11}},
        "grid": {"left": 52, "right": 20, "top": 34, "bottom": 30},
        "xAxis": {"type": "time", "axisLine": {"lineStyle": {"color": AXIS}},
                  "axisLabel": {"color": "#8f887a", "fontSize": 10, "hideOverlap": True},
                  "splitLine": {"show": False}},
        "yAxis": {"type": "value", "name": yname, "scale": True,
                  "nameTextStyle": {"color": TEXT, "fontSize": 10, "align": "left"},
                  "nameGap": 10, "axisLine": {"show": False}, "axisTick": {"show": False},
                  "axisLabel": {"color": "#8f887a", "fontSize": 10},
                  "splitLine": {"lineStyle": {"color": GRID}}},
        "series": [
            {"name": name, "type": "line", "data": pts(s), "showSymbol": False,
             "lineStyle": {"color": colors.get(name, "#ddba4e"), "width": 1.6},
             "itemStyle": {"color": colors.get(name, "#ddba4e")}}
            for name, s in series_map.items()
        ],
    }


def build(cache_dir: Path, snapshot_target: Optional[Path] = None,
          charts_dir: Optional[Path] = None,
          use_cache: bool = True, offline: bool = False) -> Dict[str, Any]:
    cache_dir = Path(cache_dir)
    series: Dict[str, pd.Series] = {}
    missing: List[str] = []
    for sid, _label in TENORS:
        s = fetch_fred(sid, cache_dir, use_cache=use_cache, offline=offline)
        if s.dropna().empty:
            missing.append(sid)
        series[sid] = s

    baa = fetch_fred("BAA10Y", cache_dir, use_cache=use_cache, offline=offline)
    ig = fetch_fred("BAMLC0A0CM", cache_dir, use_cache=use_cache, offline=offline)
    hy = fetch_fred("BAMLH0A0HYM2", cache_dir, use_cache=use_cache, offline=offline)
    for sid, s in (("BAA10Y", baa), ("BAMLC0A0CM", ig), ("BAMLH0A0HYM2", hy)):
        if s.dropna().empty:
            missing.append(sid)

    tenors: List[Dict[str, Any]] = []
    latest_dates: List[pd.Timestamp] = []
    for sid, label in TENORS:
        s = series[sid].dropna()
        if s.empty:
            continue
        latest_dates.append(s.index[-1])
        tenors.append({
            "tenor": label,
            "value": round(float(s.iloc[-1]), 2),
            "chg_20d_bp": _chg_bp(s, 20),
            "as_of": s.index[-1].strftime("%Y-%m-%d"),
        })

    if not tenors:
        return {"as_of": None, "curve": None, "spreads": {}, "limitations": ["FRED 不可达且无本地缓存，美债曲线这一层暂时空着"]}

    as_of = max(latest_dates).strftime("%Y-%m-%d")
    joined = pd.concat({label: series[sid] for sid, label in TENORS}, axis=1)
    spread_chart = (joined["10Y"] - joined["2Y"]).dropna()
    spread_now = round(float(spread_chart.iloc[-1]), 2) if not spread_chart.empty else None
    spread_chg = _chg_bp(spread_chart, 21)
    spread_pct = _pct(spread_chart)
    shape = "倒挂" if (spread_now is not None and spread_now < 0) else (
        "平坦" if (spread_now is not None and spread_now < 0.5) else "陡峭")

    def spread_row(s: pd.Series, name: str, source: str, window_note: str) -> Optional[Dict[str, Any]]:
        s = s.dropna()
        if s.empty:
            return None
        return {
            "name": name, "source": source, "window": window_note,
            "as_of": s.index[-1].strftime("%Y-%m-%d"),
            "value": round(float(s.iloc[-1]), 2),
            "chg_1m": _chg_bp(s, 21),
            "percentile": _pct(s),
            "pct_label": "近 10 年" if len(s) > PCT_WINDOW_DAYS else "可得区间",
        }

    spreads: Dict[str, Any] = {}
    row_baa = spread_row(baa, "Baa 公司债 − 10Y 国债", "Moody's Baa / 10Y 国债（FRED: BAA10Y）", "长历史")
    if row_baa:
        spreads["baa10y"] = row_baa
    row_ig = spread_row(ig, "美国投资级 OAS", "ICE BofA US Corporate OAS（FRED: BAMLC0A0CM）", "近 3 年")
    if row_ig:
        spreads["ig_oas"] = row_ig
    row_hy = spread_row(hy, "美国高收益 OAS", "ICE BofA US High Yield OAS（FRED: BAMLH0A0HYM2）", "近 3 年")
    if row_hy:
        spreads["hy_oas"] = row_hy

    payload: Dict[str, Any] = {
        "as_of": as_of,
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "source": "FRED（DGS2/5/10/30、BAA10Y、BAMLC0A0CM、BAMLH0A0HYM2）",
        "curve": {
            "as_of": as_of,
            "tenors": tenors,
            "spread_10y2y": spread_now,
            "spread_10y2y_chg_1m_bp": spread_chg,
            "spread_10y2y_percentile": spread_pct,
            "shape": shape,
            "shape_note": {
                "倒挂": "短端高于长端：市场定价增长/通胀下行或政策利率将回落，常被视为衰退预警，但时点不确定。",
                "平坦": "期限溢价偏低：长端缺乏补偿，曲线对政策与供给变化更敏感。",
                "陡峭": "长端高于短端：期限溢价或增长/通胀预期回升，银行息差环境相对友好。",
            }.get(shape, ""),
        },
        "spreads": spreads,
        "missing": missing,
        "limitations": [
            "FRED 日频序列为市场收盘数据，美国假日缺失点，不做插值",
            "BAA10Y 是穆迪 Baa 级公司债收益率减 10Y 国债，含信用风险与流动性溢价，不是 CDS 利差",
            "ICE BofA IG/HY OAS 在 FRED 免费接口只提供近 3 年，因此分位窗口标为「可得区间」，不能与 Baa10Y 的 10 年分位直接比较",
            "中国信用利差（AA 中票 − 国债）接口只开放近 3 个月，长历史只能用美国口径补充，两者不可直接对照",
        ],
    }

    if charts_dir:
        charts_dir = Path(charts_dir)
        charts_dir.mkdir(parents=True, exist_ok=True)
        curve_map = {label: series[sid] for sid, label in TENORS}
        write_json(charts_dir / "us-treasury-curve.json",
                   thin_option(_time_chart(curve_map, "%", COLORS)))
        if not baa.dropna().empty:
            baa_tail = baa[baa.index >= pd.Timestamp(LONG_START)]
            write_json(charts_dir / "credit-spread-long.json",
                       thin_option(_time_chart({"Baa − 10Y": baa_tail}, "%", {"Baa − 10Y": "#ddba4e"})))
        oas_map = {"投资级 OAS": ig, "高收益 OAS": hy}
        if not ig.dropna().empty or not hy.dropna().empty:
            write_json(charts_dir / "us-credit-oas.json",
                       thin_option(_time_chart(oas_map, "%", {"投资级 OAS": "#8fb7dd", "高收益 OAS": "#c2532f"}, tail_days=800)))

    if snapshot_target:
        write_json(Path(snapshot_target), payload)
    return payload
