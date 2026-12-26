"""全球汇率：中间价 × 离岸的十年走势，以及日元 / 欧元的交叉盘。

三张图，口径分开写清楚：

- `usd-cny`：中间价（外管局，每天 9:15 公布）与离岸 CNH（新浪日线收盘）。
  中间价是政策定价，离岸是市场价，两者的缺口本身就是读数（页面顶上的价差卡）。
- `jpy-cny`：左右轴都按「每 100 日元值多少」摆——左边是人民币（中间价），
  右边是美元（市场日线）。两条线同向：日元走强时一起涨。
  市场上习惯报「1 美元 = 160 日元」，翻成倒数就是日元兑美元，方向正好反过来。
- `eur-cny`：左轴 欧元兑人民币（中间价），右轴 欧元兑美元（市场）。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

from generators.chart_gen import (
    COLOR_ACCENT, COLOR_TEXT, COLOR_SURFACE,
    _axis_line, _base_option, _split_line,
)
from utils.chart_series import thin_option
from utils.json_io import write_json

C_CNH = "#8ea3b8"    # 离岸：灰蓝，跟中间价的金色分得开
C_JPY = "#c2532f"    # 日元：砖红
C_EUR = "#8ea3b8"    # 欧元：与离岸同色系但不同图，不冲突
YEARS = 10


def _window(df: pd.DataFrame, years: int = YEARS) -> pd.DataFrame:
    d = df.copy()
    d["日期"] = pd.to_datetime(d["日期"])
    d = d.dropna(subset=["日期"]).sort_values("日期")
    if d.empty:
        return d
    start = d["日期"].max() - pd.DateOffset(years=years)
    return d[d["日期"] >= start].reset_index(drop=True)


def _pts(dates: pd.Series, values: pd.Series, ndigits: int = 4) -> list:
    out = []
    for day, v in zip(dates, values):
        out.append([day.strftime("%Y-%m-%d"),
                    None if pd.isna(v) else round(float(v), ndigits)])
    return out


def _axis(name: str, show_split: bool = True) -> Dict[str, Any]:
    return {
        "type": "value", "name": name, "scale": True,
        "splitLine": _split_line() if show_split else {"show": False},
        "axisLine": _axis_line(),
        "axisLabel": {"color": COLOR_TEXT},
    }


def _legend(names: list) -> Dict[str, Any]:
    return {"data": names, "textStyle": {"color": COLOR_TEXT}, "top": 6,
            "left": "center", "icon": "roundRect", "itemHeight": 6, "itemWidth": 12}


def usd_chart(parity: pd.DataFrame, cnh: pd.DataFrame, years: int = YEARS) -> Dict[str, Any]:
    p = _window(parity[["日期", "美元"]].dropna(), years)
    c = _window(cnh[["日期", "收盘"]].dropna(), years)
    cny = pd.Series(p["美元"].to_numpy() / 100)
    cnh_v = pd.Series(c["收盘"].to_numpy())

    opt = _base_option()
    opt.update({
        "grid": {"top": 44, "right": 30, "bottom": 34, "left": 56},
        "legend": _legend(["中间价", "离岸 CNH"]),
        "xAxis": {"type": "time", "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": _axis("元/美元"),
        # 两条线大部分时间贴着走，把离岸放先画、中间价压在上面：
        # 重叠时看到的是政策定价，分叉时灰色从金线里露出来，一眼能认出「离岸在抢跑」
        "series": [
            {"name": "离岸 CNH", "type": "line", "data": _pts(c["日期"], cnh_v),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 1.5, "color": C_CNH, "opacity": 0.9},
             "itemStyle": {"color": C_CNH},
             "emphasis": {"lineStyle": {"width": 2.2}}},
            {"name": "中间价", "type": "line", "data": _pts(p["日期"], cny),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 2.0, "color": COLOR_ACCENT},
             "itemStyle": {"color": COLOR_ACCENT},
             "emphasis": {"lineStyle": {"width": 2.6}}},
        ],
    })
    return thin_option(opt)


def jpy_chart(parity: pd.DataFrame, usdjpy: pd.DataFrame,
              years: int = YEARS) -> Dict[str, Any]:
    p = _window(parity[["日期", "日元"]].dropna(), years)      # 元 / 100 日元
    u = _window(usdjpy[["日期", "收盘"]].dropna(), years)      # 日元 / 美元

    # 市场报价是「1 美元 = N 日元」，N 变大 = 日元变弱；取倒数换成「100 日元 = 多少美元」，
    # 与左轴「100 日元 = 多少元」同向，日元走强时两条线一起抬，不用再看反了
    usd_per_100 = pd.Series(100.0 / u["收盘"].to_numpy())

    opt = _base_option()
    opt.update({
        "grid": {"top": 44, "right": 56, "bottom": 34, "left": 50},
        # 半栏宽 + 手机宽度时，轴名会跟图例文字撞在一起；单位改挂在图例上
        "legend": _legend(["100 日元兑人民币（元）", "100 日元兑美元（美元）"]),
        "xAxis": {"type": "time", "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": [
            _axis(""),
            # 右轴十年的跨度只有 0.6~0.9，默认 0.1 一格会只剩五个刻度，
            # 两条线贴近时读不出高低；压到 0.05 一格
            dict(_axis("", show_split=False), position="right", interval=0.05),
        ],
        "series": [
            {"name": "100 日元兑人民币（元）", "type": "line",
             "data": _pts(p["日期"], p["日元"], 3),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 1.8, "color": COLOR_ACCENT},
             "itemStyle": {"color": COLOR_ACCENT}},
            {"name": "100 日元兑美元（美元）", "type": "line", "yAxisIndex": 1,
             "data": _pts(u["日期"], usd_per_100, 4),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 1.6, "color": C_JPY},
             "itemStyle": {"color": C_JPY}},
        ],
    })
    return thin_option(opt)


def eur_chart(parity: pd.DataFrame, eurusd: pd.DataFrame,
              years: int = YEARS) -> Dict[str, Any]:
    p = _window(parity[["日期", "欧元"]].dropna(), years)      # 元 / 欧元
    e = _window(eurusd[["日期", "收盘"]].dropna(), years)      # 美元 / 欧元

    opt = _base_option()
    opt.update({
        "grid": {"top": 44, "right": 56, "bottom": 34, "left": 50},
        "legend": _legend(["欧元兑人民币（元）", "欧元兑美元（美元）"]),
        "xAxis": {"type": "time", "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": [
            _axis(""),
            dict(_axis("", show_split=False), position="right"),
        ],
        "series": [
            {"name": "欧元兑人民币（元）", "type": "line",
             "data": _pts(p["日期"], p["欧元"] / 100),   # 中间价欧元列单位是分
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 1.8, "color": COLOR_ACCENT},
             "itemStyle": {"color": COLOR_ACCENT}},
            {"name": "欧元兑美元（美元）", "type": "line", "yAxisIndex": 1,
             "data": _pts(e["日期"], e["收盘"], 4),
             "showSymbol": False, "smooth": True, "connectNulls": True,
             "lineStyle": {"width": 1.6, "color": C_EUR},
             "itemStyle": {"color": C_EUR}},
        ],
    })
    return thin_option(opt)


def _pct(last: float, base: Optional[float]) -> Optional[float]:
    if not base:
        return None
    return round((last / base - 1) * 100, 2)


def build(cache_dir: Path, out_json: Path, charts_dir: Path,
          use_cache: bool = True, offline: bool = False) -> Dict[str, Any]:
    from fetchers.fx_extra import load_fx

    data = load_fx(Path(cache_dir), use_cache=use_cache, offline=offline)
    parity, cnh = data.get("parity"), data.get("cnh")
    usdjpy, eurusd = data.get("usdjpy"), data.get("eurusd")
    if parity is None or parity.empty:
        raise ValueError("中间价缺失，无法生成汇率页")

    p = parity.dropna(subset=["美元"]).sort_values("日期").reset_index(drop=True)
    rate = p["美元"] / 100
    last = float(rate.iloc[-1])
    last_date = p["日期"].iloc[-1]

    def _chg(n: int) -> Optional[float]:
        if len(rate) <= n:
            return None
        return _pct(last, float(rate.iloc[-1 - n]))

    ytd_base = rate[p["日期"] <= f"{last_date.year - 1}-12-31"]
    one_year = rate[p["日期"] >= last_date - pd.Timedelta(days=365)]

    # 离岸：与中间价同日比较，价差用 pips（万分之一）
    c = cnh.dropna(subset=["收盘"]).sort_values("日期") if cnh is not None else pd.DataFrame()
    c_last = float(c["收盘"].iloc[-1]) if len(c) else None
    # round() 遇到 numpy.float64 会返回 float64，JSON 里就成了 -400.0，
    # 模板再用 %+d 格式化会打出 %!d(float64=-400)，必须显式转 int
    spread = int(round((c_last - last) * 1e4)) if c_last is not None else None

    # 十年价差中位数，写进正文——硬编码的「+56 pips」两天就过期
    spread_med = None
    if len(c):
        merged = pd.merge(p[["日期", "美元"]], c[["日期", "收盘"]], on="日期", how="inner")
        if len(merged) > 100:
            spread_med = int(round(((merged["收盘"] - merged["美元"] / 100) * 1e4).median()))

    charts_dir = Path(charts_dir)
    charts_dir.mkdir(parents=True, exist_ok=True)
    write_json(charts_dir / "usd-cny.json", usd_chart(p, c))
    if usdjpy is not None and not usdjpy.empty:
        write_json(charts_dir / "jpy-cny.json", jpy_chart(p, usdjpy))
    if eurusd is not None and not eurusd.empty:
        write_json(charts_dir / "eur-cny.json", eur_chart(p, eurusd))

    def _side(name: str, frame: pd.DataFrame, col: str, scale: float,
              ndigits: int, invert: bool = False) -> Dict[str, Any]:
        """交叉盘的读数：最新值与近一年变动。

        `invert=True` 用来把「1 美元 = N 日元」翻成「100 日元 = 多少美元」，
        与图里的口径保持一致；变动率在翻转前后符号相同，直接按翻转后的序列算。
        """
        if frame is None or frame.empty:
            return {}
        d = frame.dropna(subset=[col]).sort_values("日期").reset_index(drop=True)

        def _v(x: float) -> float:
            return 100.0 / float(x) if invert else float(x) * scale

        v = _v(d[col].iloc[-1])
        base = d[d["日期"] >= d["日期"].iloc[-1] - pd.Timedelta(days=365)]
        chg = _pct(v, _v(base[col].iloc[0])) if len(base) > 2 else None
        return {"name": name, "value": round(v, ndigits),
                "date": d["日期"].iloc[-1].strftime("%Y-%m-%d"), "chg_1y": chg}

    # 顶层 as_of 取各子源（中间价 / 离岸 CNH / 日元 / 欧元交叉盘）的最新日期，
    # 而非固定用美元中间价日期，避免离岸或交叉盘比中间价更新时被锁死。
    _asof_dates = [last_date.strftime("%Y-%m-%d")]
    if len(c):
        _asof_dates.append(c["日期"].iloc[-1].strftime("%Y-%m-%d"))
    for _fr in (usdjpy, eurusd):
        if _fr is not None and not _fr.empty:
            _asof_dates.append(_fr["日期"].iloc[-1].strftime("%Y-%m-%d"))
    as_of_date = max(_asof_dates)

    payload: Dict[str, Any] = {
        "as_of": as_of_date,
        "value": round(last, 4),
        "cnh": round(c_last, 4) if c_last is not None else None,
        "spread_pips": spread,
        "chg_20d": _chg(20),
        "chg_60d": _chg(60),
        "ytd": _pct(last, float(ytd_base.iloc[-1])) if len(ytd_base) else None,
        "high_1y": round(float(one_year.max()), 4) if len(one_year) else None,
        "low_1y": round(float(one_year.min()), 4) if len(one_year) else None,
        "jpy": {
            "cny_per_100": _side("100 日元兑人民币", p, "日元", 1.0, 3),
            # 市场原始口径是美元兑日元，这里翻成日元兑美元，与图里的右轴一致
            "usd_per_100": _side("100 日元兑美元", usdjpy, "收盘", 1.0, 4, invert=True),
        },
        "eur": {
            # 中间价的欧元列单位是「分」（722.55 表示 7.2255 元），要 /100
            "cny": _side("欧元兑人民币", p, "欧元", 0.01, 4),
            "usd": _side("欧元兑美元", eurusd, "收盘", 1.0, 4),
        },
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "source": "中间价：外汇管理局；离岸与交叉盘：新浪财经日线",
        "note": ("中间价是每天 9:15 公布的政策定价，离岸 CNH 是市场成交价，两者大部分时间贴着走"
                 + (f"（十年价差中位 {spread_med:+d} pips）" if spread_med is not None else "")
                 + "，分开的地方就是离岸在抢跑：离岸更低（pips 为负）"
                 "说明市场价强于官方定价。交叉盘里「兑人民币」用中间价、「兑美元」用市场日线，"
                 "两者不同源，图只用来读方向与拐点，不要跨图相减。"),
    }
    write_json(Path(out_json), payload)
    return payload
