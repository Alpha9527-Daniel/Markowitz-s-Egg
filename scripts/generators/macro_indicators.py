"""
P0 宏观指标层：把零散读数合成一个能判断的状态。

五个原始指标（都能月度更新、都能溯源）：
  信用脉冲    新增贷款 12 个月滚动和的同比变化      → 增长，领先 2-3 季
  M1-M2 剪刀差 资金活化程度                        → 增长，领先 1-2 季
  PMI 动能    制造业 PMI 的 3 个月变化              → 增长，同步偏前
  PPI-CPI 差  利润在上下游之间怎么分                → 风格，不判好坏
  ERP         1/PE_TTM(沪深300) − 10Y 国债          → 估值，越高股票越便宜

合成：
  增长分 = 0.4×信用脉冲 + 0.3×M1M2 + 0.3×PMI动能（都取近 5 年滚动分位）
  通胀分 = 0.5×CPI 同比 + 0.5×PPI 同比（同上）
两个分数以 50 为界得到四象限。PPI-CPI 不塞进通胀分——它讲的是分配，不是水位，
塞进去等于把同一个 PPI 信号算两遍。

局限写在这里，别装在没写：
  · PMI 分项（新订单、产成品库存）AKShare 没有月度接口，这里只能用总指数的动能替代；
  · 社融存量同比取不到（接口已废），信用脉冲用新增贷款口径，比社融窄；
  · 分位是"近 5 年"，跨越了不同的货币环境，只做横向比较，不当绝对阈值。
"""
from __future__ import annotations

from utils.json_io import write_json

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import akshare as ak
import pandas as pd

from fetchers.credit_data import fetch_money_supply, fetch_new_loans
from fetchers.macro_data import FETCHERS as MACRO_FETCHERS

try:
    from utils.config import MACRO_CACHE
    from utils.pipeline import cached_table, report
except ImportError:  # pragma: no cover
    from scripts.utils.config import MACRO_CACHE
    from scripts.utils.pipeline import cached_table, report

PCTL_WINDOW = 60  # 月度指标的滚动分位窗口（近 5 年）


def pct_rank(series: pd.Series) -> Optional[float]:
    """当前值在近 5 年里的分位（0-100）。样本不足 24 期返回 None。"""
    s = series.dropna().tail(PCTL_WINDOW)
    if len(s) < 24:
        return None
    return round(float((s <= s.iloc[-1]).mean() * 100), 1)


def rolling_pct(series: pd.Series, min_periods: int = 24) -> pd.Series:
    """逐月滚动分位，用于画状态迁移轨迹。"""
    out = []
    vals = series
    for i in range(len(vals)):
        if i + 1 < min_periods:
            out.append(float("nan"))
            continue
        win = vals.iloc[max(0, i - PCTL_WINDOW + 1): i + 1]
        out.append(float((win <= vals.iloc[i]).mean() * 100))
    return pd.Series(out, index=series.index)


def _monthly(series: pd.Series) -> pd.Series:
    """统一成月末索引，方便几个指标对齐。"""
    s = series.copy()
    s.index = pd.to_datetime(s.index)
    return s.groupby([s.index.year, s.index.month]).last()


def _month_index(df: pd.DataFrame) -> pd.DatetimeIndex:
    """缓存里优先用已标准化的「日期」，没有就从中文「月份」解析。"""
    if "日期" in df.columns:
        dates = pd.to_datetime(df["日期"], errors="coerce")
        if dates.notna().any():
            return pd.DatetimeIndex(dates)
    if "月份" in df.columns:
        text = df["月份"].astype(str).str.replace("年", "-", regex=False) \
            .str.replace("月份", "", regex=False).str.replace("月", "", regex=False)
        return pd.DatetimeIndex(pd.to_datetime(text, format="%Y-%m", errors="coerce"))
    if "date" in df.columns:
        return pd.DatetimeIndex(pd.to_datetime(df["date"], errors="coerce"))
    return pd.DatetimeIndex([])


def _series(df: pd.DataFrame, value_col: str) -> pd.Series:
    if df.empty or value_col not in df.columns:
        return pd.Series(dtype=float)
    out = pd.Series(pd.to_numeric(df[value_col], errors="coerce").values,
                    index=_month_index(df)).dropna()
    out = out[~out.index.isna()].sort_index()
    return out[~out.index.duplicated(keep="last")]


def _fetch_pe() -> pd.DataFrame:
    raw = ak.stock_index_pe_lg(symbol="沪深300")
    out = pd.DataFrame({
        "date": pd.to_datetime(raw["日期"], errors="coerce"),
        "pe": pd.to_numeric(raw["滚动市盈率"], errors="coerce"),
    }).dropna()
    if out.empty:
        raise ValueError("沪深300 PE 接口返回空表")
    return out.sort_values("date").reset_index(drop=True)


def _cpi_ppi(cache_dir: Path, macro_cache: Path, use_cache: bool,
             offline: bool) -> tuple[pd.Series, pd.Series]:
    cpi = cached_table("指标层", "cpi", MACRO_FETCHERS["cpi"], macro_cache / "cpi.csv",
                       use_cache=use_cache, offline=offline, date_cols=("日期",))
    ppi = cached_table("指标层", "ppi", MACRO_FETCHERS["ppi"], macro_cache / "ppi.csv",
                       use_cache=use_cache, offline=offline, date_cols=("日期",))
    return _series(cpi, "全国-同比增长"), _series(ppi, "当月同比增长")


def _pmi(macro_cache: Path, use_cache: bool, offline: bool) -> pd.Series:
    df = cached_table("指标层", "pmi", MACRO_FETCHERS["pmi"], macro_cache / "pmi.csv",
                      use_cache=use_cache, offline=offline, date_cols=("日期",))
    return _series(df, "制造业-指数")


def _pe_and_yield(cache_dir: Path, macro_cache: Path, use_cache: bool,
                  offline: bool) -> tuple[pd.Series, pd.Series]:
    pe = cached_table("指标层", "pe", _fetch_pe, cache_dir / "index_pe.csv",
                      use_cache=use_cache, offline=offline, date_cols=("date",))
    pe_s = pd.Series(pd.to_numeric(pe["pe"], errors="coerce").values,
                     index=pd.to_datetime(pe["date"], errors="coerce")) \
        if not pe.empty and {"pe", "date"}.issubset(pe.columns) else pd.Series(dtype=float)
    pe_s = pe_s.dropna().sort_index()

    y = cached_table("指标层", "cn10y", MACRO_FETCHERS["cn_us_yield"],
                     macro_cache / "cn_us_yield.csv",
                     use_cache=use_cache, offline=offline, date_cols=("日期",))
    y10 = _series(y, "中国国债收益率10年")
    return pe_s, y10


def _quadrant(growth: float, inflation: float) -> tuple[str, str, str]:
    if growth >= 50 and inflation < 50:
        return "复苏", "增长转强、通胀还低", "权益为主，债券次之，商品等需求确认"
    if growth >= 50 and inflation >= 50:
        return "过热", "增长强、通胀高", "商品与资源占优，债券最差，权益看盈利能否跑赢利率"
    if growth < 50 and inflation >= 50:
        return "滞胀", "增长弱、通胀高", "现金与商品，权益杀估值，债券等通胀见顶"
    return "衰退", "增长弱、通胀低", "债券最稳，权益等政策，商品等需求"


def quadrant_option(history: List[Dict[str, Any]], growth: float, inflation: float) -> Dict[str, Any]:
    """增长-通胀四象限：历史轨迹 + 当前位置。"""
    # (名称, x0, y0, x1, y1, 底色)；x=增长分，y=通胀分
    zones = [
        ("过热", 50, 50, 100, 100, "rgba(240, 96, 87, 0.07)"),
        ("滞胀", 0, 50, 50, 100, "rgba(240, 96, 87, 0.12)"),
        ("复苏", 50, 0, 100, 50, "rgba(221, 186, 78, 0.07)"),
        ("衰退", 0, 0, 50, 50, "rgba(168, 160, 144, 0.04)"),
    ]
    mark_data = [
        [
            {"name": name, "xAxis": x0, "yAxis": y0,
             "itemStyle": {"color": color},
             "label": {"show": True, "position": "insideTopLeft", "color": "#8f887a",
                       "fontSize": 11, "fontFamily": "Noto Sans SC, sans-serif"}},
            {"xAxis": x1, "yAxis": y1},
        ]
        for name, x0, y0, x1, y1, color in zones
    ]

    return {
        "backgroundColor": "transparent",
        "animation": False,
        "tooltip": {
            "trigger": "item",
            "backgroundColor": "#141a21", "borderColor": "#414a55", "borderWidth": 1,
            "textStyle": {"color": "#d8d3c6"},
        },
        "grid": {"left": 52, "right": 28, "top": 28, "bottom": 44},
        "xAxis": {
            "type": "value", "min": 0, "max": 100,
            "name": "增长分", "nameLocation": "middle", "nameGap": 28,
            "nameTextStyle": {"color": "#a8a090", "fontSize": 11},
            "axisLine": {"lineStyle": {"color": "#2a3038"}},
            "axisTick": {"show": False},
            "splitLine": {"lineStyle": {"color": "#171d26"}},
            "axisLabel": {"color": "#8f887a", "fontSize": 10},
        },
        "yAxis": {
            "type": "value", "min": 0, "max": 100,
            "name": "通胀分", "nameLocation": "middle", "nameGap": 36,
            "nameTextStyle": {"color": "#a8a090", "fontSize": 11},
            "axisLine": {"lineStyle": {"color": "#2a3038"}},
            "axisTick": {"show": False},
            "splitLine": {"lineStyle": {"color": "#171d26"}},
            "axisLabel": {"color": "#8f887a", "fontSize": 10},
        },
        "series": [
            {
                "type": "line",
                "name": "状态轨迹",
                # 每个点带月份名，悬停能看到是哪个月；图下另有逐月列示
                "data": [{"name": h["date"], "value": [h["growth"], h["inflation"]]}
                         for h in history[-36:]],
                "showSymbol": True,
                "symbolSize": 3,
                "itemStyle": {"color": "#ddba4e", "opacity": 0.5},
                "lineStyle": {"color": "#ddba4e", "width": 1, "opacity": 0.45},
                "markArea": {"silent": True, "data": mark_data},
            },
            {
                "type": "scatter",
                "name": "当月",
                "data": [[growth, inflation]],
                "symbolSize": 11,
                "itemStyle": {"color": "#f06057", "borderColor": "#07090c", "borderWidth": 2},
                "label": {
                    "show": True, "position": "left", "distance": 7,
                    "formatter": "当月", "color": "#f2eee4", "fontSize": 11,
                },
                "z": 10,
            },
        ],
    }


def build(
    cache_dir: Path,
    snapshot_path: Path,
    chart_target: Path | None = None,
    use_cache: bool = True,
    offline: bool = False,
    macro_cache: Path | None = None,
) -> Dict[str, Any]:
    # 离线时直接复用上次结果，整层不碰网络；有缓存的 fetcher 也能独立跑，
    # 但复用整份快照可以保证象限图与上次页面读数完全一致。
    if offline and snapshot_path.exists():
        report.cache("指标层", "snapshot", "离线复用 macro-indicators.json", offline=True)
        return json.loads(snapshot_path.read_text(encoding="utf-8"))

    cache_dir = Path(cache_dir)
    macro_cache = Path(macro_cache) if macro_cache else MACRO_CACHE
    loans, loans_meta = fetch_new_loans(cache_dir, use_cache=use_cache, offline=offline)
    money, money_meta = fetch_money_supply(cache_dir, use_cache=use_cache, offline=offline)

    # ---- 1. 信用脉冲：12 个月滚动和的同比变化
    loan_s = loans.set_index("date")["value"].sort_index()
    roll = loan_s.rolling(12).sum()
    impulse = (roll / roll.shift(12) - 1) * 100
    impulse = impulse.dropna()

    # ---- 2. M1-M2 剪刀差
    m = money.set_index("date").sort_index()
    m1m2 = (m["m1_yoy"] - m["m2_yoy"]).dropna()

    # ---- 3. PMI 动能（3 个月变化）
    pmi = _pmi(macro_cache, use_cache, offline).sort_index()
    pmi_mom = (pmi - pmi.shift(3)).dropna()

    # ---- 4. PPI-CPI 剪刀差
    cpi_s, ppi_s = _cpi_ppi(cache_dir, macro_cache, use_cache, offline)
    gap = (ppi_s - cpi_s.reindex(ppi_s.index)).dropna()

    # ---- 5. ERP
    pe_s, y10 = _pe_and_yield(cache_dir, macro_cache, use_cache, offline)
    # erp 必须在 required 之前算出来：序列不足时要靠它触发「沿用上次结果」，
    # 否则引用未赋值变量会抛 UnboundLocalError，连降级路径都走不到。
    if pe_s.empty or y10.empty:
        erp = pd.Series(dtype=float)
    else:
        y10_m = y10.sort_index()
        pe_idx = pd.to_datetime(pe_s.index)
        y10_at_pe = y10_m.reindex(y10_m.index.union(pe_idx)).sort_index().ffill().reindex(pe_idx)
        erp = pd.Series((100 / pe_s.values - y10_at_pe.values), index=pe_idx).dropna()

    required = {
        "credit_impulse": impulse, "m1_m2": m1m2, "pmi_mom": pmi_mom,
        "ppi_cpi": gap, "erp": erp, "cpi": cpi_s, "ppi": ppi_s,
    }
    missing = [k for k, s in required.items() if len(s) < 24]
    if missing:
        if snapshot_path.exists():
            report.fallback("指标层", "snapshot",
                            f"缺少序列 {'、'.join(missing)}，沿用上次结果")
            return json.loads(snapshot_path.read_text(encoding="utf-8"))
        raise ValueError(f"指标层原始序列不足：{'、'.join(missing)}")

    def last(s: pd.Series) -> tuple[float, str]:
        return round(float(s.iloc[-1]), 2), s.index[-1].strftime("%Y-%m-%d")

    impulses = last(impulse)
    m1m2_v = last(m1m2)
    pmi_v = last(pmi_mom)
    gap_v = last(gap)
    erp_v = last(erp)
    cpi_v = last(cpi_s)
    ppi_v = last(ppi_s)

    p = {
        "credit_impulse": pct_rank(impulse),
        "m1_m2": pct_rank(m1m2),
        "pmi_mom": pct_rank(pmi_mom),
        "ppi_cpi": pct_rank(gap),
        "erp": pct_rank(erp),
        "cpi": pct_rank(cpi_s),
        "ppi": pct_rank(ppi_s),
    }

    growth = round(0.4 * p["credit_impulse"] + 0.3 * p["m1_m2"] + 0.3 * p["pmi_mom"], 1)
    inflation = round(0.5 * p["cpi"] + 0.5 * p["ppi"], 1)
    phase, phase_note, phase_asset = _quadrant(growth, inflation)

    indicators: List[Dict[str, Any]] = [
        {
            "id": "credit_impulse", "label": "信用脉冲", "value": impulses[0], "unit": "%",
            "as_of": impulses[1], "percentile": p["credit_impulse"], "direction": "growth",
            "note": "新增人民币贷款 12 个月滚动和的同比变化，领先增长 2–3 个季度",
            "caveat": "已落在近五年最低区间：信用在收缩，不是增速放缓" if (p["credit_impulse"] or 100) <= 10 else "",
            "source": "PBOC 新增人民币贷款（东财）",
        },
        {
            "id": "m1_m2", "label": "M1−M2 剪刀差", "value": m1m2_v[0], "unit": "pct",
            "as_of": m1m2_v[1], "percentile": p["m1_m2"], "direction": "growth",
            "note": "M1 同比减 M2 同比；为正说明钱在活化、企业在动",
            "caveat": "分位高只代表比过去五年好，绝对值仍为负，属于边际改善而非活化" if (m1m2_v[0] < 0 and (p["m1_m2"] or 0) > 80) else "",
            "source": "PBOC M1/M2（东财）",
        },
        {
            "id": "pmi_mom", "label": "PMI 动能", "value": pmi_v[0], "unit": "pt",
            "as_of": pmi_v[1], "percentile": p["pmi_mom"], "direction": "growth",
            "note": "制造业 PMI 三个月变化；分项新订单−产成品库存缺月度接口，这里用总指数动能替代",
            "caveat": "总指数仍在荣枯线下，动能只是不再恶化" if (p["pmi_mom"] or 0) > 50 else "",
            "source": "统计局 PMI（东财）",
        },
        {
            "id": "ppi_cpi", "label": "PPI−CPI 剪刀差", "value": gap_v[0], "unit": "pct",
            "as_of": gap_v[1], "percentile": p["ppi_cpi"], "direction": "style",
            "note": "为正上游占优、为负下游占优；这是利润分配信号，不判好坏",
            "caveat": "分位指的是剪刀差宽度，不能当通胀高低的读数用" if (p["ppi_cpi"] or 0) > 80 else "",
            "source": "统计局 CPI/PPI（东财）",
        },
        {
            "id": "erp", "label": "股权风险溢价", "value": erp_v[0], "unit": "%",
            "as_of": erp_v[1], "percentile": p["erp"], "direction": "valuation",
            "note": "1/PE_TTM(沪深300) − 10 年国债；越高说明股票相对债券越便宜",
            "caveat": "",
            "source": "乐咕乐股 PE + 中债 10Y",
        },
    ]

    # ---- 状态迁移轨迹（近 36 个月）
    idx = pd.date_range(
        start=max(impulse.index.min(), m1m2.index.min(), pmi_mom.index.min()),
        end=min(impulse.index.max(), m1m2.index.max(), pmi_mom.index.max()),
        freq="MS",
    )
    g_hist = (0.4 * rolling_pct(impulse.reindex(idx).ffill())
              + 0.3 * rolling_pct(m1m2.reindex(idx).ffill())
              + 0.3 * rolling_pct(pmi_mom.reindex(idx).ffill()))
    i_hist = (0.5 * rolling_pct(cpi_s.reindex(idx).ffill())
              + 0.5 * rolling_pct(ppi_s.reindex(idx).ffill()))
    history = [
        {"date": d.strftime("%Y-%m"), "growth": round(float(g), 1), "inflation": round(float(i), 1)}
        for d, g, i in zip(idx, g_hist, i_hist)
        if pd.notna(g) and pd.notna(i)
    ][-36:]

    monthly = [x["as_of"] for x in indicators if x["id"] != "erp"]
    daily = [x["as_of"] for x in indicators if x["id"] == "erp"]
    # 逐月象限：与图表轨迹同源，页面上按月列示，避免「有点无线索」
    quadrant_history = [
        {"date": h["date"], "quadrant": _quadrant(h["growth"], h["inflation"])[0]}
        for h in history
    ]
    payload = {
        "as_of": max(x["as_of"] for x in indicators),
        "as_of_monthly": max(monthly) if monthly else None,
        "as_of_daily": max(daily) if daily else None,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "window": PCTL_WINDOW,
        "indicators": indicators,
        "composite": {
            "growth": growth,
            "inflation": inflation,
            "quadrant": phase,
            "quadrant_note": phase_note,
            "quadrant_asset": phase_asset,
            "weights": {"growth": {"credit_impulse": 0.4, "m1_m2": 0.3, "pmi_mom": 0.3},
                        "inflation": {"cpi": 0.5, "ppi": 0.5}},
        },
        "history": history,
        "quadrant_history": quadrant_history,
        "limitations": [
            "PMI 分项（新订单、产成品库存）无月度公开接口，PMI 动能用总指数替代",
            "社融存量同比接口已失效，信用脉冲用新增人民币贷款口径，比社融窄",
            "分位是近 5 年滚动，跨越不同货币环境，只做横向比较",
        ],
        "sources": [loans_meta["source"], money_meta["source"], "统计局", "中债"],
    }

    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(snapshot_path, payload)

    if chart_target:
        chart_target.parent.mkdir(parents=True, exist_ok=True)
        write_json(chart_target, quadrant_option(history, growth, inflation))
    return payload
