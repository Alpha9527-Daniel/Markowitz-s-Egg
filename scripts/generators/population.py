"""人口趋势：世界银行 WDI 年度序列 → 一组长期读数 + 一张双轴图。

这一层不用来做短期交易，只回答一件事：长期名义增长与利率的中枢在往哪走。
所以读数只给方向性最强的四个：总人口、人口增速、65 岁以上占比、出生率。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional


def build(raw: dict, updated: Optional[str] = None) -> Dict[str, Any]:
    series = raw.get("series") or {}

    def _norm(key: str) -> dict:
        # JSON 的键永远是字符串，这里统一转成 int 年份，否则 total[2025] 会 KeyError
        return {int(y): float(v) for y, v in (series.get(key) or {}).items() if v is not None}

    total = _norm("total")
    share = _norm("share65")
    birth = _norm("birth_rate")
    growth = _norm("growth")
    if not total:
        raise ValueError("人口总序列为空")

    years = sorted(total)
    last_year = years[-1]
    total_last = float(total[last_year])
    growth_last = float(growth.get(last_year, 0.0)) if growth else None

    # 连续负增长年数：人口拐点之后，这个数比总量更有信息量
    neg_years = 0
    for y in reversed(years):
        g = growth.get(y)
        if g is None or float(g) >= 0:
            break
        neg_years += 1

    share_now = float(share.get(last_year, 0.0)) if share else None
    share_10y = float(share.get(last_year - 10, 0.0)) if share and (last_year - 10) in share else None

    # 出生率序列常比总人口晚一年，取不晚于最新年份的最后一个有效值
    birth_year = max((y for y in birth if y <= last_year), default=None)
    birth_now = float(birth[birth_year]) if birth_year else None

    history = [
        {
            "year": y,
            "total_yi": round(float(total[y]) / 1e8, 2),
            "share65": round(float(share[y]), 2) if y in share else None,
        }
        for y in years if y >= 2000
    ]

    judge = []
    if neg_years:
        judge.append(f"总人口连续 {neg_years} 年负增长")
    if share_now is not None and share_10y:
        judge.append(f"65 岁以上占比 {share_now:.1f}%，十年提高 {share_now - share_10y:.1f}pt")
    if birth_now is not None:
        judge.append(f"出生率 {birth_now:.1f}‰")
    judge.append("长期名义增长与自然利率的中枢随之下一台阶")

    return {
        "as_of": str(last_year),
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "total": total_last,
        "total_yi": round(total_last / 1e8, 2),
        "growth": round(growth_last, 2) if growth_last is not None else None,
        "neg_years": neg_years,
        "share65": round(share_now, 2) if share_now is not None else None,
        "share65_10y_chg": round(share_now - share_10y, 2) if (share_now is not None and share_10y) else None,
        "birth_rate": round(birth_now, 2) if birth_now is not None else None,
        "history": history,
        "judge": "，".join(judge) + "。",
        "note": "世界银行 WDI，年度；与中国统计局口径有几十万人差异，趋势一致，不做校准。",
        "source": raw.get("source", "世界银行 WDI"),
    }


def chart_option(payload: Dict[str, Any]) -> Dict[str, Any]:
    """总人口（左轴，亿人）× 65 岁以上占比（右轴，%）——同一张图看总量与结构。"""
    from generators.chart_gen import (
        COLOR_ACCENT, COLOR_AXIS, COLOR_INK_2, COLOR_SURFACE, COLOR_TEXT, COLOR_UP,
        _axis_line, _base_option, _split_line,
    )

    hist = payload["history"]
    years = [str(h["year"]) for h in hist]

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "backgroundColor": COLOR_SURFACE,
                    "borderColor": "#414a55", "borderWidth": 1,
                    "textStyle": {"color": COLOR_INK_2}},
        "grid": {"top": 44, "right": 54, "bottom": 40, "left": 54},
        "legend": {"data": ["总人口（亿人）", "65 岁以上占比"], "textStyle": {"color": COLOR_TEXT}, "top": 6},
        "xAxis": {"type": "category", "data": years,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}}, "axisLabel": {"color": COLOR_TEXT}},
        "yAxis": [
            {"type": "value", "scale": True, "name": "亿人", "nameTextStyle": {"color": COLOR_TEXT},
             "splitLine": _split_line(), "axisLine": _axis_line(),
             "axisLabel": {"color": COLOR_TEXT}},
            {"type": "value", "name": "%", "nameTextStyle": {"color": COLOR_TEXT},
             "splitLine": {"show": False}, "axisLine": _axis_line(),
             "axisLabel": {"color": COLOR_TEXT}},
        ],
        "series": [
            {"name": "总人口（亿人）", "type": "line", "smooth": True, "showSymbol": False,
             "data": [h["total_yi"] for h in hist],
             "lineStyle": {"width": 2, "color": COLOR_UP}, "itemStyle": {"color": COLOR_UP}},
            {"name": "65 岁以上占比", "type": "line", "yAxisIndex": 1, "smooth": True,
             "showSymbol": False, "data": [h["share65"] for h in hist],
             "lineStyle": {"width": 2, "color": COLOR_ACCENT}, "itemStyle": {"color": COLOR_ACCENT}},
        ],
    })
    return opt
