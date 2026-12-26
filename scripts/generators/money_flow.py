"""货币供应与社融/存款两张图 + 读数。

两个口径上的坑，先说清楚：

1. M1 − M2 是**剪刀差**，不是增速差值的绝对值游戏。M1 增速高于 M2 意味着企业活期存款
   比总货币扩张得快，资金在活化；为负且收窄，等于「活化的缺口在补」。
   图上用右轴柱表示，正红负绿（与站点涨跌配色同源），但不代表好坏，只表示方向。

2. 社融画的是 **12 个月滚动新增**（万亿元），不是存量同比。存量表在本机拿不到，
   见 `fetchers/finance_data.py` 的说明。滚动和的好处是消掉春节与季末的季节性，
   坏处是拐点比单月滞后约半年——所以图上同时给单月增量做参照（细柱）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pandas as pd

from generators.chart_gen import (
    COLOR_ACCENT,
    COLOR_SPLIT,
    COLOR_TEXT,
    _axis_line,
    _base_option,
    _split_line,
)
from utils.json_io import write_json

# 三条货币线要分得开：M2 金、M1 灰蓝、M0 暖灰。PALETTE 前两项都是金色系，不能直接用。
# M0 原来用砖红，与剪刀差正段的红面积撞色，改成暖灰后红色只代表剪刀差。
C_M2 = COLOR_ACCENT
C_M1 = "#8ea3b8"
C_M0 = "#9c8f7a"
C_SCISSORS_POS = "#f06057"
C_SCISSORS_NEG = "#46bf88"
C_DEPOSIT = "#8ea3b8"

COLS = {
    "m2": "货币和准货币(M2)-同比增长",
    "m1": "货币(M1)-同比增长",
    "m0": "流通中的现金(M0)-同比增长",
}


def load_money_supply(path: Path) -> pd.DataFrame:
    """读 macro_cache/money_supply.csv，统一成 (date, m0, m1, m2) 升序。"""
    raw = pd.read_csv(path, encoding="utf-8-sig")
    date = pd.to_datetime(raw["日期"], errors="coerce") if "日期" in raw.columns else pd.NaT
    if not isinstance(date, pd.Series) or date.isna().all():
        text = raw["月份"].astype(str)
        date = pd.to_datetime(text.str.replace("月份", "", regex=False)
                                  .str.replace("年", "-", regex=False)
                                  .str.replace("月", "-01", regex=False), errors="coerce")
    out = pd.DataFrame({"date": date})
    for key, col in COLS.items():
        out[key] = pd.to_numeric(raw[col], errors="coerce") if col in raw.columns else float("nan")
    out = out.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    return out


def _pts(dates: pd.Series, values: pd.Series) -> list:
    return [[d.strftime("%Y-%m-%d"), None if pd.isna(v) else round(float(v), 2)]
            for d, v in zip(dates, values)]


def money_supply_chart(ms: pd.DataFrame, years: int = 10) -> Dict[str, Any]:
    """M0 / M1 / M2 同比（左轴 %）+ 剪刀差 M1−M2（右轴柱）。"""
    if ms.empty:
        return _base_option()

    end = ms["date"].max()
    start = max(end - pd.DateOffset(years=years), ms["date"].min())
    d = ms[ms["date"] >= start].copy()
    d["scissors"] = d["m1"] - d["m2"]

    pos = [v if v is not None and v > 0 else None for v in d["scissors"]]
    neg = [v if v is not None and v < 0 else None for v in d["scissors"]]

    opt = _base_option()
    opt.update({
        "grid": {"top": 44, "right": 58, "bottom": 34, "left": 52},
        "legend": {"data": ["M2 同比", "M1 同比", "M0 同比", "剪刀差 M1−M2（右轴）"],
                   "textStyle": {"color": COLOR_TEXT}, "top": 6, "left": "center",
                   "icon": "roundRect", "itemHeight": 6, "itemWidth": 12},
        "xAxis": {"type": "time", "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": [
            {"type": "value", "name": "%", "scale": True, "splitLine": _split_line(),
             "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            {"type": "value", "name": "pct", "scale": True,
             "splitLine": {"show": False}, "axisLine": _axis_line(),
             "axisLabel": {"color": COLOR_TEXT}},
        ],
        "series": [
            {"name": "M2 同比", "type": "line", "data": _pts(d["date"], d["m2"]),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 2.2, "color": C_M2}, "itemStyle": {"color": C_M2},
             "z": 3},
            {"name": "M1 同比", "type": "line", "data": _pts(d["date"], d["m1"]),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 1.8, "color": C_M1}, "itemStyle": {"color": C_M1},
             "z": 3},
            {"name": "M0 同比", "type": "line", "data": _pts(d["date"], d["m0"]),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 1.4, "color": C_M0}, "itemStyle": {"color": C_M0},
             "z": 3},
            # 剪刀差用两条面积线分正负：月度柱在 120 个点上太吵，柱宽一挤就成了色块。
            # JSON 里存不了回调函数，颜色只能靠拆 series；areaStyle.origin=0 让填充以零线为基准。
            {"name": "剪刀差 M1−M2（右轴）", "type": "line", "yAxisIndex": 1,
             "data": _pts(d["date"], pd.Series(pos)), "showSymbol": False,
             "connectNulls": False, "z": 2,
             "lineStyle": {"width": 1.2, "color": C_SCISSORS_POS},
             "itemStyle": {"color": C_SCISSORS_POS},
             "areaStyle": {"origin": 0, "color": "rgba(240,96,87,0.16)"}},
            {"name": "剪刀差（负）", "type": "line", "yAxisIndex": 1,
             "data": _pts(d["date"], pd.Series(neg)), "showSymbol": False,
             "connectNulls": False, "z": 2,
             "lineStyle": {"width": 1.2, "color": C_SCISSORS_NEG},
             "itemStyle": {"color": C_SCISSORS_NEG},
             "areaStyle": {"origin": 0, "color": "rgba(70,191,136,0.16)"}},
        ],
    })
    return opt


def social_deposit_chart(sf: pd.DataFrame, dep: pd.DataFrame, years: int = 10) -> Dict[str, Any]:
    """社融 12 个月滚动新增（左轴，万亿元）与存款余额同比（右轴，%）。"""
    if sf.empty:
        return _base_option()

    s = sf.copy().sort_values("date")
    s["roll"] = s["flow"].rolling(12).sum() / 1e4  # 亿元 → 万亿元
    end = s["date"].max()
    start = max(end - pd.DateOffset(years=years), s["date"].min())
    s = s[s["date"] >= start].dropna(subset=["roll"])

    dp = pd.DataFrame(columns=["date", "yoy"])
    if dep is not None and len(dep):
        dp = dep.copy()
        dp["date"] = pd.to_datetime(dp["date"])
        dp = dp[(dp["date"] >= start) & (dp["date"].notna())]

    series = [
        {"name": "社融 12M 滚动新增", "type": "line", "data": _pts(s["date"], s["roll"]),
         "showSymbol": False, "smooth": True, "connectNulls": True,
         "lineStyle": {"width": 2.2, "color": COLOR_ACCENT}, "itemStyle": {"color": COLOR_ACCENT},
         "areaStyle": {"color": "rgba(221,186,78,0.10)"}},
    ]
    if len(dp):
        series.append({"name": "存款余额同比", "type": "line", "yAxisIndex": 1,
                       "data": _pts(dp["date"], dp["yoy"]), "showSymbol": False,
                       "smooth": True, "connectNulls": True,
                       "lineStyle": {"width": 1.8, "color": C_DEPOSIT},
                       "itemStyle": {"color": C_DEPOSIT}})

    opt = _base_option()
    opt.update({
        "grid": {"top": 44, "right": 60, "bottom": 34, "left": 56},
        "legend": {"data": [x["name"] for x in series], "textStyle": {"color": COLOR_TEXT},
                   "top": 6, "left": "center", "icon": "roundRect",
                   "itemHeight": 6, "itemWidth": 12},
        "xAxis": {"type": "time", "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": [
            {"type": "value", "name": "万亿", "scale": True, "splitLine": _split_line(),
             "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            {"type": "value", "name": "%", "scale": True, "splitLine": {"show": False},
             "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
        ],
        "series": series,
    })
    return opt


def build(fin_cache: Path, money_csv: Path, out_json: Path, charts_dir: Path,
          use_cache: bool = True, offline: bool = False) -> Dict[str, Any]:
    from fetchers.finance_data import fetch_rmb_deposit, fetch_social_financing_flow

    money_csv = Path(money_csv)
    ms = load_money_supply(money_csv) if money_csv.exists() else pd.DataFrame()
    sf, sf_meta = fetch_social_financing_flow(Path(fin_cache), use_cache=use_cache, offline=offline)
    dep, dep_meta = fetch_rmb_deposit(Path(fin_cache), use_cache=use_cache, offline=offline)

    charts_dir = Path(charts_dir)
    write_json(charts_dir / "money-supply.json", money_supply_chart(ms) if len(ms) else _base_option())
    write_json(charts_dir / "social-deposit.json",
               social_deposit_chart(sf, dep) if len(sf) else _base_option())

    # ---------- 读数 ----------
    payload: Dict[str, Any] = {"as_of": None, "money": {}, "financing": {}, "limitations": []}

    if len(ms):
        last = ms.iloc[-1]
        prev12 = ms.iloc[-13] if len(ms) >= 13 else None
        m1, m2, m0 = float(last["m1"]), float(last["m2"]), float(last["m0"])
        sc = m1 - m2
        sc12 = (float(prev12["m1"]) - float(prev12["m2"])) if prev12 is not None else None
        payload["money"] = {
            "as_of": last["date"].strftime("%Y-%m"),
            "items": [
                {"id": "m2", "label": "M2", "value": round(m2, 1), "unit": "%"},
                {"id": "m1", "label": "M1", "value": round(m1, 1), "unit": "%"},
                {"id": "m0", "label": "M0", "value": round(m0, 1), "unit": "%"},
            ],
            "scissors": {
                "value": round(sc, 1),
                "chg_12m": round(sc - sc12, 1) if sc12 is not None else None,
            },
        }

    if len(sf):
        s = sf.sort_values("date").copy()
        s["roll"] = s["flow"].rolling(12).sum() / 1e4
        last = s.dropna(subset=["roll"]).iloc[-1]
        year_ago = s.dropna(subset=["roll"])
        yoy = None
        if len(year_ago) > 12:
            base = float(year_ago.iloc[-13]["roll"])
            if base:
                yoy = (float(last["roll"]) / base - 1.0) * 100.0
        payload["financing"]["social"] = {
            "as_of": last["date"].strftime("%Y-%m"),
            "roll": round(float(last["roll"]), 2),
            "flow": round(float(last["flow"]) / 1e4, 2),
            "yoy": round(yoy, 1) if yoy is not None else None,
        }

    if len(dep):
        d = dep.dropna(subset=["yoy"]).sort_values("date")
        last = d.iloc[-1]
        base = float(d.iloc[-13]["yoy"]) if len(d) > 12 else None
        payload["financing"]["deposit"] = {
            "as_of": last["date"].strftime("%Y-%m"),
            "balance": round(float(last["balance"]) / 1e4, 1),  # 万亿元
            "yoy": round(float(last["yoy"]), 2),
            "chg_12m": round(float(last["yoy"]) - base, 2) if base is not None else None,
        }

    # 顶层 as_of 取三个子源（货币供应 / 社融 / 存款）的最新月份，
    # 而非「货币供应优先、否则补」，避免本地货币供应缓存比社融/存款旧时锁死在旧月份。
    _asof_dates = []
    if payload.get("money", {}).get("as_of"):
        _asof_dates.append(payload["money"]["as_of"])
    if payload.get("financing", {}).get("social", {}).get("as_of"):
        _asof_dates.append(payload["financing"]["social"]["as_of"])
    if payload.get("financing", {}).get("deposit", {}).get("as_of"):
        _asof_dates.append(payload["financing"]["deposit"]["as_of"])
    if _asof_dates:
        payload["as_of"] = max(_asof_dates)

    # ---------- 点评 ----------
    judges = []
    mo = payload.get("money") or {}
    if mo:
        sc = mo["scissors"]["value"]
        chg = mo["scissors"]["chg_12m"]
        trend = ""
        if chg is not None:
            # 只说方向，不说好坏：剪刀差回升不等于活化确认，回落也不必然是恶化
            trend = (f"，较一年前回升 {abs(chg):.1f} 个百分点" if chg > 0
                     else f"，较一年前回落 {abs(chg):.1f} 个百分点" if chg < 0 else "，与一年前持平")
        judges.append(
            f"M1 − M2 剪刀差 {sc:+.1f} 个百分点{trend}："
            "负值意味着企业活期存款扩张慢于总货币，资金偏沉淀；"
            "剪刀差由负转正才算活化确认，单月回升不足以判定。"
        )
        judges.append(
            f"M0 同比 {mo['items'][2]['value']:.1f}%，高于 M2 的 {mo['items'][0]['value']:.1f}%："
            "现金增速快于广义货币，对应支付习惯与下沉场景，不必然指向消费扩张，"
            "要配合社零与居民存款一起看。"
        )

    fi = payload.get("financing") or {}
    if fi.get("social"):
        so = fi["social"]
        yoy = so.get("yoy")
        judges.append(
            f"社融 12 个月滚动新增 {so['roll']:.1f} 万亿元"
            + (f"，同比 {yoy:+.1f}%" if yoy is not None else "")
            + "：滚动口径消掉了春节与季末扰动，代价是拐点滞后约半年，"
              "判断方向要配合当月增量与政府债券节奏一起看。"
        )
    if fi.get("deposit"):
        dp = fi["deposit"]
        chg = dp.get("chg_12m")
        trend = ""
        if chg is not None:
            trend = (f"，较一年前回升 {abs(chg):.2f} 个百分点" if chg > 0
                     else f"，较一年前回落 {abs(chg):.2f} 个百分点" if chg < 0 else "")
        judges.append(
            f"人民币存款余额 {dp['balance']:.1f} 万亿元，同比 {dp['yoy']:.2f}%{trend}："
            "存款增速与 M2 接近时，说明货币主要停在银行负债端；"
            "要靠社融滚动回升来确认这些存款变成了实体融资。"
        )
    payload["judge"] = judges

    payload["limitations"] = [
        "社融用 12 个月滚动新增，不是存量同比：央行「存量统计表」的 Excel 附件在本机下下来是增量表，"
        "真正的存量表拿不到。滚动口径的转折比存量同比早，且对基数敏感。",
        "2026 年起社融增量取央行年度表，之前取商务部口径，两源同月偏差约 0.1%（2026-04：6238 与 6245 亿元）。",
        "存款余额同比是自算的 12 个月变化；接口给的「同比增长」是当月增量的同比，两者不是一回事。",
        "三项都是月末同比，口径调整（例如 M1 统计范围变化）会在同比上留下断点，跨年比较前先看当期口径说明。",
    ]
    payload["_meta"] = {"social": sf_meta, "deposit": dep_meta}

    out_json = Path(out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    write_json(out_json, payload)
    return payload
