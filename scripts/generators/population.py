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
    tfr = _norm("tfr")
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

    # 每年出生人口：WDI 只给粗出生率（每千人），乘当年总人口折算成人数。
    # 2024 年算出 954 万，与统计局公布的 954 万吻合；早年口径有差异，页面注明。
    birth_rows = []
    for y in sorted(birth):
        if y < 2000 or y not in total:
            continue
        birth_rows.append({"year": y,
                           "births": round(float(total[y]) * float(birth[y]) / 1000 / 1e4, 1)})
    # 注意别覆盖上面那个 birth_now（粗出生率，指标卡要用）
    birth_last = birth_rows[-1] if birth_rows else None
    birth_peak = max(birth_rows, key=lambda r: r["births"]) if birth_rows else None

    # 总和生育率：最新值 + 峰值年份，页面拿它当「原因」那条线的读数
    tfr_year = max(tfr) if tfr else None
    tfr_now = float(tfr[tfr_year]) if tfr_year else None
    # 峰值只取 2000 年以后：图从 2000 起，说 1963 年的 7.51 跟画面没关系
    tfr_win = {y: v for y, v in tfr.items() if y >= 2000} or tfr
    tfr_peak_year = max(tfr_win, key=tfr_win.get) if tfr_win else None
    tfr_peak = float(tfr[tfr_peak_year]) if tfr_peak_year else None
    # 十年基期：生育率的「十年掉了多少」比「跟 1963 年的 7.51 比」有用
    tfr_10y_year = tfr_year - 10 if tfr_year else None
    tfr_10y = float(tfr[tfr_10y_year]) if tfr_10y_year in tfr else None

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
        "births": birth_rows,
        "births_now": birth_last["births"] if birth_last else None,
        "births_year": str(birth_last["year"]) if birth_last else None,
        "births_peak": birth_peak["births"] if birth_peak else None,
        "births_peak_year": str(birth_peak["year"]) if birth_peak else None,
        "births_judge": _births_judge(birth_last, birth_peak),
        "births_note": "出生人口按世界银行 WDI 的粗出生率（每千人）× 当年总人口折算（万人），"
                       "不是统计局直接公布的出生数；2024 年 954 万与官方数字接近，早年口径有差异。",
        "fertility": [{"year": y, "tfr": round(float(tfr[y]), 2)}
                      for y in sorted(tfr) if y >= 2000],
        "tfr": round(tfr_now, 2) if tfr_now is not None else None,
        "tfr_year": str(tfr_year) if tfr_year else None,
        "tfr_peak": round(tfr_peak, 2) if tfr_peak is not None else None,
        "tfr_peak_year": str(tfr_peak_year) if tfr_peak_year else None,
        "fert_judge": _fert_judge(tfr_now, tfr_year, tfr_10y, tfr_10y_year),
        "fert_note": "总和生育率是世界银行 WDI 口径：一名妇女按当年的年龄别生育率过完一生"
                     "会生育的子女数，2.1 是更替水平。它不受育龄妇女年龄结构影响，比出生率稳；"
                     "但它是 0–14 岁人口的领先指标，两者要隔十五年才见分晓。"
                     "两栏共用同一段年份：出生率序列比总人口晚一年，图统一截到 2024 年。",
        "age": _age_block(age),
        "judge": "，".join(judge) + "。",
        "note": "世界银行 WDI，年度；0–14、15–64、65+ 三段相加等于总人口（2025 年 14.07 亿）。"
                "与中国统计局口径有几十万人差异，趋势一致，不做校准。",
        "source": raw.get("source", "世界银行 WDI"),
    }


def _births_judge(now: Optional[dict], peak: Optional[dict]) -> str:
    """出生人口那句点评：峰值与最新值都从序列算。"""
    if not now:
        return ""
    if peak and peak["year"] != now["year"] and peak["births"] > now["births"]:
        return (f"出生人口 {peak['year']} 年 {peak['births']:.0f} 万见顶，"
                f"{now['year']} 年 {now['births']:.0f} 万，不到峰值一半。")
    return f"出生人口 {now['year']} 年 {now['births']:.0f} 万。"


def _fert_judge(now, year, base, base_year) -> str:
    """生育率那句点评：十年基期从序列算，不写死年份。"""
    if now is None:
        return ""
    if base and base_year and base > now:
        return (f"总和生育率 {year} 年 {now:.2f}，十年间从 {base_year} 年的 {base:.2f} "
                f"一路降下来，不足更替水平 2.1 的一半。")
    return f"总和生育率 {year} 年 {now:.2f}，远离 2.1 的更替水平。"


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
        "legend": {"data": ["总人口（亿人）", "65 岁以上占比（%）"],
                   "textStyle": {"color": COLOR_TEXT}, "top": 6, "left": "center",
                   "icon": "roundRect", "itemHeight": 6, "itemWidth": 12},
        "xAxis": {"type": "category", "data": years,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}}, "axisLabel": {"color": COLOR_TEXT}},
        # 单位交给图例：轴名放顶部在 390px 下会被居中的图例压住，竖排又会压刻度
        "yAxis": [
            {"type": "value", "scale": True,
             "splitLine": _split_line(), "axisLine": _axis_line(),
             "axisLabel": {"color": COLOR_TEXT}},
            {"type": "value",
             "splitLine": {"show": False}, "axisLine": _axis_line(),
             "axisLabel": {"color": COLOR_TEXT}},
        ],
        "series": [
            {"name": "总人口（亿人）", "type": "line", "smooth": True, "showSymbol": False,
             "data": [h["total_yi"] for h in hist],
             "lineStyle": {"width": 2, "color": COLOR_UP}, "itemStyle": {"color": COLOR_UP}},
            {"name": "65 岁以上占比（%）", "type": "line", "yAxisIndex": 1, "smooth": True,
             "showSymbol": False, "data": [h["share65"] for h in hist],
             "lineStyle": {"width": 2, "color": COLOR_ACCENT}, "itemStyle": {"color": COLOR_ACCENT}},
        ],
    })
    return opt


def births_option(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """每年出生人口（万人）——左卡柱状图，2000–2024。

    WDI 不直接给出生人数，只有粗出生率；乘当年总人口折算，2024 年 954 万和统计局
    公布的 954 万吻合。柱比折线更适合「每年一个数字」的读法，峰值打点。
    与右边生育率卡并排，各自带年份轴。
    """
    from generators.chart_gen import (
        COLOR_INK_2, COLOR_SURFACE, COLOR_TEXT,
        _axis_line, _base_option, _split_line,
    )

    rows = payload.get("births") or []
    if not rows:
        return None
    years = [str(r["year"]) for r in rows]

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"},
                    "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
                    "borderWidth": 1, "textStyle": {"color": COLOR_INK_2},
                    "formatter": "{b} 年<br/>出生人口 {c0} 万"},
        "grid": {"top": 44, "right": 24, "bottom": 34, "left": 52},
        "legend": {"data": ["出生人口（万人）"],
                   "textStyle": {"color": COLOR_TEXT}, "top": 0, "left": "center",
                   "icon": "roundRect", "itemHeight": 6, "itemWidth": 12},
        "xAxis": {"type": "category", "data": years, "axisLine": _axis_line(),
                  "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10,
                                "interval": 4, "hideOverlap": True}},
        # 柱状图必须从 0 起，scale:True 会把底线抬到 800 万，柱高全是假的
        "yAxis": {"type": "value", "min": 0,
                  "splitLine": _split_line(), "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10,
                                "formatter": "{value} 万"}},
        "series": [{
            "name": "出生人口（万人）", "type": "bar", "barWidth": "62%",
            "data": [r["births"] for r in rows],
            "itemStyle": {"color": "#c2532f"},
            "markPoint": {"symbol": "circle", "symbolSize": 7,
                          "data": [{"type": "max", "name": "峰值"}],
                          "itemStyle": {"color": "#c2532f"},
                          "label": {"show": True, "position": "top",
                                    "color": "#c2532f", "fontSize": 10,
                                    "backgroundColor": COLOR_SURFACE,
                                    "padding": [2, 4], "borderRadius": 2}},
        }],
    })
    return opt


def tfr_option(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """总和生育率（个/妇女）——右卡，跟左边出生人口并排、年份一致。

    面积填充只到 0：从 1.79 掉到 1.01 这段「腰斩」，靠填充面积才一眼看出厚度变化。
    """
    from generators.chart_gen import (
        COLOR_ACCENT, COLOR_INK_2, COLOR_SURFACE, COLOR_TEXT,
        _axis_line, _base_option, _split_line,
    )

    rows = payload.get("fertility") or []
    if not rows:
        return None
    years = [str(r["year"]) for r in rows]
    data = [r["tfr"] for r in rows]

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "none"},
                    "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
                    "borderWidth": 1, "textStyle": {"color": COLOR_INK_2},
                    "formatter": "{b}<br/>总和生育率 {c0} 个/妇女"},
        "grid": {"top": 44, "right": 24, "bottom": 34, "left": 52},
        "legend": {"data": ["总和生育率（个/妇女）"],
                   "textStyle": {"color": COLOR_TEXT}, "top": 0, "left": "center",
                   "icon": "roundRect", "itemHeight": 6, "itemWidth": 12},
        "xAxis": {"type": "category", "data": years, "axisLine": _axis_line(),
                  "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10,
                                "interval": 4, "hideOverlap": True}},
        "yAxis": {"type": "value", "scale": True,
                  "splitLine": _split_line(), "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10}},
        "series": [{
            "name": "总和生育率（个/妇女）", "type": "line", "smooth": True,
            "showSymbol": False, "data": data,
            "lineStyle": {"width": 1.8, "color": COLOR_ACCENT},
            "itemStyle": {"color": COLOR_ACCENT},
            "areaStyle": {"color": COLOR_ACCENT, "opacity": 0.14},
        }],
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
            # barGap -100% 让两条柱叠在同一类目中心：男性负值往左、女性正值往右，
            # 同一个年龄段的男女柱根部都在中轴上，才是一块完整的「蝴蝶」，否则两条错开一层
            {"name": "男性（万人）", "type": "bar", "barWidth": "70%", "barGap": "-100%",
             "data": [-v for v in male], "itemStyle": {"color": C_MALE}},
            {"name": "女性（万人）", "type": "bar", "barWidth": "70%",
             "data": female, "itemStyle": {"color": C_FEMALE}},
        ],
    })
    return opt
