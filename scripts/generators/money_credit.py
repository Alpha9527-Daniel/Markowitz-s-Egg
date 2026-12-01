"""
货币-信用周期：M2 同比（货币轴）× 信用脉冲（信用轴），四象限。

为什么是这两个轴：
  · 货币看「央行给了多少水」——M2 同比是最直接的量价合一读数，取 3 个月均
    抹掉春节错位与基数扰动；
  · 信用看「水有没有流到实体」——新增人民币贷款 12 个月滚动和的同比变化，
    也就是信用脉冲，领先增长 2–3 个季度；
  · 两轴都用水平值，十字线用 2019 年以来各自中位数。存货同比长期为正、M2 同比
    长期在 8% 上下，拿 0 分割等于永远站在同一侧，没有信息量。

四个象限对应四类资产（这是框架，不是买卖信号）：
  宽货币 + 宽信用  信用扩张、流动性充裕        权益
  宽货币 + 紧信用  钱停在金融体系，实体不借钱  债券
  紧货币 + 宽信用  实体在融资、央行在收水      商品
  紧货币 + 紧信用  双紧                        现金

口径局限（写在页面上，不装着没有）：
  · 社融存量同比接口已失效，信用脉冲用新增贷款口径，比社融窄一档；
  · 「紧」指低于 2019 年以来中位，不是绝对收缩；M2 同比 7% 在 2015 年前算紧、
    在今天算中性，所以水平只做相对比较，方向看 3 个月变动；
  · 月度数据，节假日与基数效应会让单月读数跳一下，至少看三个月。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

import pandas as pd

MEDIAN_FROM = "2019-01-01"  # 信贷口径 2019 起稳定，再往前中位数会被 2015 年前的高增速带走
PCTL_WINDOW = 60            # 分位窗口：近 5 年

# (货币, 信用) → (象限名, 占优资产, 一句解释)
QUADRANTS = {
    ("宽", "宽"): (
        "宽货币宽信用", "权益",
        "货币与信用同步扩张，流动性与实体融资需求同时改善；该阶段权益的盈利与估值共同抬升。",
    ),
    ("宽", "紧"): (
        "宽货币紧信用", "债券",
        "货币宽松但实体融资需求不足，资金滞留金融体系；久期资产占优，权益待信用见底。",
    ),
    ("紧", "宽"): (
        "紧货币宽信用", "商品",
        "实体融资需求强劲、央行主动收缩流动性对冲；名义增长与价格上行，商品与资源品占优。",
    ),
    ("紧", "紧"): (
        "紧货币紧信用", "现金",
        "货币与信用双紧，盈利与估值同时受压；现金与短久期为首选配置，等待货币条件转向。",
    ),
}


def credit_impulse(loans: pd.Series) -> pd.Series:
    """信用脉冲：新增贷款 12 个月滚动和的同比变化（%）。

    与 macro_indicators 里的算法一致：先滚动求和（消掉月度季节性），
    再同比（消掉绝对规模的增长趋势），剩下的才是「扩张速度的加速度」。
    """
    s = loans.dropna().sort_index()
    roll = s.rolling(12).sum()
    return ((roll / roll.shift(12) - 1) * 100).dropna()


def axes(m2_yoy: pd.Series, impulse: pd.Series) -> pd.DataFrame:
    """两条轴对齐到月：货币 = M2 同比 3 月均，信用 = 信用脉冲。"""
    money = m2_yoy.dropna().sort_index().rolling(3).mean()
    df = pd.DataFrame({"money": money, "credit": impulse}).dropna()
    return df


def _pct_rank(series: pd.Series, window: int = PCTL_WINDOW) -> Optional[float]:
    s = series.dropna().tail(window)
    if len(s) < 24:
        return None
    return round(float((s <= s.iloc[-1]).mean() * 100), 1)


def _median(series: pd.Series) -> float:
    s = series[series.index >= MEDIAN_FROM]
    if len(s) < 24:
        s = series
    return round(float(s.median()), 2)


def _shift_note(money_side: str, credit_side: str, money_dir: str, credit_dir: str) -> str:
    """位置与方向不一致时，把两者的区别写清楚——拐点前后本就存在错位。"""
    bits = []
    if money_side == "宽" and money_dir == "down":
        bits.append("货币仍处宽区间，但 M2 同比已连续回落")
    if money_side == "紧" and money_dir == "up":
        bits.append("货币仍处紧区间，但 M2 同比已开始回升")
    if credit_side == "宽" and credit_dir == "down":
        bits.append("信用仍处扩张区，脉冲已经掉头")
    if credit_side == "紧" and credit_dir == "up":
        bits.append("信用仍处收缩区，脉冲正在筑底")
    if not bits:
        return "位置与方向一致，暂无拐点迹象：按当前象限配置，不宜提前博弈反转。"
    return "；".join(bits) + "——位置与方向错位多见于拐点前后，此时以方向为准。"


def build(
    m2_yoy: pd.Series,
    loans: pd.Series,
    updated: Optional[str] = None,
    history_months: int = 36,
) -> Dict[str, Any]:
    impulse = credit_impulse(loans)
    ax = axes(m2_yoy, impulse)
    if len(ax) < 36:
        raise ValueError("货币-信用序列不足 36 个月，检查 M2 与新增贷款缓存")

    money_m = _median(ax["money"])
    credit_m = _median(ax["credit"])

    last = ax.iloc[-1]
    money_side = "宽" if float(last["money"]) >= money_m else "紧"
    credit_side = "宽" if float(last["credit"]) >= credit_m else "紧"
    name, asset, note = QUADRANTS[(money_side, credit_side)]

    def _dir(series: pd.Series) -> Dict[str, Any]:
        now = float(series.iloc[-1])
        prev = float(series.iloc[-4]) if len(series) >= 4 else now
        delta = round(now - prev, 2)
        return {
            "delta3": delta,
            "direction": "up" if delta > 0.05 else ("down" if delta < -0.05 else "flat"),
        }

    money_dir = _dir(ax["money"])
    credit_dir = _dir(ax["credit"])

    history = [
        {
            "date": idx.strftime("%Y-%m"),
            "money": round(float(row["money"]), 2),
            "credit": round(float(row["credit"]), 2),
        }
        for idx, row in ax.tail(history_months).iterrows()
    ]

    # 逐月象限：用同一组中位数判位置，与图表十字线和页面读数同源
    quadrant_history = [
        {
            "date": h["date"],
            "quadrant": QUADRANTS[("宽" if h["money"] >= money_m else "紧",
                                   "宽" if h["credit"] >= credit_m else "紧")][0],
        }
        for h in history
    ]

    payload = {
        "as_of": ax.index[-1].strftime("%Y-%m"),
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "money": {
            "label": "M2 同比（3 月均）",
            "value": round(float(last["money"]), 2),
            "unit": "%",
            "median": money_m,
            "percentile": _pct_rank(ax["money"]),
            "side": money_side,
            "direction": money_dir["direction"],
            "delta3": money_dir["delta3"],
        },
        "credit": {
            "label": "信用脉冲",
            "value": round(float(last["credit"]), 2),
            "unit": "%",
            "median": credit_m,
            "percentile": _pct_rank(ax["credit"]),
            "side": credit_side,
            "direction": credit_dir["direction"],
            "delta3": credit_dir["delta3"],
        },
        "quadrant": {
            "name": name,
            "asset": asset,
            "note": note,
            "position": f"货币{money_side} · 信用{credit_side}",
            "shift": _shift_note(money_side, credit_side,
                                 money_dir["direction"], credit_dir["direction"]),
        },
        "history": history,
        "quadrant_history": quadrant_history,
        "note": (
            "横轴 M2 同比的 3 个月均值，纵轴是新增人民币贷款 12 个月滚动和的同比变化（信用脉冲），"
            "两轴都是水平值；十字虚线是 2019 年以来各自中位数。"
            "「紧」指低于自身历史中位，而非绝对收缩：同一 M2 同比读数在不同名义增长环境下含义不同（7% 在 2015 年前偏紧，在当前属中性）。"
        ),
        "limitations": [
            "社融存量同比接口失效，信用脉冲用新增人民币贷款口径，比社融窄",
            "M2 同比是中位比较，不是政策立场；政策利率方向另见利率走廊",
            "月度口径，单月会受基数与节假日扰动，至少看三个月方向",
        ],
    }
    return payload


def chart_option(ax: pd.DataFrame, months: int = 96, compact: bool = False) -> Dict[str, Any]:
    """四象限：历史点位 + 近 36 个月轨迹 + 当月红点。视觉与库存四象限同一套。

    compact：给首页首屏那个 632×340 的窗口用。窄两成、矮三成之后，
    原来的象限标签（「宽货币宽信用 · 权益」一行到底）会顶到边框，中位线的文字标签
    也会和象限标签打架，所以这版把标签拆两行、收窄内边距、藏掉中位线文字，
    图下用一句 caption 补口径。
    """
    from generators.chart_gen import (
        COLOR_ACCENT, COLOR_AXIS, COLOR_INK, COLOR_INK_2, COLOR_SURFACE,
        COLOR_TEXT, COLOR_UP, _axis_line, _base_option, _split_line,
    )

    hist = ax.tail(months)
    mx = _median(ax["money"])
    my = _median(ax["credit"])

    points = [
        {"name": idx.strftime("%Y-%m"),
         "value": [round(float(row["money"]), 2), round(float(row["credit"]), 2)]}
        for idx, row in hist.iterrows()
    ]
    xs = pd.Series([p["value"][0] for p in points])
    ys = pd.Series([p["value"][1] for p in points])
    xq = xs.quantile([0.05, 0.95])
    yq = ys.quantile([0.05, 0.95])
    pad_x = max(0.5, float(xq.iloc[1] - xq.iloc[0]) * 0.12)
    pad_y = max(4.0, float(yq.iloc[1] - yq.iloc[0]) * 0.12)
    x_min = float(int(min(float(xq.iloc[0]) - pad_x, mx - 0.5) // 1))
    x_max = float(-int(-max(float(xq.iloc[1]) + pad_x, mx + 0.5) // 1))
    y_min = float(int(min(float(yq.iloc[0]) - pad_y, my - 2.0) // 5) * 5)
    y_max = float(-int(-max(float(yq.iloc[1]) + pad_y, my + 2.0) // 5) * 5)

    last = points[-1]
    # 轨迹点带月份名：图上只连成金线，悬停才看得出哪个月走到哪
    trail = [{"name": p["name"], "value": [p["value"][0], p["value"][1]]} for p in points[-36:]]

    def zone(name, x0, y0, x1, y1, color, pos):
        label: Dict[str, Any] = {"position": pos}
        if compact:
            head, _, tail = name.partition(" · ")
            label["formatter"] = head + "\n" + tail
        return [
            {"name": name, "xAxis": x0, "yAxis": y0,
             "itemStyle": {"color": color},
             "label": label},
            {"xAxis": x1, "yAxis": y1},
        ]

    opt = _base_option()
    opt.update({
        "grid": ({"top": 18, "right": 12, "bottom": 30, "left": 44} if compact
                 else {"top": 26, "right": 34, "bottom": 52, "left": 58}),
        "tooltip": {
            "trigger": "item", "backgroundColor": COLOR_SURFACE,
            "borderColor": "#414a55", "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2},
        },
        "xAxis": {
            "type": "value",
            "name": "M2 同比 %" if compact else "M2 同比 3 月均 %",
            "nameLocation": "middle",
            "nameGap": 18 if compact else 28, "min": x_min, "max": x_max,
            "splitLine": _split_line(), "axisLine": _axis_line(), "axisTick": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 9 if compact else 10},
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10 if compact else 11},
        },
        "yAxis": {
            # 紧凑版省掉纵轴标题：292px 高时它和刻度数字挤在一起，单位改由图下 caption 交代
            "type": "value", "name": "" if compact else "信用脉冲 %", "nameLocation": "middle",
            "nameGap": 38, "min": y_min, "max": y_max,
            "splitLine": _split_line(), "axisLine": _axis_line(), "axisTick": {"show": False},
            "axisLabel": {"color": COLOR_TEXT, "fontSize": 9 if compact else 10},
            "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10 if compact else 11},
        },
        "series": [
            {
                "name": "历史点位", "type": "scatter", "data": points, "symbolSize": 4,
                "itemStyle": {"color": COLOR_TEXT, "opacity": 0.34},
                "markArea": {
                    "silent": True,
                    "label": {"show": True, "color": "#a8a090",
                              "fontSize": 10 if compact else 11,
                              "padding": [4, 6] if compact else [8, 8],
                              "lineHeight": 13 if compact else 16},
                    "data": [
                        zone("宽货币宽信用 · 权益", mx, my, x_max, y_max,
                             "rgba(240,96,87,0.09)", "insideTopRight"),
                        zone("紧货币宽信用 · 商品", x_min, my, mx, y_max,
                             "rgba(221,186,78,0.08)", "insideTopLeft"),
                        zone("宽货币紧信用 · 债券", mx, y_min, x_max, my,
                             "rgba(70,191,136,0.07)", "insideBottomRight"),
                        zone("紧货币紧信用 · 现金", x_min, y_min, mx, my,
                             "rgba(140,147,156,0.05)", "insideBottomLeft"),
                    ],
                },
                "markLine": {
                    "silent": True, "symbol": "none",
                    "lineStyle": {"color": "#414a55", "type": "dashed", "width": 1},
                    "label": {"show": not compact, "color": "#8f887a", "fontSize": 10},
                    "data": [
                        {"xAxis": mx, "label": {"formatter": f"M2 中位 {mx}%",
                                                "rotate": 0, "position": "insideEndTop",
                                                "align": "left", "verticalAlign": "top"}},
                        {"yAxis": my, "label": {"formatter": f"脉冲中位 {my}%",
                                                "position": "insideStartTop"}},
                    ],
                },
            },
            {
                "name": "近 36 个月轨迹", "type": "line", "data": trail,
                "showSymbol": True, "symbolSize": 3, "smooth": True,
                "lineStyle": {"color": COLOR_ACCENT, "width": 1.4, "opacity": 0.55},
                "itemStyle": {"color": COLOR_ACCENT, "opacity": 0.55},
            },
            {
                "name": last["name"], "type": "scatter",
                "data": [{"name": last["name"], "value": last["value"]}],
                "symbolSize": 11, "z": 10,
                "itemStyle": {"color": COLOR_UP, "borderColor": "#07090c", "borderWidth": 2},
                "label": {"show": True, "position": "right",
                          "distance": 6 if compact else 8,
                          "formatter": last["name"], "color": COLOR_INK,
                          "fontSize": 10 if compact else 11},
            },
        ],
    })
    return opt
