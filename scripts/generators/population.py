"""人口趋势：世界银行 WDI 年度序列 → 一组长期读数 + 一张双轴图。

这一层不用来做短期交易，只回答一件事：长期名义增长与利率的中枢在往哪走。
所以读数只给方向性最强的四个：总人口、人口增速、65 岁以上占比、出生率。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional


def build(raw: dict, age: Optional[dict] = None,
          updated: Optional[str] = None) -> Dict[str, Any]:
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
        "age": _age_block(age),
        "judge": "，".join(judge) + "。",
        "note": "世界银行 WDI，年度；0–14、15–64、65+ 三段相加等于总人口（2025 年 14.07 亿）。"
                "与中国统计局口径有几十万人差异，趋势一致，不做校准。",
        "source": raw.get("source", "世界银行 WDI"),
    }


def _age_block(age: Optional[dict]) -> Dict[str, Any]:
    """年龄结构：金字塔（万人）+ 三段人数（亿人）+ 抚养比。

    抓不到就返回空 dict，模板那边 `with .age` 直接跳过两卡，不影响主图。
    """
    if not age or not age.get("pyramid"):
        return {}

    years = sorted(age["pyramid"], key=int)
    latest = years[-1]
    rows = age["pyramid"][latest]
    bands = age.get("bands") or {}

    seg = {r["age"]: r for r in rows}
    young = seg.get("0–4")
    boom = seg.get("60–64")

    series_years = sorted({int(y) for s in bands.values() for y in s})
    band_rows = []
    for y in series_years:
        vals = {k: s.get(str(y)) for k, s in bands.items()}
        if len(vals) < 3 or any(v is None for v in vals.values()):
            continue
        band_rows.append({
            "year": y,
            "young": round(vals["0-14"] / 1e8, 3),
            "work": round(vals["15-64"] / 1e8, 3),
            "old": round(vals["65+"] / 1e8, 3),
        })

    work = {r["year"]: r["work"] for r in band_rows}
    peak_year = max(work, key=work.get) if work else None
    work_now = band_rows[-1]["work"] if band_rows else None
    dep = None
    if band_rows:
        last = band_rows[-1]
        dep = round((last["young"] + last["old"]) / last["work"] * 100, 1)

    judge = []
    if work_now is not None and peak_year:
        judge.append(f"15–64 岁人口 {peak_year} 年前后在 {work[peak_year]:.2f} 亿见顶，"
                     f"现在 {work_now:.2f} 亿")
    if young and boom:
        judge.append(f"0–4 岁 {young['male'] / 1e4 + young['female'] / 1e4:.0f} 万人，"
                     f"不到 60–64 岁（{(boom['male'] + boom['female']) / 1e4:.0f} 万）的一半")
    if dep is not None:
        judge.append(f"总抚养比 {dep:.1f}%")

    return {
        "as_of": latest,
        "rows": [{"age": r["age"],
                  "male": round(r["male"] / 1e4, 1),
                  "female": round(r["female"] / 1e4, 1)} for r in rows],
        # 男女总量：7.19 / 6.88 亿，放在卡片抬头，不用去数 17 根条
        "sex_total": {
            "male": round(sum(r["male"] for r in rows) / 1e8, 2),
            "female": round(sum(r["female"] for r in rows) / 1e8, 2),
        },
        "oldest": round((seg["80+"]["male"] + seg["80+"]["female"]) / 1e4, 0)
        if "80+" in seg else None,
        "bands": band_rows,
        "work_now": work_now,
        "peak_year": peak_year,
        "peak_work": round(work[peak_year], 3) if peak_year else None,
        "dep_ratio": dep,
        "judge": "，".join(judge) + "。",
        "note": _age_note(latest, rows, seg),
    }


def _age_note(latest: str, rows: list, seg: dict) -> str:
    """结构说明里那几个数字都从数据算：最厚的一层、最薄的一层、60–64 与 65–69 的落差。

    写死会漂——明年 35–39 就变成 36–40 了。
    """
    y = int(latest)

    def _wan(age: str) -> float:
        r = seg.get(age)
        return (r["male"] + r["female"]) / 1e4 if r else 0.0

    thick = max(rows, key=lambda r: r["male"] + r["female"])
    # rows 是最原始的人数（人），合计除以 1e8 才是「亿」
    total_yi = sum(r["male"] + r["female"] for r in rows) / 1e8
    parts = [f"按 5 岁一组、分性别，世界银行 WDI 的分年龄人口；各组合计等于总人口"
             f"（{latest} 年 {total_yi:.2f} 亿）。"]

    if "–" in thick["age"]:
        lo, hi = (int(x) for x in thick["age"].split("–"))
        parts.append(f"{thick['age']} 岁这一层最厚（{_wan(thick['age']) / 1e4:.2f} 亿），"
                     f"是 {y - hi}–{y - lo} 年那波出生高峰。")
    parts.append(f"0–4 岁最薄（{_wan('0–4'):.0f} 万），底部还在收。")

    gap = _wan("60–64") - _wan("65–69")
    if gap > 0:
        parts.append(f"60–64 岁比上面的 65–69 岁还厚 {gap:.0f} 万——这层人（1961–1965 年出生）"
                     f"正陆续进 65 岁，老年段接下来会再陡一段。")
    return "".join(parts)


def chart_option(payload: Dict[str, Any]) -> Dict[str, Any]:
    """总人口 × 三段人数（左轴，亿人）——总量与构成放在一张图里。

    三段相加就是总人口，所以四条线之间的空隙本身就是信息：总人口与 15-64 之间的
    那段是「被抚养的人」，0-14 与 65+ 在 2021 年交叉，说明抚养的重心从孩子换成了老人。
    结构数据抓不到时退回原来的双轴：总人口 + 65 岁以上占比。
    """
    from generators.chart_gen import (
        COLOR_ACCENT, COLOR_AXIS, COLOR_INK_2, COLOR_SURFACE, COLOR_TEXT, COLOR_UP,
        _axis_line, _base_option, _split_line,
    )

    hist = payload["history"]
    years = [str(h["year"]) for h in hist]
    age = payload.get("age") or {}
    bands = {r["year"]: r for r in age.get("bands", [])}

    opt = _base_option()
    if not bands:
        opt.update({
            "tooltip": {"trigger": "axis", "backgroundColor": COLOR_SURFACE,
                        "borderColor": "#414a55", "borderWidth": 1,
                        "textStyle": {"color": COLOR_INK_2}},
            "grid": {"top": 44, "right": 54, "bottom": 40, "left": 54},
            "legend": {"data": ["总人口（亿人）", "65 岁以上占比"],
                       "textStyle": {"color": COLOR_TEXT}, "top": 6},
            "xAxis": {"type": "category", "data": years,
                      "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                      "axisLabel": {"color": COLOR_TEXT}},
            "yAxis": [
                {"type": "value", "scale": True, "name": "亿人",
                 "nameTextStyle": {"color": COLOR_TEXT}, "splitLine": _split_line(),
                 "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
                {"type": "value", "name": "%", "nameTextStyle": {"color": COLOR_TEXT},
                 "splitLine": {"show": False}, "axisLine": _axis_line(),
                 "axisLabel": {"color": COLOR_TEXT}},
            ],
            "series": [
                {"name": "总人口（亿人）", "type": "line", "smooth": True,
                 "showSymbol": False, "data": [h["total_yi"] for h in hist],
                 "lineStyle": {"width": 2, "color": COLOR_UP},
                 "itemStyle": {"color": COLOR_UP}},
                {"name": "65 岁以上占比", "type": "line", "yAxisIndex": 1,
                 "smooth": True, "showSymbol": False,
                 "data": [h["share65"] for h in hist],
                 "lineStyle": {"width": 2, "color": COLOR_ACCENT},
                 "itemStyle": {"color": COLOR_ACCENT}},
            ],
        })
        return opt

    def _band(key: str) -> list:
        return [bands[int(y)][key] if int(y) in bands else None for y in years]

    def _line(name: str, data: list, color: str, width: float) -> Dict[str, Any]:
        return {"name": name, "type": "line", "smooth": True, "showSymbol": False,
                "connectNulls": True, "data": data,
                "lineStyle": {"width": width, "color": color},
                "itemStyle": {"color": color}}

    opt.update({
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "none"},
                    "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
                    "borderWidth": 1, "textStyle": {"color": COLOR_INK_2},
                    "formatter": "{b}<br/>总人口 {c0} 亿<br/>15–64 岁 {c1} 亿"
                                 "<br/>0–14 岁 {c2} 亿<br/>65 岁以上 {c3} 亿"},
        "grid": {"top": 46, "right": 26, "bottom": 34, "left": 52},
        "legend": {"data": ["总人口", "15–64 岁", "0–14 岁", "65 岁以上"],
                   "textStyle": {"color": COLOR_TEXT}, "top": 6, "left": "center",
                   "icon": "roundRect", "itemHeight": 6, "itemWidth": 12},
        "xAxis": {"type": "category", "data": years,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10,
                                "interval": 4, "hideOverlap": True}},
        "yAxis": {"type": "value", "name": "亿人", "scale": True,
                  "nameTextStyle": {"color": COLOR_TEXT},
                  "splitLine": _split_line(), "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT}},
        "series": [
            _line("总人口", [h["total_yi"] for h in hist], COLOR_ACCENT, 2.4),
            _line("15–64 岁", _band("work"), "#9c8f7a", 2.0),
            _line("0–14 岁", _band("young"), "#8ea3b8", 1.8),
            _line("65 岁以上", _band("old"), "#c2532f", 2.0),
        ],
    })
    return opt


C_MALE = "#8ea3b8"     # 男：冷灰蓝，往左
C_FEMALE = "#c2532f"   # 女：砖红，往右


def pyramid_option(payload: Dict[str, Any]) -> Dict[str, Any]:
    """分年龄、分性别的镜像金字塔：男性在左（负值），女性在右（正值）。

    男性取负值是 ECharts 画金字塔的常规做法，但不能让负号露出来——刻度和提示框
    都挂 "abs"（见 assets/js/charts.js 的 revive：把字符串 formatter 换成取绝对值的函数）。
    轴左右对称（-max..max），0 落在正中，两半才真正镜像。
    """
    from generators.chart_gen import (
        COLOR_INK_2, COLOR_SURFACE, COLOR_TEXT, _axis_line, _base_option, _split_line,
    )

    rows = payload["age"]["rows"]
    ages = [r["age"] for r in rows]
    male = [r["male"] for r in rows]
    female = [r["female"] for r in rows]
    peak = max(max(male), max(female))
    # 两端取同一个整数上限（4000 的倍数），轴才对称，两性也能直接比长度
    axis_max = int(-(-peak // 4000) * 4000) or 4000

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"},
                    "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
                    "borderWidth": 1, "textStyle": {"color": COLOR_INK_2},
                    "formatter": "abs"},
        "grid": {"top": 44, "right": 30, "bottom": 30, "left": 52},
        "legend": {"data": ["男性（万人）", "女性（万人）"],
                   "textStyle": {"color": COLOR_TEXT}, "top": 4, "left": "center",
                   "icon": "roundRect", "itemHeight": 6, "itemWidth": 12},
        # 第一组在底：0–4 在下、80+ 在上，跟人口金字塔的读法一致
        # 固定 interval 为上限的一半：刻度正好是 ±max 与 0，不会出现 8,000/5,000/0 这种不均的
        "xAxis": {"type": "value", "min": -axis_max, "max": axis_max,
                  "interval": axis_max // 2,
                  "axisLine": _axis_line(), "splitLine": _split_line(),
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10,
                                "hideOverlap": True, "formatter": "abs"}},
        "yAxis": {"type": "category", "data": ages,
                  "axisLine": _axis_line(), "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10},
                  "splitLine": {"show": False}},
        "series": [
            {"name": "男性（万人）", "type": "bar", "barWidth": "64%",
             "data": [-v for v in male], "itemStyle": {"color": C_MALE}},
            {"name": "女性（万人）", "type": "bar", "barWidth": "64%",
             "data": female, "itemStyle": {"color": C_FEMALE}},
        ],
    })
    return opt
