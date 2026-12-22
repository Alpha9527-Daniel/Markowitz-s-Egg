"""全球利率层：美债实际利率 + 中美利差

为什么单开一层：
名义利率里混着通胀预期。同一根 4.85% 的美债 10Y，2021 年是 -1% 实际 + 5.9% 通胀预期，
现在是 2.7% 实际 + 2.1% 通胀预期——对估值的作用完全相反。
实际利率才是折现率里那个真正咬人的分母，也是黄金的机会成本。

中美利差同理：名义倒挂 300bp 听着吓人，扣掉两国通胀差之后还剩多少，才是汇率和外资真正面对的压力。
"""
from __future__ import annotations

from utils.chart_series import thin_option
from utils.json_io import write_json

from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from fetchers.rates_data import fetch_cn_cpi, fetch_cn_us_10y, fetch_fred
from generators.liquidity import _clean, _pct

GOLD = "#ddba4e"
GREY = "#8c939c"
BRONZE = "#c2532f"
RED = "#f06057"
TEXT = "#a8a090"
GRID = "#171d26"
AXIS = "#2a3038"

HIGH_PCT = 80
LOW_PCT = 20
WINDOW_DAYS = 1250   # 近 5 年，约 1250 个交易日（分位口径）
CHART_DAYS = 2520    # 图看十年：五年窗口看不出实际利率的完整一轮周期


def _chg_bp(series: pd.Series, days: int = 20) -> float:
    s = pd.to_numeric(series, errors="coerce").dropna()
    if len(s) <= days:
        return 0.0
    return round(float(s.iloc[-1] - s.iloc[-1 - days]) * 100, 1)


def _tone(pct: float, high_is_bad: bool = True) -> tuple[str, str]:
    if pct >= HIGH_PCT:
        return ("高位", "bad") if high_is_bad else ("低位", "ok")
    if pct <= LOW_PCT:
        return ("低位", "ok") if high_is_bad else ("高位", "bad")
    return "中性", "flat"


def _base(dates: List[str]) -> Dict[str, Any]:
    return {
        "backgroundColor": "transparent",
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": "#141a21", "borderColor": "#414a55", "borderWidth": 1,
            "textStyle": {"color": "#d8d3c6", "fontSize": 12},
            "axisPointer": {"type": "line", "lineStyle": {"color": "#4b5561"}},
        },
        "grid": {"left": 52, "right": 20, "top": 34, "bottom": 30},
        "legend": {
            "top": 2, "left": "center", "icon": "roundRect", "itemHeight": 6, "itemWidth": 12,
            "textStyle": {"color": TEXT, "fontSize": 11},
        },
        "xAxis": {
            "type": "category", "data": dates, "boundaryGap": False,
            "axisLine": {"lineStyle": {"color": AXIS}}, "axisTick": {"show": False},
            "axisLabel": {"color": "#8f887a", "fontSize": 10,
                          "interval": max(0, len(dates) // 6), "hideOverlap": True},
            "splitLine": {"show": False},
        },
    }


def _y_axis(name: str) -> Dict[str, Any]:
    return {
        "type": "value", "name": name, "scale": True,
        "nameTextStyle": {"color": TEXT, "fontSize": 10, "align": "left"},
        "nameGap": 10, "axisLine": {"show": False}, "axisTick": {"show": False},
        "axisLabel": {"color": "#8f887a", "fontSize": 10},
        "splitLine": {"lineStyle": {"color": GRID}},
    }


def build(
    cache_dir: Path,
    snapshot_target: Optional[Path] = None,
    charts_dir: Optional[Path] = None,
    use_cache: bool = True,
    offline: bool = False,
) -> Dict[str, Any]:
    real = fetch_fred("DFII10", cache_dir, use_cache=use_cache, offline=offline)
    be = fetch_fred("T10YIE", cache_dir, use_cache=use_cache, offline=offline)
    cnus = fetch_cn_us_10y(cache_dir, use_cache=use_cache, offline=offline)
    cpi = fetch_cn_cpi(cache_dir, use_cache=use_cache, offline=offline)

    if real.empty:
        return {"as_of": None, "indicators": [], "regime": None,
                "limitations": ["FRED 不可达且无本地缓存，实际利率这一层暂时空着"]}

    core = pd.concat({"real": real, "be": be}, axis=1).dropna()
    # T10YIE 的定义就是「名义 − 实际」，所以名义可以直接拼回来，三条线自洽
    core["nominal"] = core["real"] + core["be"]
    core = core.sort_index()

    indicators: List[Dict[str, Any]] = []
    payload: Dict[str, Any] = {"as_of": core.index[-1].strftime("%Y-%m-%d"),
                               "indicators": [], "regime": None}

    # ---------- 实际利率 ----------
    r = core["real"]
    r5 = r.tail(WINDOW_DAYS)
    real_now = round(float(r.iloc[-1]), 2)
    real_pct = _pct(r, WINDOW_DAYS)
    real_chg = _chg_bp(r)
    real_med = round(float(r5.median()), 2)
    tag, tone = _tone(real_pct, high_is_bad=True)
    if real_pct >= HIGH_PCT:
        judge = "实际利率处于高位：直接抬升黄金的持有机会成本与长久期成长股的贴现率。"
    elif real_pct <= LOW_PCT:
        judge = "实际利率处于低位，无息资产持有成本低，黄金与实际资产相对占优。"
    else:
        judge = "实际利率处于中段，对资产价格的边际作用弱于盈利与流动性。"

    indicators.append({
        "id": "us_real",
        "label": "美债 10Y 实际利率",
        "value": real_now,
        "unit": "%",
        "tag": tag,
        "tone": tone,
        "percentile": real_pct,
        "window": "近 5 年",
        "median": real_med,
        "chg_20d_bp": real_chg,
        "meta": f"20 日 {real_chg:+.0f}bp · 5 年中位 {real_med}% · 分位 {real_pct:.0f}",
        "judge": judge,
        "note": "10 年期 TIPS 收益率，FRED: DFII10",
    })

    # ---------- 通胀预期 ----------
    b = core["be"]
    be_now = round(float(b.iloc[-1]), 2)
    be_pct = _pct(b, WINDOW_DAYS)
    be_chg = _chg_bp(b)
    be_tag, be_tone = _tone(be_pct, high_is_bad=True)
    indicators.append({
        "id": "breakeven",
        "label": "10Y 通胀预期",
        "value": be_now,
        "unit": "%",
        "tag": be_tag,
        "tone": be_tone,
        "percentile": be_pct,
        "window": "近 5 年",
        "chg_20d_bp": be_chg,
        "meta": f"20 日 {be_chg:+.0f}bp · 分位 {be_pct:.0f}",
        "judge": (f"名义 {round(float(core['nominal'].iloc[-1]), 2)}% 拆成实际 {real_now}% + 通胀预期 {be_now}%。"
                  + ("通胀预期处于 5 年低位：名义利率中几乎没有通胀溢价，高利率来自实际利率而非通胀失控。"
                     if be_pct <= LOW_PCT else
                     "通胀预期偏高，约束美联储的降息空间：名义利率下行受通胀预期掣肘。")),
        "note": "10 年期盈亏平衡通胀，FRED: T10YIE",
    })

    # ---------- 中美利差 ----------
    nom_spread_bp = None
    real_spread_bp = None
    spread_chg = None
    if not cnus.empty and not cpi.empty:
        # CPI 公布在次月中旬：给它 45 天生效，避免用到当月还没公布的数据（前视偏差）
        cpi_eff = cpi.copy()
        cpi_eff.index = cpi_eff.index + pd.DateOffset(months=1) + pd.Timedelta(days=14)
        cpi_daily = cpi_eff.sort_index().reindex(
            cpi_eff.sort_index().index.union(cnus["date"])).ffill()
        cpi_daily = cpi_daily.reindex(cnus["date"]).ffill()

        m = pd.DataFrame({
            "cn10y": cnus.set_index("date")["cn10y"],
            "us10y": cnus.set_index("date")["us10y"],
        })
        m["cpi"] = cpi_daily.values
        # 不做 ffill：实际利差必须和名义利差落在同一个交易日。
        # 一旦用「11-25 的实际利率 + 11-27 的名义利率」，读者拿 -334 = -142 + ? 就会算不平。
        m["us_real"] = real.reindex(m.index)
        m = m.dropna()

        if len(m) > 30:
            m["cn_real"] = m["cn10y"] - m["cpi"]
            m["nom_bp"] = (m["cn10y"] - m["us10y"]) * 100
            m["real_bp"] = (m["cn_real"] - m["us_real"]) * 100
            nom_spread_bp = round(float(m["nom_bp"].iloc[-1]), 0)
            real_spread_bp = round(float(m["real_bp"].iloc[-1]), 0)
            nom_pct = _pct(m["nom_bp"], WINDOW_DAYS)
            nom_chg = round(float(m["nom_bp"].iloc[-1] - m["nom_bp"].tail(21).iloc[0]), 0)
            spread_chg = round(float(m["real_bp"].iloc[-1] - m["real_bp"].tail(21).iloc[0]), 0)
            payload["spread_as_of"] = m.index[-1].strftime("%Y-%m-%d")
            payload["cn"] = {
                "cn10y": round(float(m["cn10y"].iloc[-1]), 2),
                "cpi": round(float(m["cpi"].iloc[-1]), 1),
                "cn_real": round(float(m["cn_real"].iloc[-1]), 2),
                "us10y": round(float(m["us10y"].iloc[-1]), 2),
            }

            nom_tag = "倒挂" if nom_spread_bp < 0 else "正利差"
            indicators.append({
                "id": "cn_us_nominal",
                "label": "中美 10Y 名义利差",
                "value": int(nom_spread_bp),
                "unit": "bp",
                "tag": nom_tag,
                "tone": "bad" if nom_spread_bp < 0 else "ok",
                "percentile": nom_pct,
                "window": "近 5 年",
                "chg_20d_bp": nom_chg,
                "meta": f"中国 {round(float(m['cn10y'].iloc[-1]), 2)}% − 美国 {round(float(m['us10y'].iloc[-1]), 2)}% · 20 日 {nom_chg:+.0f}bp",
                "judge": (f"倒挂处于近 5 年 {nom_pct:.0f} 分位：套息交易（做空人民币、持有美元资产）的收益空间处于最强区间。"
                          "但利差只刻画套息方向，不刻画规模——跨境资金流量需看结售汇与外资持仓数据，不在该利差序列内。"),
                "note": "中债与美债 10Y，同源同日配对",
            })

            real_tag = "实际利差为负" if real_spread_bp < 0 else "实际利差为正"
            indicators.append({
                "id": "cn_us_real",
                "label": "中美 10Y 实际利差",
                "value": int(real_spread_bp),
                "unit": "bp",
                "tag": real_tag,
                "tone": "bad" if real_spread_bp < 0 else "ok",
                "percentile": _pct(m["real_bp"], WINDOW_DAYS),
                "window": "近 5 年",
                "chg_20d_bp": spread_chg,
                "meta": f"中国实际 {round(float(m['cn_real'].iloc[-1]), 2)}%（10Y − CPI {round(float(m['cpi'].iloc[-1]), 1)}%）− 美国 {round(float(m['us_real'].iloc[-1]), 2)}%",
                "judge": (f"名义倒挂的 {abs(int(nom_spread_bp))}bp 里，"
                          f"{abs(int(round((float(m['cpi'].iloc[-1]) - be_now) * 100)))}bp 来自通胀差"
                          f"（中国 CPI {round(float(m['cpi'].iloc[-1]), 1)}% 对美国 {be_now}%），"
                          f"真正由实际利率造成的只有 {abs(int(real_spread_bp))}bp。"),
                "note": "中国实际利率用 10Y 减 CPI 同比近似（中国无 TIPS）",
            })

    payload["indicators"] = indicators

    # ---------- 合读 ----------
    high = real_pct >= HIGH_PCT
    rising = real_chg > 5
    if high and rising:
        name = "外部约束加强"
        asset = ("实际利率处于近 5 年高位且继续抬升：黄金持有成本上升，长久期成长股贴现率抬升。"
                 "该变量作用于估值分母，与汇率层面的驱动相互独立，需分开评估。")
        tone = "bad"
    elif high and not rising:
        name = "外部约束见顶"
        asset = ("实际利率仍处高位但边际回落：约束最紧的阶段可能已过。"
                 "需连续 2–3 个月下行方可确认趋势，单月回落视为噪声。")
        tone = "warn"
    elif not high and rising:
        name = "实际利率抬升"
        asset = "实际利率自低位回升，估值扩张阶段接近尾声；应降低对黄金与长久期资产的依赖。"
        tone = "warn"
    else:
        name = "实际利率低位"
        asset = "实际利率处于低位，无息资产持有成本低，黄金与实际资产占优，成长股估值获支撑。"
        tone = "ok"

    if real_spread_bp is not None and spread_chg is not None:
        if real_spread_bp < -100 and spread_chg < 0:
            asset += (f"汇率端压力未解：中美实际利差倒挂 {abs(int(real_spread_bp))}bp 且仍在加深，"
                      "人民币与跨境资金流入的约束未缓解。")
        elif real_spread_bp < -100:
            asset += (f"汇率端则在缓和：中美实际利差 {abs(int(real_spread_bp))}bp，"
                      f"20 日收窄 {abs(int(spread_chg))}bp，最陡阶段可能已过；"
                      "但这不改变估值分母的方向，两条线需分别定价。")
        else:
            asset += f"中美实际利差 {int(real_spread_bp)}bp，跨境资金成本差已非主要矛盾。"

    payload["regime"] = {"name": name, "asset": asset, "tone": tone,
                         "real_pct": real_pct, "real_chg_20d": real_chg}

    payload["limitations"] = [
        "中国没有 TIPS，中国实际利率用 10Y 国债 − CPI 同比近似；CPI 含食品能源，波动大于核心通胀，这个近似只用于看方向",
        "CPI 生效日按次月中旬处理（实际公布时点），避免用当月未公布的数据算利差",
        "中美两个利差都用 akshare 的配对表，同源同日；实际利率一侧的 DFII10 来自 FRED，遇到美国假日会比中债早一天",
        "T10YIE 是市场交易的盈亏平衡通胀，不是调查通胀预期，含流动性溢价",
    ]

    # ---------- 图 ----------
    if charts_dir:
        charts_dir = Path(charts_dir)
        charts_dir.mkdir(parents=True, exist_ok=True)

        # 十年窗口 + 时间轴：类目轴上 2500 个 "25-11" 会重复，悬停分不清是哪一天
        tail = core.tail(CHART_DAYS)

        def pts(series: pd.Series) -> list:
            return [[d.strftime("%Y-%m-%d"), round(float(v), 2)]
                    for d, v in zip(series.index, series)]

        opt = _base([])
        opt["xAxis"] = {"type": "time", "axisLine": {"lineStyle": {"color": AXIS}},
                        "axisLabel": {"color": "#8f887a", "fontSize": 10, "hideOverlap": True},
                        "splitLine": {"show": False}}
        opt["yAxis"] = _y_axis("%")
        opt["series"] = [
            {"name": "名义 10Y", "type": "line", "data": pts(tail["nominal"]),
             "showSymbol": False, "lineStyle": {"color": GREY, "width": 1.2},
             "itemStyle": {"color": GREY}},
            {"name": "通胀预期", "type": "line", "data": pts(tail["be"]),
             "showSymbol": False, "lineStyle": {"color": BRONZE, "width": 1.2, "type": "dashed"},
             "itemStyle": {"color": BRONZE}},
            {"name": "实际利率", "type": "line", "data": pts(tail["real"]),
             "showSymbol": False, "lineStyle": {"color": GOLD, "width": 2},
             "itemStyle": {"color": GOLD}, "areaStyle": {"color": "rgba(221,186,78,0.10)"},
             "markLine": {
                 "silent": True, "symbol": "none",
                 "lineStyle": {"color": "#4b5561", "width": 1, "type": "dashed"},
                 "label": {"show": True, "formatter": "实际利率 = 0", "color": TEXT, "fontSize": 10,
                           "position": "insideEndTop"},
                 "data": [{"yAxis": 0}],
             }},
        ]
        write_json(charts_dir / "real-rate.json", _clean(thin_option(opt)))

        if real_spread_bp is not None:
            sp = m.tail(CHART_DAYS)
            sopt = _base([])
            sopt["xAxis"] = {"type": "time", "axisLine": {"lineStyle": {"color": AXIS}},
                             "axisLabel": {"color": "#8f887a", "fontSize": 10, "hideOverlap": True},
                             "splitLine": {"show": False}}
            sopt["yAxis"] = _y_axis("bp")
            sopt["series"] = [
                {"name": "名义利差", "type": "line",
                 "data": [[d.strftime("%Y-%m-%d"), round(float(v), 0)] for d, v in zip(sp.index, sp["nom_bp"])],
                 "showSymbol": False, "lineStyle": {"color": GREY, "width": 1.2},
                 "itemStyle": {"color": GREY}},
                {"name": "实际利差", "type": "line",
                 "data": [[d.strftime("%Y-%m-%d"), round(float(v), 0)] for d, v in zip(sp.index, sp["real_bp"])],
                 "showSymbol": False, "lineStyle": {"color": GOLD, "width": 1.8},
                 "itemStyle": {"color": GOLD},
                 "markLine": {
                     "silent": True, "symbol": "none",
                     "lineStyle": {"color": "#4b5561", "width": 1, "type": "dashed"},
                     "label": {"show": True, "formatter": "倒挂线 0", "color": TEXT, "fontSize": 10,
                               "position": "insideStartTop"},
                     "data": [{"yAxis": 0}],
                 }},
            ]
            write_json(charts_dir / "cn-us-spread.json", _clean(thin_option(sopt)))

    if snapshot_target:
        snapshot_target = Path(snapshot_target)
        snapshot_target.parent.mkdir(parents=True, exist_ok=True)
        write_json(snapshot_target, _clean(payload))

    return payload
