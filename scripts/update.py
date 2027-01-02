#!/usr/bin/env python3
"""
马科维兹的鸡蛋 · 数据更新主入口

串联完整数据管线：
  1. 采集数据（宏观 / 工业 / 商品 / 固收 / 流动性 / 全球利率 / 政策利率 / 货币-信用 / 进出口 / 人口）
  2. 生成 ECharts option JSON → static/charts/
  3. 同步外部数据（行业看板 Industry-Insight）
  4. 更新首页 Hero 栏市场摘要

**不写 content/**：脚本对 content/ 只读，一篇文章都不生成。文章是手写的，
自动产出的按日快照没有增量价值，还会把栏目列表冲成一串同标题的日期。
落到磁盘的只有 data/*.json（站点读数）与 static/charts/*.json（图表 option）。

行业（申万一级）不再由本站生成报告，改由独立看板承担，
数据用 --industry-insight 从上游 Pages 搬过来。

用法：
  python scripts/update.py --all                 # 全量更新
  python scripts/update.py --macro               # 仅宏观
  python scripts/update.py --industry-insight    # 仅同步行业看板
  python scripts/update.py --skip-network        # 用本地缓存（离线调试）
"""
import argparse
import json
import math
import sys
import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from utils.json_io import write_json
from utils.pipeline import cached_table, record_step, report
from utils.config import (
    CHARTS_DIR, SNAPSHOT_DIR,
    MACRO_CACHE, COMMODITY_CACHE, ALLOCATION_CACHE, INDUSTRIAL_CACHE,
    CREDIT_CACHE, LIQUIDITY_CACHE, RATES_CACHE, POLICY_CACHE, TRADE_CACHE, POPULATION_CACHE,
    UNLOCK_CACHE, SAMPLE_CACHE, FINANCE_CACHE, FX_CACHE, STOCK_CACHE, INDEX_CACHE, CHAIN_CACHE,
    TECH_CREDIT_CACHE, NG_CACHE,
)

TODAY = datetime.now().strftime("%Y-%m-%d")


def _notna(v):
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def update_macro(use_cache: bool = True, offline: bool = False):
    """宏观：采集核心宏观指标 + 利率走廊 → 图表 JSON + KPI 卡片数据（不写 content/）"""
    print("\n[宏观] 开始更新...")
    from fetchers.macro_data import fetch_all
    from generators.chart_gen import ChartGenerator

    data = fetch_all(cache_dir=str(MACRO_CACHE), use_cache=use_cache, offline=offline)

    cg = ChartGenerator(CHARTS_DIR / "macro")

    charts = {}
    # 核心宏观指标图
    if "cpi" in data and not data["cpi"].empty:
        charts["cpi"] = cg.save("cpi-yoy", cg.cpi_line(data["cpi"]))
        cg.save("cpi-mom", cg.cpi_mom_food(data["cpi"]))
    if "ppi" in data and not data["ppi"].empty:
        charts["ppi"] = cg.save("ppi-yoy", cg.ppi_line(data["ppi"]))
    if "pmi" in data and not data["pmi"].empty:
        charts["pmi"] = cg.save("pmi", cg.pmi_line(data["pmi"]))
    if "m2" in data and not data["m2"].empty:
        m2 = data["m2"]
        if "日期" in m2.columns:
            dates = m2["日期"].dt.strftime("%Y-%m").tolist()
        else:
            dates = [str(i) for i in range(len(m2))]
        val_col = None
        for c in m2.columns:
            if "M2" in c and "同比" in c:
                val_col = c
                break
        if val_col is None:
            val_col = [c for c in m2.columns if c not in ("日期", "月份", "date", "统计时间")][-1]
        charts["m2"] = cg.save("m2", cg.line_chart(
            dates,
            [{"name": "M2 同比", "data": [round(float(v), 2) if _notna(v) else None for v in m2[val_col]]}],
            "M2 同比增长 (%)",
        ))
    if "cgpi" in data and not data["cgpi"].empty:
        charts["cgpi"] = cg.save("cgpi", cg.cgpi_line(data["cgpi"]))
    if "leverage" in data and not data["leverage"].empty:
        charts["leverage"] = cg.save("leverage", cg.leverage_line(data["leverage"]))

    # 利率图表：2026-12 起只留中美国债 10Y（LPR 阶梯、SHIBOR 期限结构、
    # 中国国债收益率曲线三张图已从利率页撤下，不再出图；LPR 读数仍在 KPI 里用）
    rate_charts = {}
    if "cn_us_yield" in data and not data["cn_us_yield"].empty:
        rate_charts["cn_us_yield"] = cg.save("cn-us-yield", cg.cn_us_yield(data["cn_us_yield"]))

    # 汇率：中间价 × 离岸十年 + 日元 / 欧元交叉盘（口径见 generators/fx.py）
    try:
        from generators.fx import build as build_fx

        fx = build_fx(FX_CACHE, SNAPSHOT_DIR / "fx.json", CHARTS_DIR / "macro",
                      use_cache=use_cache, offline=offline)
        for key in ("usd-cny", "jpy-cny", "eur-cny"):
            if (CHARTS_DIR / "macro" / f"{key}.json").exists():
                rate_charts[key] = CHARTS_DIR / "macro" / f"{key}.json"
        print(f"  汇率 → 中间价 {fx['value']} / 离岸 {fx.get('cnh')}"
              f"（{fx['as_of']}，价差 {fx.get('spread_pips')} pips）")
    except Exception as exc:  # noqa: BLE001
        print(f"  汇率层跳过：{type(exc).__name__} {exc}")

    # 更新首页 KPI 卡片数据（写入 market-snapshot.json）
    _update_kpi_snapshot(data)

    print(f"[宏观] 完成 → {len(charts)} 张指标图、{len(rate_charts)} 张利率/汇率图，"
          f"KPI 卡片数据已更新（不生成文章）")


def _update_kpi_snapshot(data: dict):
    """把宏观 KPI 卡片数据写入 market-snapshot.json"""
    kpi = []

    def _fmt(v, suffix="%"):
        try:
            if v is None or (isinstance(v, float) and math.isnan(v)):
                return "—"
            return f"{float(v):.2f}{suffix}"
        except (ValueError, TypeError):
            return "—"

    def _col(df, col_pattern):
        for c in df.columns:
            if col_pattern in c:
                return df[c]
        return pd.Series(dtype=float)

    def _pct_label(series, window: int = 60, tag: str = "近5年") -> str:
        """把「历史低位」这类定性词换成可核验的分位。"""
        s = pd.to_numeric(series, errors="coerce").dropna()
        if len(s) < 12:
            return "—"
        tail = s.tail(window)
        pct = float((tail <= tail.iloc[-1]).mean() * 100)
        return f"{tag} {pct:.0f}% 分位"

    # LPR
    if "lpr" in data and not data["lpr"].empty:
        lpr = data["lpr"].dropna(subset=["1年期LPR"])
        if len(lpr):
            latest = lpr.iloc[-1]
            prev = lpr.iloc[-2] if len(lpr) > 1 else latest
            d1 = float(latest["1年期LPR"]) - float(prev["1年期LPR"]) if _notna(prev.get("1年期LPR")) else 0
            kpi.append({"label": "LPR 1Y", "value": _fmt(latest["1年期LPR"]),
                        "daily": f"{'+' if d1>=0 else ''}{d1*100:.0f}bp", "monthly": "见阶梯图",
                        "percentile": _pct_label(lpr["1年期LPR"], window=len(lpr), tag="历史")})
        if "5年期以上LPR" in lpr.columns:
            l5 = lpr.dropna(subset=["5年期以上LPR"])
            if len(l5):
                latest5 = l5.iloc[-1]
                kpi.append({"label": "LPR 5Y", "value": _fmt(latest5["5年期以上LPR"]),
                            "daily": "0bp", "monthly": "见阶梯图",
                            "percentile": _pct_label(l5["5年期以上LPR"], window=len(l5), tag="历史")})

    # CPI / PPI / PMI / M2
    def _last_val(df, col_pattern):
        for c in df.columns:
            if col_pattern in c:
                s = df[c].dropna()
                if len(s):
                    return s.iloc[-1]
        return None

    if "cpi" in data and not data["cpi"].empty:
        v = _last_val(data["cpi"], "同比")
        kpi.append({"label": "CPI 同比", "value": _fmt(v), "daily": "—", "monthly": "月度",
                    "percentile": _pct_label(_col(data["cpi"], "同比"))})
    if "ppi" in data and not data["ppi"].empty:
        v = _last_val(data["ppi"], "同比")
        kpi.append({"label": "PPI 同比", "value": _fmt(v), "daily": "—", "monthly": "月度",
                    "percentile": _pct_label(_col(data["ppi"], "同比"))})
    if "pmi" in data and not data["pmi"].empty:
        v = _last_val(data["pmi"], "制造业")
        kpi.append({"label": "制造业 PMI", "value": _fmt(v, ""), "daily": "—", "monthly": "月度",
                    "percentile": _pct_label(_col(data["pmi"], "制造业"))})

    # 读取现有 snapshot，更新 macro.kpi 字段
    snapshot_path = SNAPSHOT_DIR / "market-snapshot.json"
    try:
        if snapshot_path.exists():
            snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
        else:
            snap = {}
    except Exception:
        snap = {}

    snap["date"] = TODAY
    snap.setdefault("summary", f"马科维兹的鸡蛋 · {TODAY} 数据已更新。")
    snap.setdefault("tags", ["资产配置", "宏观"])
    snap.setdefault("macro", {})
    snap["macro"]["kpi"] = kpi
    # 周期定位不进快照：唯一可信源是 data/cycle-matrix.json。
    # 之前这里也写一份，结果快照先写、矩阵后算，两份读数永远差一轮（滞胀/衰退各说各话）。

    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    write_json(snapshot_path, snap)
    print(f"[KPI卡片] 已更新 {len(kpi)} 个指标")


def update_industrial(use_cache: bool = True, offline: bool = False):
    """工业与库存：工业增加值同比、产成品存货与库存周期四象限"""
    print("\n[工业库存] 开始更新...")
    from fetchers.industrial_data import fetch_all
    from generators.chart_gen import ChartGenerator
    from generators.industrial_cycle import build_payload, write_payload

    data = fetch_all(cache_dir=str(INDUSTRIAL_CACHE), use_cache=use_cache, offline=offline)
    value_added = data.get("value_added", pd.DataFrame())
    enterprise = data.get("enterprise", pd.DataFrame())

    if value_added.empty and enterprise.empty:
        print("[工业库存] 无有效数据，跳过")
        return

    cg = ChartGenerator(CHARTS_DIR / "macro")
    if not enterprise.empty:
        p1 = cg.save("inventory-cycle", cg.inventory_cycle(enterprise))
        p2 = cg.save("inventory-quadrant", cg.inventory_quadrant(enterprise))
        # 首页首屏窗口只有 632×292，另出一版紧凑图（标签与内边距收小、去掉纵轴标题）
        p3 = cg.save("inventory-quadrant-compact",
                     cg.inventory_quadrant(enterprise, compact=True))
        print(f"  图表: {p1}, {p2}, {p3}")

    # 2026-12：工业增加值同比那张图随美林时钟一起下线，不再出图；
    # 读数仍写进 payload["value_added"]，作为数据源凭证
    payload = build_payload(value_added, enterprise, updated=TODAY)
    path = write_payload(payload, SNAPSHOT_DIR / "industrial.json")
    kitchin = payload.get("kitchin", {})
    print(f"  状态: 库存周期 {kitchin.get('phase', '—')}"
          f"（水平位置 {kitchin.get('position', {}).get('zone', '—')}）")
    print(f"[工业库存] 完成 → {path}")


def update_commodity_axis(use_cache: bool = True, offline: bool = False):
    """商品轴：给普林格模型补上商品腿（现货长序列 + 期货短序列）"""
    print("\n[商品轴] 开始更新...")
    from fetchers.commodity_index import fetch_all
    from generators.commodity_axis import build_payload, axis_chart, write_json

    data = fetch_all(use_cache=use_cache, offline=offline)
    ccidx = data.get("ccidx", pd.DataFrame())
    spot = data.get("spot", pd.DataFrame())
    if ccidx.empty and spot.empty:
        print("[商品轴] 无有效数据，跳过")
        return

    ppi_yoy = None
    ppi_path = MACRO_CACHE / "ppi.csv"
    if ppi_path.exists():
        try:
            ppi_df = pd.read_csv(ppi_path, parse_dates=["日期"])
            col = next((c for c in ppi_df.columns if "同比" in c), None)
            if col:
                s = ppi_df[["日期", col]].dropna().sort_values("日期")
                if not s.empty:
                    ppi_yoy = float(s[col].iloc[-1])
        except Exception:
            pass

    payload = build_payload(ccidx, spot, ppi_yoy=ppi_yoy, updated=TODAY)
    path = write_json(payload, SNAPSHOT_DIR / "commodity-axis.json")
    chart = axis_chart(spot)
    if chart:
        write_json(chart, CHARTS_DIR / "macro" / "commodity-index.json")
    spot6 = payload.get("spot", {}).get("mom6")
    print(f"  商品 6M 动量: {spot6}% → 方向 {payload.get('spot', {}).get('direction')}")
    print(f"[商品轴] 完成 → {path}")



# 商品页配色：按资产语义固定，不跟着调色板索引漂移
COMMODITY_COLORS = {
    "gold": "#d33a30",
    "oil": "#f0d68e",
    "copper": "#f06057",
    "silver": "#a8a090",
    "ng": "#46bf88",
}


def update_commodity(use_cache: bool = True, offline: bool = False):
    """商品：五类外盘期货 → data/commodity.json + static/charts/commodity/"""
    print("\n[商品] 开始更新...")
    from fetchers.commodity_data import COMMODITIES, fetch_all
    from generators.chart_gen import ChartGenerator

    data = fetch_all(cache_dir=str(COMMODITY_CACHE), use_cache=use_cache, offline=offline)
    if not data:
        print("[商品] 无有效数据，跳过")
        return

    cg = ChartGenerator(CHARTS_DIR / "commodity")
    items = []
    for key in COMMODITIES:  # 按固定顺序输出，首页卡片的位置才稳定
        df = data.get(key)
        if df is None or df.empty:
            continue
        cfg = COMMODITIES[key]
        d = df.dropna(subset=["收盘"]).sort_values("日期")
        if d.empty:
            continue
        cg.save(key, cg.commodity_price(
            d, cfg["name"], cfg["unit"], color=COMMODITY_COLORS.get(key)))

        last = float(d["收盘"].iloc[-1])

        def _chg(n: int):
            # 月涨跌取 21 个交易日，不用 30 个自然日：商品有周末和假期，
            # 自然日口径会把「一个月」算成 1.4 个月，读数偏高。
            if len(d) <= n:
                return None
            base = float(d["收盘"].iloc[-1 - n])
            return round((last / base - 1) * 100, 2) if base else None

        items.append({
            "key": key,
            "name": cfg["name"],
            "unit": cfg["unit"],
            "as_of": d["日期"].iloc[-1].strftime("%Y-%m-%d"),
            "value": round(last, 2),
            "daily": _chg(1),
            "monthly": _chg(21),
        })

    payload = {"as_of": max(i["as_of"] for i in items), "items": items}
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SNAPSHOT_DIR / "commodity.json"
    write_json(path, payload)
    print(f"[商品] 完成 → {path}（{len(items)} 项，截至 {payload['as_of']}）")


def update_commodity_cot(use_cache: bool = True, offline: bool = False):
    """商品 CFTC COT：黄金/白银/铜/原油/天然气持仓 → data/commodity-cot.json + 两组图。"""
    print("\n[商品COT] CFTC 持仓报告（COMEX / NYMEX）")
    from fetchers.commodity_cot import MARKETS, fetch
    from generators.commodity_cot import build, chart_options

    df, meta = fetch(COMMODITY_CACHE, use_cache=use_cache, offline=offline)
    path = SNAPSHOT_DIR / "commodity-cot.json"
    if df is None or df.empty:
        if path.exists():
            report.fallback("商品COT", "抓取",
                            f"{meta.get('warning', '无数据')}，保留上次发布数据")
            print(f"  ⚠️ COT 无新数据，保留 {path}")
        else:
            report.missing("商品COT", "抓取", meta.get("warning", "无数据"))
            print("[商品COT] 无有效数据，跳过")
        return

    # 价格序列（日线）来自同缓存目录的商品行情，用于把走势叠加到持仓图右轴
    prices = {}
    for key in MARKETS:
        p = COMMODITY_CACHE / f"{key}.csv"
        if not p.exists():
            continue
        try:
            prices[key] = pd.read_csv(p, parse_dates=["日期"])
        except Exception:  # noqa: BLE001
            continue

    payload = build(df, prices=prices, updated=TODAY)
    write_json(path, payload)

    chart_dir = CHARTS_DIR / "commodity"
    chart_dir.mkdir(parents=True, exist_ok=True)
    for key, market in payload["markets"].items():
        opts = chart_options(market)
        write_json(chart_dir / f"cot-{key}.json", opts["position"])
        write_json(chart_dir / f"cot-{key}-osc.json", opts["osc"])
        write_json(chart_dir / f"cot-{key}-osc-month.json", opts["osc_month"])

    if meta.get("warning"):
        report.fallback("商品COT", "抓取", f"{meta['warning']}（已用可用年份生成）")
    elif meta.get("cache"):
        report.cache("商品COT", "持仓", meta.get("source", "缓存"), offline=offline)
    else:
        report.live("商品COT", "持仓", meta.get("source", ""))

    summary = []
    for key, m in payload["markets"].items():
        l = m["latest"]
        summary.append(f"{m['name']} 大机构 {l.get('noncomm_wan')} 万手 / "
                       f"商业 {l.get('comm_wan')} 万手 / 散户 {l.get('nonrep_wan')} 万手")
    print(f"  截至 {payload['as_of']}：{len(payload['markets'])} 个品种")
    for line in summary:
        print(f"  · {line}")
    print(f"[商品COT] 完成 → {path}")


def update_ng_fundamentals(use_cache: bool = True, offline: bool = False):
    """天然气：EIA 周度库存 + NOAA 度日 → data/ng-fundamentals.json + 两张图。"""
    print("\n[天然气] EIA 周度库存 + NOAA 度日")
    from fetchers.ng_fundamentals import fetch_storage, fetch_weather
    from generators.ng_fundamentals import build, storage_chart, weather_chart

    storage, s_meta = fetch_storage(NG_CACHE, use_cache=use_cache, offline=offline)
    daily, forecast, w_meta = fetch_weather(NG_CACHE, use_cache=use_cache, offline=offline)
    path = SNAPSHOT_DIR / "ng-fundamentals.json"
    warn = "；".join(x for x in (s_meta.get("warning"), w_meta.get("warning")) if x)

    if storage is None or storage.empty or daily is None or daily.empty:
        if path.exists():
            report.fallback("天然气基本面", "抓取", f"{warn or '数据不完整'}，保留上次发布数据")
            print(f"  ⚠️ 天然气基本面数据不完整，保留 {path}")
        else:
            report.missing("天然气基本面", "抓取", warn or "无数据")
            print("[天然气] 无有效数据，跳过")
        return

    payload = build(storage, daily, forecast, updated=TODAY)
    write_json(path, payload)
    chart_dir = CHARTS_DIR / "commodity"
    chart_dir.mkdir(parents=True, exist_ok=True)
    write_json(chart_dir / "ng-storage.json", storage_chart(payload["storage"]))
    write_json(chart_dir / "ng-weather.json", weather_chart(payload["weather"]))

    if warn:
        report.fallback("天然气基本面", "抓取", warn)
    elif s_meta.get("cache") or w_meta.get("cache"):
        report.cache("天然气基本面", "库存/天气", "EIA + NOAA", offline=offline)
    else:
        report.live("天然气基本面", "库存/天气", payload["source"])

    s, w = payload["storage"], payload["weather"]
    l7, f7 = w["latest_7d"], w.get("forecast_7d")

    def _f(v, fmt="+.0f", dash="-"):
        return dash if v is None else format(v, fmt)

    print(f"  库存 {s['as_of']}：{_f(s['latest'], '.0f')} BCF，周变化 {_f(s['week_chg'])}，"
          f"较5年均值 {_f(s['vs_5y_avg'])}（{_f(s['vs_5y_pct'], '+.1f')}%）")
    print(f"  度日 {w['as_of']}：近7天 {_f(l7['total'], '.0f')}（正常 {_f(l7['normal'], '.0f')}），"
          f"未来7天预测 {_f(f7['total'] if f7 else None, '.0f')} 度日")
    print(f"[天然气] 完成 → {path}")


def update_tech_credit(use_cache: bool = True, offline: bool = False):
    """美国科技公司 5Y CDS：DTCC SDR 成交回报 → data/tech-credit.json + 图表 option。"""
    print("\n[科技信用] 美国科技公司 5Y CDS 利差")
    from fetchers.tech_credit import fetch
    from generators.tech_credit import build, chart_option

    df, meta = fetch(TECH_CREDIT_CACHE, use_cache=use_cache, offline=offline)
    path = SNAPSHOT_DIR / "tech-credit.json"
    if df is None or df.empty:
        if path.exists():
            report.fallback("科技信用", "抓取",
                            f"{meta.get('warning', '无数据')}，保留上次发布数据")
            print(f"  ⚠️ CDS 无新数据，保留 {path}")
        else:
            report.missing("科技信用", "抓取", meta.get("warning", "无数据"))
            print("[科技信用] 无有效数据，跳过")
        return

    payload = build(df, updated=TODAY)
    write_json(path, payload)
    chart = chart_option(payload)
    chart_path = CHARTS_DIR / "equity" / "tech-credit.json"
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(chart_path, chart)

    if meta.get("warning"):
        report.fallback("科技信用", "抓取", f"{meta['warning']}（已用可用公司生成）")
    elif meta.get("cache"):
        report.cache("科技信用", "CDS", meta.get("source", "缓存"), offline=offline)
    else:
        report.live("科技信用", "CDS", meta.get("source", ""))

    s = payload["summary"]
    print(f"  截至 {payload['as_of']}：{s['n']} 家 · 中位 {s['median']}bp · "
          f"最紧 {s['min']['code']} {s['min']['spread']}bp / 最阔 {s['max']['code']} {s['max']['spread']}bp")
    print(f"[科技信用] 完成 → {path}")


def _yield_chart(dates: list, values: list, name: str, color: str) -> dict:
    """单序列收益率曲线图：与 charts/bond 下既有图保持同一套视觉"""
    from generators.chart_gen import (
        COLOR_AXIS, COLOR_SPLIT, COLOR_TEXT, COLOR_SURFACE, COLOR_INK_2, _base_option,
    )

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "backgroundColor": COLOR_SURFACE,
                    "borderColor": "#414a55", "borderWidth": 1,
                    "textStyle": {"color": COLOR_INK_2}},
        "grid": {"top": 50, "right": 30, "bottom": 40, "left": 60},
        "legend": {"data": [name], "textStyle": {"color": COLOR_TEXT}, "top": 10},
        "xAxis": {"type": "category", "data": dates,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": {"type": "value", "scale": True,
                  "splitLine": {"lineStyle": {"color": COLOR_SPLIT}},
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisLabel": {"color": COLOR_TEXT}},
        "series": [{
            "name": name, "type": "line", "data": values, "smooth": True,
            "showSymbol": False, "lineStyle": {"width": 2, "color": color},
            "itemStyle": {"color": color},
        }],
        "dataZoom": [
            {"type": "inside", "start": 0, "end": 100},
            {"type": "slider", "start": 0, "end": 100, "bottom": 5, "height": 16,
             "borderColor": COLOR_AXIS, "textStyle": {"color": COLOR_TEXT}},
        ],
    })
    return opt


def update_bond(use_cache: bool = True, offline: bool = False):
    """固收：中国 10Y 国债与期限利差 → data/bond.json + static/charts/bond/"""
    print("\n[固收] 开始更新...")
    from fetchers.macro_data import FETCHERS
    from generators.chart_gen import ChartGenerator

    cache_path = MACRO_CACHE / "cn_us_yield.csv"
    df = cached_table(
        "固收", "cn_us_yield", FETCHERS["cn_us_yield"], cache_path,
        use_cache=use_cache, offline=offline, max_age_hours=72,
        date_cols=("日期",),
        validate=lambda x: len(x) > 30 and "中国国债收益率10年" in x.columns,
    )

    d = df.dropna(subset=["中国国债收益率10年"]).sort_values("日期")
    if len(d) < 30:
        print("[固收] 有效样本不足，跳过")
        return

    from utils.chart_series import thin_category_data

    cg = ChartGenerator(CHARTS_DIR / "bond")
    dates = d["日期"].dt.strftime("%Y-%m").tolist()
    y10 = [round(float(v), 3) for v in d["中国国债收益率10年"]]
    # 2002 年至今约 280 个点，前端只画 800px 宽：服务端 LTTB 抽稀到 720 点内
    dates10, y10 = thin_category_data(dates, y10)
    cg.save("cn-10y", _yield_chart(dates10, y10, "中国10Y国债", "#ddba4e"))

    # 固收页的「当前 vs 一月前」曲线与宏观利率页同源。此前只在 update_macro 里
    # 写到 macro/，bond/yield-curve.json 成了再也不更新的历史文件。
    curve_cols = ("中国国债收益率2年", "中国国债收益率5年",
                  "中国国债收益率10年", "中国国债收益率30年")
    if all(c in d.columns for c in curve_cols):
        cg.save("yield-curve", cg.yield_curve(d))

    last = d.iloc[-1]
    spread_col = "中国国债收益率10年-2年"
    payload = {
        "as_of": last["日期"].strftime("%Y-%m-%d"),
        "cn10y": {
            "value": round(float(last["中国国债收益率10年"]), 2),
            "daily_bp": round(float(last["中国国债收益率10年"] - d["中国国债收益率10年"].iloc[-2]) * 100, 1),
            "monthly_bp": round(float(last["中国国债收益率10年"] - d["中国国债收益率10年"].iloc[-22]) * 100, 1),
            # 分位从 2002 起算：再往前的 10Y 序列是中债早期口径，混进来会把
            # 现在的低利率算成「历史中段」，看着像还有下行空间。
            "percentile": round(float(
                (d.loc[d["日期"] >= "2002-01-01", "中国国债收益率10年"]
                 < last["中国国债收益率10年"]).mean() * 100), 1),
            "from": "2002-01",
        },
        "cn2y": {"value": round(float(last["中国国债收益率2年"]), 2)},
    }

    if spread_col in d.columns and pd.notna(last.get(spread_col)):
        spreads = d[spread_col].dropna()
        sdates = d.loc[spreads.index, "日期"].dt.strftime("%Y-%m").tolist()
        sdates, svals = thin_category_data(
            sdates, [round(float(v), 3) for v in spreads])
        cg.save("cn-term-spread", _yield_chart(
            sdates, svals, "期限利差10Y-2Y", "#ddba4e"))
        payload["spread_10y2y"] = round(float(last[spread_col]), 3)

    # ===== 关键期限读数（2/5/10/30Y）与曲线形态 =====
    tenor_cols = [
        ("2Y", "2 年", "中国国债收益率2年"),
        ("5Y", "5 年", "中国国债收益率5年"),
        ("10Y", "10 年", "中国国债收益率10年"),
        ("30Y", "30 年", "中国国债收益率30年"),
    ]
    curve = []
    changes: dict[str, float] = {}
    for code, label, col in tenor_cols:
        if col not in d.columns:
            continue
        vals = d[["日期", col]].dropna()
        if len(vals) < 25:
            continue
        last_v = float(vals[col].iloc[-1])
        daily_bp = (last_v - float(vals[col].iloc[-2])) * 100
        monthly_bp = (last_v - float(vals[col].iloc[-23])) * 100
        hist = vals.loc[vals["日期"] >= "2002-01-01", col]
        if len(hist) < 30:
            hist = vals[col]
        pct = float((hist < last_v).mean() * 100)
        changes[code] = monthly_bp
        curve.append({
            "code": code,
            "label": label,
            "yield": round(last_v, 2),
            "daily_bp": round(daily_bp, 1),
            "monthly_bp": round(monthly_bp, 1),
            "percentile": round(pct, 1),
        })
    payload["curve"] = curve
    if "2Y" in changes and "10Y" in changes:
        d2, d10 = changes["2Y"], changes["10Y"]
        spread_chg = d10 - d2
        if d10 < 0 and d2 < 0:
            if spread_chg > 0:
                shape, tone = "牛陡", "ok"
                note = "长端与短端同步下行，短端降得更多：宽松先行，曲线走陡。"
            else:
                shape, tone = "牛平", "ok"
                note = "长端与短端同步下行，长端降得更多：增长预期走弱，久期更有价值。"
        elif d10 > 0 and d2 > 0:
            if spread_chg > 0:
                shape, tone = "熊陡", "warn"
                note = "两端同步上行，长端升得更多：通胀或供给担忧推高期限溢价。"
            else:
                shape, tone = "熊平", "warn"
                note = "两端同步上行，短端升得更多：政策收紧、资金面先紧。"
        else:
            shape, tone = "曲线扭曲", "warn"
            note = "两端方向不同：看是短端资金还是长端预期在主导，别急着下方向结论。"
        payload["curve_shape"] = {
            "label": shape,
            "tone": tone,
            "note": note,
            "chg_2y_bp": round(d2, 1),
            "chg_10y_bp": round(d10, 1),
            "spread_chg_bp": round(spread_chg, 1),
        }

    # ===== 5 年期国债 ETF 体检：收益、波动、回撤、年度表现、股债滚动相关性 =====
    def _load_close(symbol: str) -> pd.Series:
        cache = Path(ALLOCATION_CACHE) / f"{symbol}.csv"
        if not cache.exists():
            return pd.Series(dtype=float)
        try:
            df = pd.read_csv(cache, encoding="utf-8-sig", parse_dates=["date"])
            df["close"] = pd.to_numeric(df["close"], errors="coerce")
            df = df.dropna(subset=["date", "close"]).sort_values("date")
            return df.set_index("date")["close"].astype(float)
        except Exception:
            return pd.Series(dtype=float)

    bond_close = _load_close("511010")
    if len(bond_close) > 260:
        end = bond_close.index[-1]

        def _ret_since(years: int):
            cut = end - pd.DateOffset(years=years)
            hist = bond_close.loc[:cut]
            if hist.empty:
                return None
            start_d, start_v = hist.index[-1], float(hist.iloc[-1])
            days = max((end - start_d).days, 1)
            total = float(bond_close.iloc[-1]) / start_v - 1.0
            ann = (1.0 + total) ** (365.25 / days) - 1.0
            return round(total * 100, 2), round(ann * 100, 2)

        r1, r3, r5 = _ret_since(1), _ret_since(3), _ret_since(5)
        daily_rets = bond_close.pct_change().dropna()
        vol1 = None
        if len(daily_rets) >= 60:
            vol1 = float(daily_rets.tail(252).std(ddof=1) * (252 ** 0.5))

        window5 = bond_close.loc[end - pd.DateOffset(years=5):]
        nav5 = window5 / window5.iloc[0]
        dd5 = nav5 / nav5.cummax() - 1.0
        trough = dd5.idxmin()
        maxdd = float(dd5.min())
        peak = window5.loc[:trough].idxmax() if len(dd5) else None

        year_returns = []
        for y in range(bond_close.index.min().year, end.year + 1):
            yr = bond_close[bond_close.index.year == y]
            prev = bond_close[bond_close.index.year == y - 1]
            if len(yr) == 0 or len(prev) == 0:
                continue
            ret = float(yr.iloc[-1] / prev.iloc[-1] - 1.0) * 100
            year_returns.append({
                "year": str(y),
                "return_pct": round(ret, 2),
                "partial": bool(y == end.year),
            })

        corr_val = None
        eq_close = _load_close("510300")
        if len(eq_close) > 60:
            pair = pd.concat(
                [bond_close.rename("bond"), eq_close.rename("equity")],
                axis=1, join="inner",
            ).dropna()
            if len(pair) > 80:
                pr = pair.pct_change().dropna()
                roll = pr["bond"].rolling(60).corr(pr["equity"]).dropna()
                if len(roll):
                    corr_val = round(float(roll.iloc[-1]), 2)
                    weekly = roll.resample("W-FRI").last().dropna()
                    cdates = [dt.strftime("%Y-%m-%d") for dt in weekly.index]
                    cvals = [round(float(v), 3) for v in weekly.values]
                    opt = _yield_chart(cdates, cvals, "股债 60 日滚动相关性", "#6f86d6")
                    opt["yAxis"].update({"min": -1, "max": 1, "scale": False})
                    opt["series"][0]["markLine"] = {
                        "symbol": "none", "silent": True,
                        "lineStyle": {"color": "#8f887a", "type": "dashed", "width": 1},
                        "data": [{"yAxis": 0}],
                    }
                    cg.save("stock-bond-corr", opt)

        payload["etf"] = {
            "symbol": "511010",
            "name": "5年期国债ETF",
            "as_of": end.strftime("%Y-%m-%d"),
            "last_close": round(float(bond_close.iloc[-1]), 3),
            "ret_1y": r1[0] if r1 else None,
            "ret_3y_ann": r3[1] if r3 else None,
            "ret_5y_ann": r5[1] if r5 else None,
            "vol_1y": round(vol1 * 100, 2) if vol1 is not None else None,
            "max_drawdown_5y": round(maxdd * 100, 2),
            "max_drawdown_peak": peak.strftime("%Y-%m-%d") if peak is not None else None,
            "max_drawdown_trough": trough.strftime("%Y-%m-%d") if trough is not None else None,
            "calmar_5y": round((r5[1] / 100) / abs(maxdd), 2) if (r5 and maxdd < 0) else None,
            "corr_60d_equity": corr_val,
            "year_returns": year_returns,
            "source": "5年期国债ETF（511010）前复权日线，本地缓存",
        }

    path = SNAPSHOT_DIR / "bond.json"
    write_json(path, payload)
    print(f"[固收] 完成 → {path}（10Y {payload['cn10y']['value']}%，截至 {payload['as_of']}）")


def _macro_month_series(filename: str, value_col: str) -> pd.Series:
    """从宏观缓存读一条月度序列，index 用月初日期。

    统计局表的「月份」是「2026年10月份」这种中文串，且部分表的「日期」列是空的
    （m2/money_supply 就是这样），所以统一从「月份」解析，不依赖「日期」。
    """
    path = MACRO_CACHE / filename
    if not path.exists():
        return pd.Series(dtype="float64")
    try:
        df = pd.read_csv(path)
    except Exception:
        return pd.Series(dtype="float64")
    if value_col not in df.columns or "月份" not in df.columns:
        return pd.Series(dtype="float64")

    ym = df["月份"].astype(str).str.extract(r"(\d{4})\D+(\d{1,2})")
    idx = pd.to_datetime(
        {"year": pd.to_numeric(ym[0], errors="coerce"),
         "month": pd.to_numeric(ym[1], errors="coerce"),
         "day": 1}, errors="coerce")
    out = pd.Series(pd.to_numeric(df[value_col], errors="coerce").values, index=idx)
    out = out[out.index.notna()].sort_index()
    return out[~out.index.duplicated(keep="last")]


def update_cycle_matrix():
    """周期矩阵：普林格六阶段 → data/cycle-matrix.json（不联网，读宏观缓存）"""
    print("\n[周期矩阵] 开始更新...")
    from generators.cycle_matrix import ASSET_PHASE_SUGGESTION, judge_pringle

    pmi = _macro_month_series("pmi.csv", "制造业-指数")
    ppi = _macro_month_series("ppi.csv", "当月同比增长")
    m1 = _macro_month_series("money_supply.csv", "货币(M1)-同比增长")
    if m1.empty:
        m1 = _macro_month_series("m2.csv", "货币(M1)-同比增长")

    if pmi.empty or ppi.empty:
        record_step("周期矩阵", "input", False, "缺少 PMI / PPI 缓存")
        print("[周期矩阵] 缺少 PMI / PPI 缓存，跳过")
        return
    record_step("周期矩阵", "input", True, "PMI / PPI / M1 缓存完整")

    df = judge_pringle(pmi, ppi, m1 if not m1.empty else None)
    if df.empty:
        record_step("周期矩阵", "build", False, "阶段划分失败")
        print("[周期矩阵] 阶段划分失败，跳过")
        return

    last = df.iloc[-1]
    stage = int(last["阶段号"])
    info = ASSET_PHASE_SUGGESTION.get(stage, ASSET_PHASE_SUGGESTION[6])

    # 近 36 个月：覆盖一次完整的六阶段轮转，页面按 12 列 × 3 行逐月列示
    recent = [
        {
            "date": idx.strftime("%Y-%m"),
            "阶段号": int(row["阶段号"]),
            "阶段名": row["阶段名"],
        }
        for idx, row in df.tail(36).iterrows()
    ]

    payload = {
        "date": TODAY,
        "current_stage": stage,
        "current_phase": info["name"],
        "best_asset": info["best"],
        "logic": info["logic"],
        "recent_stages": recent,
    }
    path = SNAPSHOT_DIR / "cycle-matrix.json"
    write_json(path, payload)
    record_step("周期矩阵", "build", True, f"阶段 {stage} {info['name']}")
    print(f"[周期矩阵] 完成 → {path}（阶段 {stage} {info['name']}，"
          f"基于 {df.index[-1].strftime('%Y-%m')} 的 PMI/PPI/M1）")


# 配置页资产色：与 chart_gen.PALETTE 的亮色一档对齐（ETF 原始配置里的
# #c2181f / #a8801f / #e7c96a 是深底版，落在近黑印张上发闷）
ALLOC_COLORS = {"equity": "#d33a30", "bond": "#b8912f", "gold": "#f0d68e", "global": "#6f86d6"}


def _alloc_line_chart(dates: list, series: list, ymin=None) -> dict:
    """净值 / 回撤用的双线图"""
    from generators.chart_gen import (
        COLOR_ACCENT, COLOR_AXIS, COLOR_SPLIT, COLOR_TEXT, COLOR_INK_2, COLOR_SURFACE,
        _base_option,
    )

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "backgroundColor": COLOR_SURFACE,
                    "borderColor": "#414a55", "borderWidth": 1,
                    "textStyle": {"color": COLOR_INK_2}},
        "grid": {"top": 50, "right": 30, "bottom": 40, "left": 60},
        "legend": {"data": [s["name"] for s in series], "textStyle": {"color": COLOR_TEXT}, "top": 10},
        "xAxis": {"type": "category", "data": dates,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True}},
        "yAxis": {"type": "value", "scale": True,
                  "splitLine": {"lineStyle": {"color": COLOR_SPLIT}},
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisLabel": {"color": COLOR_TEXT}},
        "series": series,
        "dataZoom": [
            {"type": "inside", "start": 0, "end": 100, "backgroundColor": "transparent",
             "borderColor": COLOR_AXIS, "fillerColor": "rgba(221,186,78,0.09)",
             "handleStyle": {"color": COLOR_ACCENT}},
            {"type": "slider", "start": 0, "end": 100, "bottom": 5, "height": 16,
             "borderColor": COLOR_AXIS, "fillerColor": "rgba(221,186,78,0.09)",
             "handleStyle": {"color": COLOR_ACCENT},
             "textStyle": {"color": COLOR_TEXT}},
        ],
    })
    if ymin is not None:
        opt["yAxis"]["min"] = ymin
    return opt


def _alloc_bar_chart(names: list, values: list, colors: list) -> dict:
    """权重 / 风险贡献的水平条形图"""
    from generators.chart_gen import (
        COLOR_AXIS, COLOR_SPLIT, COLOR_INK_2, COLOR_SURFACE, _base_option,
    )

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "item", "backgroundColor": COLOR_SURFACE,
                    "borderColor": "#414a55", "textStyle": {"color": COLOR_INK_2},
                    "formatter": "{b}：{c}%"},
        "grid": {"left": 8, "right": 46, "top": 8, "bottom": 8, "containLabel": True},
        "xAxis": {"type": "value", "max": 100, "axisLine": {"show": False},
                  "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_INK_2, "fontSize": 10, "hideOverlap": True},
                  "splitLine": {"lineStyle": {"color": COLOR_SPLIT, "width": 1}}},
        "yAxis": {"type": "category", "data": names,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_INK_2, "fontSize": 12}},
        "series": [{
            "type": "bar", "barWidth": 16,
            "data": [{"name": n, "value": v, "itemStyle": {"color": c}}
                     for n, v, c in zip(names, values, colors)],
            "itemStyle": {"borderRadius": 0},
            "label": {"show": True, "position": "right", "color": COLOR_INK_2,
                      "fontSize": 12, "formatter": "{c}%"},
        }],
    })
    return opt



def _alloc_grouped_bar_chart(names: list, series: list) -> dict:
    """两组条形对照（风险平价 vs BL 目标）：权重、风险贡献共用。"""
    from generators.chart_gen import (
        COLOR_AXIS, COLOR_SPLIT, COLOR_INK_2, COLOR_SURFACE, COLOR_TEXT, _base_option,
    )

    opt = _base_option()
    opt.update({
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"},
                    "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
                    "borderWidth": 1, "textStyle": {"color": COLOR_INK_2}},
        "legend": {"data": [x["name"] for x in series],
                   "textStyle": {"color": COLOR_TEXT}, "top": 4},
        "grid": {"left": 8, "right": 46, "top": 34, "bottom": 8, "containLabel": True},
        "xAxis": {"type": "value", "axisLine": {"show": False},
                  "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_INK_2, "fontSize": 10, "hideOverlap": True},
                  "splitLine": {"lineStyle": {"color": COLOR_SPLIT, "width": 1}}},
        "yAxis": {"type": "category", "data": names,
                  "axisLine": {"lineStyle": {"color": COLOR_AXIS}},
                  "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_INK_2, "fontSize": 12}},
        "series": [
            {
                "name": item["name"], "type": "bar", "barWidth": 9, "barGap": "20%",
                "data": [round(float(v), 2) for v in item["values"]],
                "itemStyle": {"color": item["color"]},
                "label": {"show": True, "position": "right", "color": COLOR_INK_2,
                          "fontSize": 10, "formatter": "{c}%"},
            }
            for item in series
        ],
    })
    return opt


def update_allocation(use_cache: bool = True, offline: bool = False):
    """资产配置：60 日滚动协方差风险平价回测 → data/allocation.json + 4 张图"""
    print("\n[配置] 开始更新...")
    from fetchers.allocation_data import fetch_price_panel
    from generators import correlation
    from generators.chart_gen import ChartGenerator
    from generators.portfolio import DEFAULT_RF, run_backtest, sensitivity_analysis

    prices, sources = fetch_price_panel(
        str(ALLOCATION_CACHE), years=7, use_cache=use_cache, offline=offline)
    result = run_backtest(prices, lookback=120, years=5, cost_bps=5.0,
                          ewm_lambda=0.94, max_turnover=0.15, rf=DEFAULT_RF)
    sensitivity = sensitivity_analysis(prices, lookback=120, years=5, cost_bps=5.0,
                                       ewm_lambda=0.94, max_turnover=0.15, rf=DEFAULT_RF)

    cg = ChartGenerator(CHARTS_DIR / "allocation")

    # 净值：起始点用 lookback-1 那天（nav 里补的 1.0）
    nav_s, nav_b = result["strategy"]["nav"], result["benchmark"]["nav"]
    dates = [d.strftime("%Y-%m-%d") for d in nav_s.index]
    cg.save("nav", _alloc_line_chart(dates, [
        {"name": "风险平价", "type": "line", "smooth": True, "showSymbol": False,
         "data": [round(float(v), 4) for v in nav_s.values],
         "lineStyle": {"width": 2, "color": "#ddba4e"}, "itemStyle": {"color": "#ddba4e"}},
        {"name": "60/40 基准", "type": "line", "smooth": True, "showSymbol": False,
         "data": [round(float(v), 4) for v in nav_b.values],
         "lineStyle": {"width": 2, "color": "#d33a30"}, "itemStyle": {"color": "#d33a30"}},
    ]))

    dd = result["drawdown"]
    # 回撤图的纵轴按实际最大回撤取整，不固定 -100：-6%/-21% 的曲线落在 0 附近会看不出差别
    dd_min = float(min(dd["strategy"].min(), dd["benchmark"].min()) * 100)
    dd_floor = math.floor(dd_min / 5) * 5
    cg.save("drawdown", _alloc_line_chart(
        [d.strftime("%Y-%m-%d") for d in dd.index],
        [
            {"name": "风险平价", "type": "line", "smooth": True, "showSymbol": False,
             "data": [round(float(v) * 100, 2) for v in dd["strategy"]],
             "lineStyle": {"width": 2, "color": "#ddba4e"}, "itemStyle": {"color": "#ddba4e"}},
            {"name": "60/40 基准", "type": "line", "smooth": True, "showSymbol": False,
             "data": [round(float(v) * 100, 2) for v in dd["benchmark"]],
             "lineStyle": {"width": 2, "color": "#d33a30"}, "itemStyle": {"color": "#d33a30"}},
        ],
        ymin=dd_floor if dd_floor < 0 else -5,
    ))

    w = result["current_weights"]
    r = result["current_risk"]
    # 条形图按「黄金 / 固收 / 权益」从上到下，和正文里的资产顺序反着，
    # 是为了让权重最大的固收落在中间，视觉重心稳定
    order = [k for k in ("gold", "bond", "equity", "global")
             if any(x["key"] == k for x in sources)]
    labels = [f"{sources[[x['key'] for x in sources].index(k)]['asset_class']}"
              for k in order]
    cg.save("weights", _alloc_bar_chart(
        labels, [round(float(w.get(k, 0)) * 100, 2) for k in order],
        [ALLOC_COLORS[k] for k in order]))
    cg.save("risk-contribution", _alloc_bar_chart(
        labels, [round(float(r.get(k, 0)) * 100, 2) for k in order],
        [ALLOC_COLORS[k] for k in order]))

    corr = correlation.build(ALLOCATION_CACHE, CHARTS_DIR / "allocation" / "correlation.json")

    def _pct(v, digits=2):
        return None if v is None else round(float(v) * 100, digits)

    # 夏普是倍数不是百分比，别跟着 ×100——乘过头会变成 112.57
    def _num(v, digits=2):
        return None if v is None else round(float(v), digits)

    def _metrics(m: dict) -> dict:
        return {
            "total_return": _pct(m.get("total_return")),
            "annual_return": _pct(m.get("annual_return")),
            "volatility": _pct(m.get("volatility")),
            "sharpe": _num(m.get("sharpe")),
            "max_drawdown": _pct(m.get("max_drawdown")),
        }

    payload = {
        "status": "ok",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "start_date": result["start_date"].strftime("%Y-%m-%d"),
        "end_date": result["end_date"].strftime("%Y-%m-%d"),
        "observations": int(result["observations"]),
        "metrics": {
            key: _metrics(result["metrics"][key])
            for key in ("strategy", "benchmark")
        },
        "weights": [
            {
                "symbol": info["symbol"],
                "name": info["name"],
                "asset_class": info["asset_class"],
                "color": ALLOC_COLORS[info["key"]],
                "weight": round(float(w.get(info["key"], 0)) * 100, 2),
                "risk_contribution": round(float(r.get(info["key"], 0)) * 100, 2),
            }
            for info in sources
        ],
        "sources": sources,
        "parameters": {
            "strategy": "120 日窗口 EWMA 协方差风险平价（λ=0.94）",
            "rebalance": "月度再平衡，单次单向换手上限 15%，权重在区间内自然漂移",
            "lookback_days": int(result["lookback"]),
            "cost_bps": float(result["cost_bps"]),
            "ewm_lambda": float(result["ewm_lambda"]),
            "max_turnover": float(result["max_turnover"]),
            "weight_bounds": "单资产 5%–70%，不加杠杆",
            "sharpe_rf": f"{DEFAULT_RF * 100:.1f}%",
            "rf": DEFAULT_RF,
            "benchmark": "沪深300ETF 30% + 标普500ETF 30% + 5年期国债ETF 40%，同频率与成本",
        },
        "sensitivity": sensitivity,
        "correlation": corr,
    }

    path = SNAPSHOT_DIR / "allocation.json"
    write_json(path, payload)
    print(f"[配置] 完成 → {path}（{payload['start_date']} ~ {payload['end_date']}，"
          f"{payload['observations']} 个交易日）")


def update_bl(use_cache: bool = True, offline: bool = False):
    """BL：四资产协方差 → 风险平价先验 → 读取本地目标 → 调仓清单与对照回放。

    目标 data/bl-target.json 由 tools/bl-studio 在本机调观点后写入并提交，
    流水线只读它、不写它；清单 data/bl-rebalance.json 每次刷新，
    目标未变时沿用上一期清单，不把差额清零。同时生成 data/bl-compare.json：
    同一四资产面板上「风险平价 vs 当前 BL 目标」的回放与敏感性。
    """
    print("\n[BL] 四资产先验、调仓清单与风险平价对照")
    from fetchers.allocation_data import fetch_bl_panel
    from generators import bl_compare, bl_config, bl_target, correlation
    from generators.chart_gen import ChartGenerator
    from generators.portfolio import DEFAULT_RF

    # 对照回放需要 5 年 + 120 日窗口，取 7 年缓存；BL 协方差只用最近 500 日
    prices, sources = fetch_bl_panel(str(ALLOCATION_CACHE), years=7,
                                     use_cache=use_cache, offline=offline)
    cfg = bl_config.build(prices, sources)
    web_dir = Path(__file__).resolve().parent.parent / "static" / "allocation"
    bl_config.write_outputs(cfg, SNAPSHOT_DIR, web_dir / "bl-config.json")

    target = bl_target.load_target(SNAPSHOT_DIR / "bl-target.json", cfg)
    old = None
    rebalance_path = SNAPSHOT_DIR / "bl-rebalance.json"
    if rebalance_path.exists():
        try:
            old = json.loads(rebalance_path.read_bytes().decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            old = None
    rb = bl_target.build(cfg, target, old)
    bl_target.write_outputs(rb, SNAPSHOT_DIR, web_dir / "bl-rebalance.json")

    # 目标版本历史存档：只在观点组变化时追加，供回溯「上一次/历次配置」
    history_path = SNAPSHOT_DIR / "bl-target-history.json"
    old_hist = None
    if history_path.exists():
        try:
            old_hist = json.loads(history_path.read_bytes().decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            old_hist = None
    effective_since = rb.get("effective_since") or target.get("set_at")
    hist = bl_target.update_history(old_hist, rb["target"], effective_since)
    write_json(history_path, hist)

    cmp_target = {**target, "effective_since": effective_since}
    try:
        compare = bl_compare.build(
            prices, cfg, cmp_target, lookback=120, years=5, cost_bps=5.0,
            ewm_lambda=0.94, max_turnover=0.15, max_weight=0.70,
            min_weight=0.05, rf=DEFAULT_RF, start_date=effective_since,
        )
    except ValueError as exc:
        # 刚保存的新目标可能落在最近交易日之后（周末/节假日保存、行情未更新），
        # 此时保留上一期对照数据，不因「起点后不足 2 天」中断整条 BL 流水线。
        print(f"  配置以来对照暂未更新（{exc}）；沿用已有 bl-compare.json 与图表")
        return

    series = compare.pop("_series", {})
    compare["correlation"] = correlation.build_from_assets(
        cfg, CHARTS_DIR / "allocation" / "bl-correlation.json")

    cg = ChartGenerator(CHARTS_DIR / "allocation")
    if series:
        cg.save("bl-nav", _alloc_line_chart(series["dates"], [
            {"name": "风险平价", "type": "line", "smooth": True, "showSymbol": False,
             "data": series["nav_risk_parity"],
             "lineStyle": {"width": 2, "color": "#ddba4e"},
             "itemStyle": {"color": "#ddba4e"}},
            {"name": "BL 目标", "type": "line", "smooth": True, "showSymbol": False,
             "data": series["nav_bl_target"],
             "lineStyle": {"width": 2, "color": "#6f86d6"},
             "itemStyle": {"color": "#6f86d6"}},
        ]))
        dd_values = series["dd_risk_parity"] + series["dd_bl_target"]
        dd_floor = math.floor(min(dd_values) / 5) * 5 if dd_values else -5
        cg.save("bl-drawdown", _alloc_line_chart(
            series["dd_dates"], [
                {"name": "风险平价", "type": "line", "smooth": True, "showSymbol": False,
                 "data": series["dd_risk_parity"],
                 "lineStyle": {"width": 2, "color": "#ddba4e"},
                 "itemStyle": {"color": "#ddba4e"}},
                {"name": "BL 目标", "type": "line", "smooth": True, "showSymbol": False,
                 "data": series["dd_bl_target"],
                 "lineStyle": {"width": 2, "color": "#6f86d6"},
                 "itemStyle": {"color": "#6f86d6"}},
            ],
            ymin=dd_floor if dd_floor < 0 else -5,
        ))
    names = [w["name"] for w in compare["weights"]]
    cg.save("bl-weights", _alloc_grouped_bar_chart(names, [
        {"name": "风险平价", "color": "#ddba4e",
         "values": [w["risk_parity"] for w in compare["weights"]]},
        {"name": "BL 目标", "color": "#6f86d6",
         "values": [w["bl_target"] for w in compare["weights"]]},
    ]))
    cg.save("bl-risk-contribution", _alloc_grouped_bar_chart(names, [
        {"name": "风险平价", "color": "#ddba4e",
         "values": [w["rc_risk_parity"] for w in compare["weights"]]},
        {"name": "BL 目标", "color": "#6f86d6",
         "values": [w["rc_bl_target"] for w in compare["weights"]]},
    ]))
    bl_compare.write_outputs(compare, SNAPSHOT_DIR)

    vols = " / ".join(f"{a['name']} {a['vol'] * 100:.1f}%" for a in cfg["assets"])
    wts = " / ".join(f"{a['name']} {a['weight_rp'] * 100:.1f}%" for a in cfg["assets"])
    print(f"  截至 {cfg['as_of']}，年化波动：{vols}")
    print(f"  风险平价先验：{wts}")
    print(f"  目标设定 {rb['set_at']} · 单边换手 {rb['turnover_pp']}pp · " +
          ("观点为零，目标＝先验" if all(abs(t) < 1e-9 for t in target["tilts"])
           else f"已设 {sum(abs(t) >= 1e-9 for t in target['tilts'])} 条观点"))
    m = compare["metrics"]
    if compare.get("sample_sufficient"):
        ret_txt = (f"风险平价年化 {m['risk_parity']['annual_return']}% / "
                   f"BL 目标 {m['bl_target']['annual_return']}%")
    else:
        ret_txt = (f"风险平价区间累计 {m['risk_parity']['total_return']}% / "
                   f"BL 目标区间累计 {m['bl_target']['total_return']}%（样本不足 60 日，不年化）")
    print(f"  配置以来对照 {compare['start_date']}~{compare['end_date']}（{compare['observations']} 个交易日）："
          f"{ret_txt}（最大回撤 {m['risk_parity']['max_drawdown']}% vs {m['bl_target']['max_drawdown']}%）")
    print(f"  → {SNAPSHOT_DIR / 'bl-compare.json'}")


def update_chain(use_cache: bool = True, offline: bool = False):
    """产业链拆解：人工清单 + 当日快照 → data/chain.json"""
    print("\n[产业链] AI 链与集成电路链的环节快照")
    from fetchers.chain_quote import fetch_chain_quotes
    from generators import chain as chain_gen

    spec = chain_gen.load_spec(SNAPSHOT_DIR / "chain-spec.json")
    codes = [c["code"] for st in spec["stages"] for c in st["companies"]]
    quotes, meta = fetch_chain_quotes(
        codes, CHAIN_CACHE, SNAPSHOT_DIR / "index-quotes.json",
        use_cache=use_cache, offline=offline,
    )
    payload = chain_gen.build(spec, quotes, meta)
    path = chain_gen.write_outputs(payload, SNAPSHOT_DIR)
    c, q = payload["counts"], payload["quote"]
    print(f"  {c['stages']} 个环节 / {c['companies']} 家公司，"
          f"行情覆盖 {c['quoted_stages']} 段（{q['status']}）")
    print(f"  截至 {payload['as_of']} → {path}")


def update_sample_portfolios(use_cache: bool = True, offline: bool = False):
    """首页样本组合：上证综指 / 国债 10Y / 黄金 / 风险平价 / 60-40 → data/sample-portfolios.json"""
    print("\n[样本组合] 开始更新...")
    from fetchers.sample_data import fetch_panel
    from generators.sample_portfolio import build

    prices, sources = fetch_panel(
        str(SAMPLE_CACHE), years=6, use_cache=use_cache, offline=offline)
    payload = build(prices, lookback=120, years=5, cost_bps=5.0,
                    ewm_lambda=0.94, max_turnover=0.15)
    payload["status"] = "ok"
    payload["generated_at"] = datetime.now().astimezone().replace(microsecond=0).isoformat()
    payload["sources"] = sources

    path = SNAPSHOT_DIR / "sample-portfolios.json"
    write_json(path, payload)
    w = payload["window"]
    print(f"[样本组合] 完成 → {path}（{w['start']} ~ {w['end']}，{w['observations']} 个交易日）")


def update_macro_indicators(use_cache: bool = True, offline: bool = False):
    """P0 指标层：信用脉冲 / M1-M2 / PMI 动能 / PPI-CPI / ERP，合成四象限。"""
    from generators.macro_indicators import build

    print("\n[指标层] 信用、货币、PMI、通胀与估值")
    payload = build(
        CREDIT_CACHE,
        SNAPSHOT_DIR / "macro-indicators.json",
        CHARTS_DIR / "macro" / "quadrant.json",
        use_cache=use_cache,
        offline=offline,
        macro_cache=MACRO_CACHE,
    )
    c = payload["composite"]
    print(f"  增长分 {c['growth']} / 通胀分 {c['inflation']} → {c['quadrant']}")
    for ind in payload["indicators"]:
        print(f"  {ind['label']:14s} {ind['value']:>8} {ind['unit']:4s} 分位 {ind['percentile']}")




def update_liquidity(use_cache: bool = True, offline: bool = False):
    """流动性层：FDR007 资金面 + AA 中票信用利差（日频）。"""
    from generators.liquidity import build as build_liquidity

    print("\n[流动性层] 资金面与信用利差")
    payload = build_liquidity(
        LIQUIDITY_CACHE,
        SNAPSHOT_DIR / "liquidity.json",
        CHARTS_DIR / "macro",
        use_cache=use_cache,
        offline=offline,
    )
    for ind in payload["indicators"]:
        print(f"  {ind['label']:10s} {ind['value']:>8} {ind['unit']:3s} "
              f"分位 {ind['percentile']:>5}  {ind['tag']}")
    if payload.get("regime"):
        print(f"  合读：{payload['regime']['name']} —— {payload['regime']['asset']}")

    # 两块主体：货币供应（M0/M1/M2 + 剪刀差）、社融滚动与存款
    from generators.money_flow import build as build_money_flow

    flow = build_money_flow(
        FINANCE_CACHE,
        MACRO_CACHE / "money_supply.csv",
        SNAPSHOT_DIR / "money-flow.json",
        CHARTS_DIR / "macro",
        use_cache=use_cache,
        offline=offline,
    )
    mo = flow.get("money") or {}
    for item in mo.get("items", []):
        print(f"  {item['label']:10s} {item['value']:>6}{item['unit']}  同比")
    if mo.get("scissors"):
        print(f"  剪刀差 M1−M2   {mo['scissors']['value']:+.1f} pct")
    fi = flow.get("financing") or {}
    if fi.get("social"):
        so = fi["social"]
        yoy = so.get("yoy")
        print(f"  社融 12M 滚动  {so['roll']:.2f} 万亿"
              + (f"（同比 {yoy:+.1f}%）" if yoy is not None else ""))
    if fi.get("deposit"):
        dp = fi["deposit"]
        print(f"  存款余额      {dp['balance']:.1f} 万亿  同比 {dp['yoy']:.2f}%")


def update_rates(use_cache: bool = True, offline: bool = False):
    """全球利率层：美债 10Y 实际利率（TIPS）+ 中美名义/实际利差（日频）+ 美联储点阵图。"""
    from fetchers.fomc_dots import fetch_fed_dots, fetch_target_range
    from generators.fed_dots import build as build_fed_dots, chart_option as fed_dots_chart
    from generators.real_rates import build as build_rates

    print("\n[全球利率层] 美债实际利率与中美利差")
    payload = build_rates(
        RATES_CACHE,
        SNAPSHOT_DIR / "real-rates.json",
        CHARTS_DIR / "macro",
        use_cache=use_cache,
        offline=offline,
    )
    for ind in payload.get("indicators", []):
        print(f"  {ind['label']:16s} {ind['value']:>8} {ind['unit']:3s} "
              f"分位 {ind['percentile']:>5}  {ind['tag']}")
    if payload.get("regime"):
        print(f"  合读：{payload['regime']['name']} —— {payload['regime']['asset']}")

    # 美联储点阵图：SEP 季度更新，抓取失败不阻断利率层，保留旧文件即可
    try:
        dots = fetch_fed_dots(RATES_CACHE, use_cache=use_cache, offline=offline)
        if dots:
            target = fetch_target_range(RATES_CACHE, use_cache=use_cache, offline=offline)
            fed = build_fed_dots(dots, target)
            write_json(SNAPSHOT_DIR / "fed-dots.json", fed)
            write_json(CHARTS_DIR / "macro" / "fed-dots.json", fed_dots_chart(dots, fed))
            med = " / ".join(f"{m['label']} {m['text']}" for m in fed["medians"])
            print(f"  点阵图（{fed['meeting_label']}）中位：{med}")
            if target:
                print(f"  当前目标区间：{target['lower']:.2f}%–{target['upper']:.2f}%"
                      f"（截至 {target['as_of']}）")
        else:
            print("  点阵图：无可用 SEP 数据，跳过")
    except Exception as exc:  # noqa: BLE001
        print(f"  点阵图更新失败，保留旧文件：{type(exc).__name__} {exc}")

    # 美债曲线 + 信用利差长历史（FRED）：失败不阻断利率层
    try:
        from generators.us_curve import build as build_us_curve
        curve = build_us_curve(RATES_CACHE, SNAPSHOT_DIR / "us-curve.json",
                               CHARTS_DIR / "macro", use_cache=use_cache, offline=offline)
        if curve.get("curve"):
            c = curve["curve"]
            print(f"  美债曲线（{c['as_of']}）10Y−2Y {c['spread_10y2y']}% · {c['shape']}")
        else:
            print("  美债曲线：无可用数据，保留旧文件")
    except Exception as exc:  # noqa: BLE001
        print(f"  美债曲线更新失败，保留旧文件：{type(exc).__name__} {exc}")


def update_policy(offline: bool = False):
    """政策利率层：央行公开市场操作（隔夜 / 7 天逆回购）操作利率 + 利率走廊图。"""
    from fetchers.liquidity_data import fetch_repo_fixing_history
    from fetchers.policy_rate import fetch_omo
    from generators.policy import build as build_policy
    from generators.rate_corridor import write_chart

    print("\n[政策利率层] OMO 隔夜与 7 天逆回购")
    payload = build_policy(fetch_omo(POLICY_CACHE, offline=offline),
                           SNAPSHOT_DIR / "policy-rates.json")
    for key in ("omo_1d", "omo_7d"):
        card = payload.get(key)
        if not card:
            print(f"  {key:8s} 无近期操作")
            continue
        chg = card.get("chg_bp")
        chg_txt = f"{chg:+.0f}bp" if chg is not None else "—"
        amt = f"{card['amount']:.0f} 亿" if card.get("amount") else ""
        print(f"  {card['label']:8s} {card['value']:.2f}%  {card['date']}  "
              f"较上次 {chg_txt}  {amt}")

    # 利率走廊：政策利率（阶跃）+ DR001 / DR007（日频），十年窗口。
    # 长历史走 chinamoney 的历史窗口接口，按年回补，失败不阻断政策层。
    try:
        fdr, meta = fetch_repo_fixing_history(LIQUIDITY_CACHE, years=10, offline=offline)
        omo_1d = payload.get("omo_1d") or {}
        path = write_chart(fdr, CHARTS_DIR / "macro" / "rate-corridor.json",
                           overnight_rate=omo_1d.get("value"), years=10)
        last = fdr["date"].max().strftime("%Y-%m-%d") if len(fdr) else "—"
        print(f"  利率走廊 → {path}（DR 至 {last}）")
        with_meta = meta
        if with_meta.get("warning"):
            print(f"  提示：{with_meta['warning']}")
    except Exception as exc:
        print(f"  利率走廊图跳过：{type(exc).__name__} {exc}")


def update_money_credit():
    """货币-信用周期：M2 同比 × 信用脉冲 → data/money-credit.json + 四象限图"""
    print("\n[货币-信用] 开始更新...")
    from generators.money_credit import axes, build, chart_option, credit_impulse

    m2 = _macro_month_series("money_supply.csv", "货币和准货币(M2)-同比增长")
    if m2.empty:
        m2 = _macro_month_series("m2.csv", "货币和准货币(M2)-同比增长")
    loans_path = CREDIT_CACHE / "new_loans.csv"
    if m2.empty or not loans_path.exists():
        record_step("货币-信用", "input", False, "缺少 M2 或新增贷款缓存")
        print("[货币-信用] 缺少 M2 或新增贷款缓存，跳过")
        return
    record_step("货币-信用", "input", True, "M2 / 新增贷款缓存完整")

    loans = pd.read_csv(loans_path, parse_dates=["date"]).set_index("date")["value"]
    payload = build(m2, loans, updated=TODAY)
    path = SNAPSHOT_DIR / "money-credit.json"
    write_json(path, payload)

    ax = axes(m2, credit_impulse(loans))
    chart_path = CHARTS_DIR / "macro" / "money-credit.json"
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(chart_path, chart_option(ax))
    # 首页首屏那个窗口只有 632×340，另出一版紧凑图（标签拆两行、藏中位线文字）
    compact_path = CHARTS_DIR / "macro" / "money-credit-compact.json"
    write_json(compact_path, chart_option(ax, compact=True))

    q = payload["quadrant"]
    record_step("货币-信用", "build", True, q["name"])
    print(f"[货币-信用] 完成 → {path}（{q['name']}，占优 {q['asset']}；"
          f"M2 {payload['money']['value']}%，信用脉冲 {payload['credit']['value']}%）")


def update_unlock(use_cache: bool = True, offline: bool = False):
    """解禁速览：月度解禁 × 大盘月度收益 + 未来个股解禁表 → data/unlock.json"""
    print("\n[解禁速览] 限售股解禁")
    from fetchers.unlock_data import (
        detail_window, fetch_indexes, fetch_unlock_detail, fetch_unlock_summary,
    )
    from generators.unlock import build, chart_option

    summary, _ = fetch_unlock_summary(UNLOCK_CACHE, use_cache=use_cache, offline=offline)
    if summary is None or summary.empty:
        print("[解禁速览] 汇总数据为空，跳过")
        return

    start, end = detail_window()
    detail, _ = fetch_unlock_detail(UNLOCK_CACHE, start, end,
                                    use_cache=use_cache, offline=offline)
    indexes, _ = fetch_indexes(UNLOCK_CACHE, use_cache=use_cache, offline=offline)

    payload = build(summary, detail, indexes, today=datetime.now(), updated=TODAY)
    path = SNAPSHOT_DIR / "unlock.json"
    write_json(path, payload)

    chart_path = CHARTS_DIR / "equity" / "unlock-monthly.json"
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(chart_path, chart_option(payload))

    st = payload["stats"]
    print(f"[解禁速览] 完成 → {path}（未来 30 天 {st['next30']['n']} 只 / "
          f"{st['next30']['mv']:.0f} 亿元；表格 {len(payload['upcoming'])} 只）")


def update_stock_diagnosis(codes: list[str] | None = None, use_cache: bool = True,
                           offline: bool = False):
    """个股诊断：单只 A 股 → data/stock-diagnosis-<code>.json + 两张图。

    codes 为空时默认 000001.SH（平安银行）。多只时逐只抓，单只失败不影响其他。
    股票名单缓存供前端搜索框联想；默认股票另写一份 index 模板读的摘要。
    """
    print("\n[个股诊断] 财务排雷与十年走势")
    STOCK_CACHE.mkdir(parents=True, exist_ok=True)
    from fetchers.stock_diagnosis import (
        fetch_dividend, fetch_financials, fetch_industry, fetch_pe, fetch_pledge,
        fetch_price, fetch_stock_list, norm_code,
    )
    from generators.stock_diagnosis import build, search_index, write_outputs

    web_dir = Path(__file__).resolve().parent.parent / "static" / "equity" / "diagnosis" / "data"

    # 股票名单（搜索联想）：失败不阻断诊断主体
    try:
        stock_list, list_meta = fetch_stock_list(STOCK_CACHE, use_cache=use_cache, offline=offline)
        write_json(SNAPSHOT_DIR / "stock-list.json", stock_list)
        # 前端搜索框按需加载的紧凑副本，避免把 5500+ 条 option 内联进诊断页 HTML
        write_json(web_dir / "stock-list.json", search_index(stock_list))
        name_map = {x["code"]: x["name"] for x in stock_list}
        print(f"  股票名单 → {len(stock_list)} 只（{list_meta.get('source', '—')}）")
    except Exception as exc:  # noqa: BLE001
        report.fallback("个股诊断", "名单", f"获取失败：{exc}")
        name_map = {}
        print(f"  ⚠️ 股票名单获取失败，名称用代码占位：{exc}")

    # codes 为空时保留已生成的股票全部重跑（避免 --all 把多只清单重置成 1 只）；
    # 若从未生成过，才回退到默认 000001.SH。
    if not codes:
        index_path = SNAPSHOT_DIR / "stock-diagnosis-index.json"
        prior = []
        if index_path.exists():
            try:
                prior = json.loads(index_path.read_text(encoding="utf-8")).get("stocks", [])
            except Exception:
                prior = []
        codes = list(prior) if prior else ["000001.SH"]
    targets = codes
    done = []
    for raw in targets:
        pure, sina = norm_code(raw)
        if not sina:
            report.error("个股诊断", raw, "无法识别的股票代码")
            print(f"  ⚠️ {raw}: 代码无法识别，跳过")
            continue
        try:
            price, m_price = fetch_price(pure, sina, STOCK_CACHE, use_cache=use_cache, offline=offline)
            pe, m_pe = fetch_pe(pure, STOCK_CACHE, use_cache=use_cache, offline=offline)
            div, m_div = fetch_dividend(pure, sina, STOCK_CACHE, use_cache=use_cache, offline=offline)
            fin, m_fin = fetch_financials(pure, sina, STOCK_CACHE, use_cache=use_cache, offline=offline)
            pledge, m_pledge = fetch_pledge(pure, STOCK_CACHE, use_cache=use_cache, offline=offline)
            industry, m_industry = fetch_industry(pure, SNAPSHOT_DIR)

            if price is None or price.empty:
                report.missing("个股诊断", raw, "行情为空")
                print(f"  ⚠️ {raw}: 行情为空，跳过")
                continue

            payload = build(
                {"price": price, "pe": pe, "dividend": div,
                 "financials": fin, "pledge": pledge},
                {"name": name_map.get(pure), "industry": industry,
                 "price": m_price, "pe": m_pe, "dividend": m_div,
                 "financials": m_fin, "pledge": m_pledge, "industry_meta": m_industry},
                pure, sina, updated=TODAY,
            )
            paths = write_outputs(
                payload, price, pe, div,
                SNAPSHOT_DIR, CHARTS_DIR / "equity" / "diagnosis", pure,
                web_dir=web_dir,
            )
            done.append(pure)
            h = payload["health"]["summary"]
            print(f"  {pure} {payload['name']}（{industry or '行业—'}）: {payload['as_of']} 收盘 "
                  f"{payload['price']['close'] if payload['price'] else '—'}，"
                  f"PE {payload['peTTM']}，股息率 {payload['divYield']}%，"
                  f"排雷 {h['danger']}红/{h['warn']}黄/{h['ok']}绿，{len(paths)} 张图")
            # 默认股票写一份 index 摘要给 Hugo 直接渲染首屏
            if pure == "000001":
                write_json(SNAPSHOT_DIR / "stock-diagnosis.json", payload)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            report.error("个股诊断", raw, f"{type(exc).__name__}: {exc}")
            print(f"  ⚠️ {raw}: {type(exc).__name__} {exc}")

    # 已生成清单（供前端快速判断哪些代码可查）
    write_json(SNAPSHOT_DIR / "stock-diagnosis-index.json",
               {"stocks": done, "default": "000001", "updated": TODAY})
    print(f"[个股诊断] 完成 → {len(done)} 只，清单 {SNAPSHOT_DIR / 'stock-diagnosis-index.json'}")
    return done


def update_trade(use_cache: bool = True, offline: bool = False):
    """进出口：海关月度 → data/trade.json + 同比图"""
    print("\n[进出口] 开始更新...")
    from fetchers.trade_data import fetch
    from generators.trade import build, chart_option

    df, meta = fetch(TRADE_CACHE, use_cache=use_cache, offline=offline)
    if df is None or df.empty:
        print("[进出口] 无有效数据，跳过")
        return
    payload = build(df, updated=TODAY)
    path = SNAPSHOT_DIR / "trade.json"
    write_json(path, payload)

    chart_path = CHARTS_DIR / "macro" / "trade.json"
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(chart_path, chart_option(payload))
    print(f"[进出口] 完成 → {path}（{payload['as_of']}，出口 "
          f"{payload['exports']['yoy']}% / 进口 {payload['imports']['yoy']}%）")

    # 细项表：海关「主要商品」月报，选摘 21 + 16 项，同比/环比自算
    try:
        from fetchers.customs_detail import fetch as fetch_detail
        from generators.trade_detail import build as build_detail

        detail, dmeta = fetch_detail(FINANCE_CACHE, use_cache=use_cache, offline=offline)
        if detail is None or detail.empty:
            print("[进出口] 细项为空，跳过表格")
            return
        dpayload = build_detail(detail, df, updated=TODAY)
        dpath = SNAPSHOT_DIR / "trade-detail.json"
        write_json(dpath, dpayload)
        print(f"[进出口] 细项 → {dpath}（出口 {len(dpayload['export']['items'])} 项 / "
              f"进口 {len(dpayload['import']['items'])} 项，{dpayload['as_of']}）")
        if dmeta.get("warning"):
            print(f"  提示：{dmeta['warning']}")
    except Exception as exc:  # noqa: BLE001
        print(f"[进出口] 细项表跳过：{type(exc).__name__} {exc}")


def update_population(use_cache: bool = True, offline: bool = False):
    """人口趋势：世界银行 WDI 年度 → data/population.json + 总图 + 年龄结构两图"""
    print("\n[人口] 开始更新...")
    from fetchers.population_data import fetch, fetch_age
    from generators.population import (
        births_tfr_option, build, chart_option, pyramid_option,
    )

    raw = fetch(POPULATION_CACHE, use_cache=use_cache, offline=offline)
    # 结构数据和主口径分开抓：34 个序列里挂掉几个不影响总人口那张图
    try:
        age = fetch_age(POPULATION_CACHE, use_cache=use_cache, offline=offline)
    except Exception as exc:  # noqa: BLE001
        age = None
        print(f"  年龄结构跳过：{type(exc).__name__} {exc}")
    try:
        payload = build(raw, age, updated=TODAY)
    except (ValueError, KeyError) as exc:
        print(f"[人口] 数据不足，跳过：{exc}")
        return

    path = SNAPSHOT_DIR / "population.json"
    write_json(path, payload)

    chart_path = CHARTS_DIR / "macro" / "population.json"
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(chart_path, chart_option(payload))
    # 出生人口与生育率来自主口径，不依赖 34 个年龄组序列是否抓全
    births_tfr = births_tfr_option(payload)
    if births_tfr:
        write_json(CHARTS_DIR / "macro" / "population-births.json", births_tfr)
    if payload.get("age"):
        write_json(CHARTS_DIR / "macro" / "population-pyramid.json", pyramid_option(payload))
    n = 1 + (1 if births_tfr else 0) + (1 if payload.get("age") else 0)
    print(f"[人口] 完成 → {path}（{payload['as_of']}，总人口 "
          f"{payload['total_yi']} 亿，65+ {payload['share65']}%，{n} 张图）")


def update_industry_insight(code: bool = False, prune: bool = False,
                            offline: bool = False):
    """同步独立看板 Industry-Insight 的数据到 static/equity/industry/data/。

    这不是「生成」而是「搬运」：看板前端与归档都在另一个仓库（GitHub Actions 每日 06:00
    跑数），这里只把结果拉到本站，页面才能在自己的域名下打开而不是 iframe 嵌别人。
    拉不到时保留本地归档，但向管线报告登记降级，严格模式下会以非 0 退出。
    """
    from fetchers.industry_insight import sync

    try:
        result = sync(code=code, prune=prune, offline=offline)
    except Exception as exc:  # noqa: BLE001
        report.fallback("行业看板", "sync", f"同步失败，沿用本地归档：{exc}")
        print(f"  ⚠️ 行业看板同步失败，沿用本地已有数据：{exc}")
        result = None

    # 无论同步成功与否都要重建概览快照：Hugo 模板读不到 static/ 下的看板数据，
    # 只能用 data/industry.json。本地 latest.json 存在就能出，同步失败也不阻断概览。
    try:
        from pathlib import Path
        from generators.industry_overview import build
        board = Path(__file__).resolve().parent.parent / "static" / "equity" / "industry" / "data"
        if (board / "latest.json").exists():
            snap = build(board, SNAPSHOT_DIR / "industry.json")
            print(f"  [行业洞察] 概览快照 → data/industry.json（{snap['date']}，{snap['count']} 个行业）")
    except Exception as exc:  # noqa: BLE001
        report.fallback("行业洞察", "overview", f"快照生成失败：{exc}")
        print(f"  ⚠️ 行业洞察概览快照生成失败：{exc}")
    return result


def update_events(use_cache: bool = True, offline: bool = False):
    """事件驱动：人工核定清单 + 华尔街见闻抓取 → data/events.json。

    抓取失败或离线时降级用 .cache/event_feed.json；连缓存都没有就只出人工清单。
    """
    print("\n[事件驱动] 未来 180 天大事件日历（人工清单 + 自动抓取）")
    from datetime import date
    from generators.event_calendar import build, write

    feed = None
    if not offline:
        try:
            from fetchers.event_feed import fetch, load_cache
            feed = fetch(days=180)
            print(f"  [抓取] {feed['count']} 条候选，状态 {feed['status']}")
        except Exception as exc:  # noqa: BLE001 - 抓取失败不能拦住整次构建
            print(f"  ⚠️ 事件抓取失败：{type(exc).__name__}: {exc}")
    if not feed and use_cache:
        try:
            from fetchers.event_feed import load_cache
            feed = load_cache()
            if feed:
                print(f"  [抓取·缓存] {feed.get('count', 0)} 条候选（截至 {feed.get('as_of', '?')}）")
        except Exception as exc:  # noqa: BLE001
            print(f"  ⚠️ 抓取缓存不可用：{exc}")
    if not feed:
        print("  [抓取] 本次没有可用抓取数据，只出人工核定清单")

    payload = build(today=date.today(), window_days=180, feed=feed)
    path = write(payload, SNAPSHOT_DIR / "events.json")
    meta = payload.get("feed_meta") or {}
    print(f"[事件驱动] 完成 → {path}（{payload['total']} 个事件，"
          f"{payload['high_count']} 个高影响，自动融合 {meta.get('added', 0)} 条，"
          f"去重 {meta.get('deduped', 0)} 条，窗口 {payload['window']['start']} ~ "
          f"{payload['window']['end']}）")
    return payload


def update_index_quotes(use_cache: bool = True, offline: bool = False):
    """指数速览：上证/沪深300/创业板/科创50 的当日分时 + 近期日线 → 概览卡片与详情页。"""
    print("\n[指数速览] 四个宽基指数的当日分时与近期走势")
    from fetchers.index_quote import fetch_all
    from generators.index_quote import build, write_outputs

    rows = fetch_all(INDEX_CACHE, use_cache=use_cache, offline=offline)
    payload = build(rows)
    if not payload["order"]:
        report.missing("指数速览", "全部", "四个指数均无可用数据")
        print("  ⚠️ 四个指数都没有数据，保留旧文件")
        return None
    paths = write_outputs(payload, SNAPSHOT_DIR / "index-quotes.json", CHARTS_DIR)
    print(f"[指数速览] 完成 → {paths[0]}（{len(payload['order'])} 只，"
          f"截至 {payload['as_of']}，图表 {len(paths) - 1} 张）")
    return payload


def update_freshness():
    """扫描 data/*.json 的日期字段，输出宏观页统一的新鲜度提示。"""
    from generators.freshness import build, write

    payload = build(SNAPSHOT_DIR)
    path = write(payload, SNAPSHOT_DIR / "freshness.json")
    report.live("新鲜度", "scan", f"核验 {payload['total']} 个模块")
    print(f"[新鲜度] {payload['ok_count']}/{payload['total']} 项在窗口内，"
          f"超期 {len(payload['stale'])} 项 → {path}")
    return payload


def update_signals():
    """每日信号快照 + 周度 diff + 月度复盘 → data/signals.json + data/signal-history.json"""
    from generators.signals import build as build_signals

    payload = build_signals(SNAPSHOT_DIR, SNAPSHOT_DIR / "signal-history.json",
                            SNAPSHOT_DIR / "signals.json")
    ag = payload["agreement"]
    print(f"[信号快照] {payload['as_of']} · {ag['label']}（一致度 {ag['score']}）"
          f" · {payload['weekly']['summary']} → {SNAPSHOT_DIR / 'signals.json'}")
    return payload


def update_cma(use_cache: bool = True, offline: bool = False):
    """CMA 预期收益与情景压力测试 → data/cma.json（协方差与回测同源）"""
    from fetchers.allocation_data import fetch_price_panel
    from generators.cma import build as build_cma
    from generators.portfolio import ewma_covariance

    market = None
    try:
        prices, sources = fetch_price_panel(str(ALLOCATION_CACHE), years=7,
                                            use_cache=use_cache, offline=offline)
        order = [k for k in ("equity", "bond", "gold", "global") if k in prices.columns]
        if len(order) >= 2:
            returns = prices[order].pct_change().dropna().tail(500)
            cov = ewma_covariance(returns, lam=0.94) * 252
            names = {s["key"]: s["name"] for s in sources if s.get("key") in order}
            market = {
                "order": order,
                "names": names,
                "vols": {k: float(cov.loc[k, k] ** 0.5) for k in order},
                "cov": [[float(cov.loc[i, j]) for j in order] for i in order],
            }
    except Exception as exc:  # noqa: BLE001
        print(f"  [CMA] 价格面板不可用，退回 BL 协方差：{type(exc).__name__} {exc}")

    payload = build_cma(SNAPSHOT_DIR, SNAPSHOT_DIR / "cma.json", market=market)
    p = payload.get("portfolio") or {}
    print(f"[CMA] rf {payload['rf']}% · 组合预期年化 {p.get('expected_return', '—')}%"
          f" / 波动 {p.get('volatility', '—')}% / 夏普 {p.get('sharpe', '—')}"
          f" · 情景 {len(payload.get('scenarios') or [])} 个 → {SNAPSHOT_DIR / 'cma.json'}")
    return payload


def update_global_macro(use_cache: bool = True, offline: bool = False):
    """全球宏观（美国就业/通胀、欧日央行、美元与人民币）→ data/global-macro.json"""
    from generators.global_macro import build as build_global

    payload = build_global(RATES_CACHE, SNAPSHOT_DIR, SNAPSHOT_DIR / "global-macro.json",
                           use_cache=use_cache, offline=offline)
    print(f"[全球宏观] 截至 {payload.get('as_of') or '—'} · {len(payload.get('blocks') or [])} 组"
          f" → {SNAPSHOT_DIR / 'global-macro.json'}")
    return payload


def update_methodology():
    """方法与数据总页 → data/methodology.json（读 freshness 与模型版本日志）"""
    from generators.methodology import build as build_methodology

    payload = build_methodology(SNAPSHOT_DIR, SNAPSHOT_DIR / "model-changelog.json",
                                SNAPSHOT_DIR / "methodology.json")
    print(f"[方法与数据] {len(payload.get('sources') or [])} 个模块 · "
          f"{len(payload.get('changelog') or [])} 条版本日志 → {SNAPSHOT_DIR / 'methodology.json'}")
    return payload


def main():
    # allow_abbrev=False：argparse 默认允许前缀缩写，--industry 会被当成
    # --industry-insight 的缩写悄悄跑起来，看着像「旧命令还活着」。
    parser = argparse.ArgumentParser(description="马科维兹的鸡蛋 · 数据更新", allow_abbrev=False)
    parser.add_argument("--all", action="store_true", help="更新全部板块")
    parser.add_argument("--macro", action="store_true", help="仅宏观")
    parser.add_argument("--commodity", action="store_true", help="仅商品")
    parser.add_argument("--cot", "--gold-cot", dest="cot", action="store_true",
                        help="仅商品 CFTC COT 持仓（黄金/白银/铜/原油/天然气）")
    parser.add_argument("--ng", action="store_true",
                        help="仅天然气库存与度日（EIA 周度库存 / NOAA 度日）")
    parser.add_argument("--bond", action="store_true", help="仅固收")
    parser.add_argument("--cycle", action="store_true", help="仅周期矩阵")
    parser.add_argument("--allocation", action="store_true", help="仅资产配置回测")
    parser.add_argument("--bl", action="store_true", help="仅 BL 配置器（四资产协方差 + 风险平价先验）")
    parser.add_argument("--industrial", action="store_true", help="仅工业增加值与库存周期")
    parser.add_argument("--axis", action="store_true", help="仅商品轴（普林格商品腿）")
    parser.add_argument("--indicators", action="store_true", help="仅 P0 宏观指标层")
    parser.add_argument("--liquidity", action="store_true", help="仅流动性层（DR007 / 信用利差）")
    parser.add_argument("--rates", action="store_true", help="仅全球利率层（美债实际利率 / 中美利差）")
    parser.add_argument("--money-credit", action="store_true", help="仅货币-信用周期（M2 × 信用脉冲）")
    parser.add_argument("--policy", action="store_true", help="仅政策利率层（OMO 隔夜 / 7 天逆回购）")
    parser.add_argument("--unlock", action="store_true", help="仅解禁速览（月度解禁 × 大盘收益）")
    parser.add_argument("--stock", nargs="*", metavar="CODE",
                        help="个股诊断：跟一个或多个股票代码，如 000001.SH 600519；"
                             "只给 --stock 不带代码则默认 000001.SH")
    parser.add_argument("--rebuild-industry", action="store_true",
                        help="重建个股行业固化表（申万一级成分反查，约 20 秒；CI 不跑）")
    parser.add_argument("--portfolios", action="store_true", help="仅首页样本组合回测")
    parser.add_argument("--trade", action="store_true", help="仅进出口贸易（海关月度）")
    parser.add_argument("--population", action="store_true", help="仅人口趋势（世界银行 WDI）")
    parser.add_argument("--events", action="store_true", help="仅事件驱动（未来180天大事件日历）")
    parser.add_argument("--indices", action="store_true", help="仅指数速览（上证/沪深300/创业板/科创50 分时）")
    parser.add_argument("--chain", action="store_true", help="仅产业链拆解（AI 链 / 集成电路链的环节快照）")
    parser.add_argument("--tech-credit", action="store_true", help="仅科技信用（美国科技公司 5Y CDS 利差）")
    parser.add_argument("--freshness", action="store_true", help="仅扫描数据新鲜度")
    parser.add_argument("--signals", action="store_true",
                        help="仅每日信号快照 + 周度 diff + 月度复盘")
    parser.add_argument("--cma", action="store_true",
                        help="仅 CMA 预期收益与情景压力测试")
    parser.add_argument("--global-macro", action="store_true",
                        help="仅全球宏观（美国就业/通胀、欧日央行、美元与人民币）")
    parser.add_argument("--methodology", action="store_true",
                        help="仅方法与数据总页（来源/截止日历/版本日志）")
    parser.add_argument("--industry-insight", action="store_true", help="同步行业看板 Industry-Insight 数据")
    parser.add_argument("--ii-code", action="store_true", help="同步时连前端代码一起覆盖")
    parser.add_argument("--ii-prune", action="store_true", help="同步时清理归档窗口外的日快照")
    parser.add_argument("--industry", action="store_true", help="（已停用）不再生成本地行业报告")
    parser.add_argument("--skip-network", action="store_true",
                        help="全程离线：只读本地缓存，任何模块都不得发起网络请求")
    parser.add_argument("--allow-stale", action="store_true",
                        help="允许「网络失败但已回退旧缓存」以 0 退出；默认严格模式返回 1")
    args = parser.parse_args()

    # --stock 单独出现（nargs="*" 返回空列表）也当作选中，默认 000001.SH
    stock_selected = args.stock is not None

    if args.industry:
        print("--industry 已停用：行业报告不再由本站生成，改由 /equity/industry/ 看板承担。")
        print("如需同步看板数据：python scripts/update.py --industry-insight")
        sys.exit(2)

    offline = args.skip_network
    # use_cache 恒为 True：在线时接受新鲜缓存以少打接口；离线则由 offline 强制不联网。
    # 旧版把 use_cache 写成 not offline，反而让部分只认 use_cache 的模块在离线时去抓网络。
    use_cache = True
    report.configure(offline=offline, strict=not args.allow_stale)

    # 行业固化表重建：一次性维护动作，完成即退出（不进常规任务列表）
    if args.rebuild_industry:
        from fetchers.stock_diagnosis import rebuild_industry_map
        m = rebuild_industry_map(SNAPSHOT_DIR)
        print(f"[个股诊断] 行业固化表重建完成 → {len(m)} 只（{SNAPSHOT_DIR / 'stock-industry.json'}）")
        sys.exit(0)

    tasks = [
        ("macro", args.macro, lambda: update_macro(use_cache=use_cache, offline=offline)),
        ("industrial", args.industrial,
         lambda: update_industrial(use_cache=use_cache, offline=offline)),
        ("axis", args.axis, lambda: update_commodity_axis(use_cache=use_cache, offline=offline)),
        ("commodity", args.commodity,
         lambda: update_commodity(use_cache=use_cache, offline=offline)),
        ("commodity-cot", args.commodity or args.cot,
         lambda: update_commodity_cot(use_cache=use_cache, offline=offline)),
        ("ng-fundamentals", args.commodity or args.ng,
         lambda: update_ng_fundamentals(use_cache=use_cache, offline=offline)),
        ("bond", args.bond, lambda: update_bond(use_cache=use_cache, offline=offline)),
        ("cycle", args.cycle, update_cycle_matrix),
        ("indicators", args.indicators,
         lambda: update_macro_indicators(use_cache=use_cache, offline=offline)),
        ("liquidity", args.liquidity,
         lambda: update_liquidity(use_cache=use_cache, offline=offline)),
        ("rates", args.rates, lambda: update_rates(use_cache=use_cache, offline=offline)),
        ("policy", args.policy, lambda: update_policy(offline=offline)),
        ("money-credit", args.money_credit, update_money_credit),
        ("trade", args.trade, lambda: update_trade(use_cache=use_cache, offline=offline)),
        ("population", args.population,
         lambda: update_population(use_cache=use_cache, offline=offline)),
        ("unlock", args.unlock, lambda: update_unlock(use_cache=use_cache, offline=offline)),
        ("stock", stock_selected,
         lambda: update_stock_diagnosis(codes=args.stock, use_cache=use_cache, offline=offline)),
        ("portfolios", args.portfolios,
         lambda: update_sample_portfolios(use_cache=use_cache, offline=offline)),
        ("events", args.events,
         lambda: update_events(use_cache=use_cache, offline=offline)),
        ("indices", args.indices,
         lambda: update_index_quotes(use_cache=use_cache, offline=offline)),
        ("chain", args.chain, lambda: update_chain(use_cache=use_cache, offline=offline)),
        ("tech-credit", args.tech_credit,
         lambda: update_tech_credit(use_cache=use_cache, offline=offline)),
        ("industry-insight", args.industry_insight or args.ii_code or args.ii_prune,
         lambda: update_industry_insight(code=args.ii_code, prune=args.ii_prune,
                                         offline=offline)),
        ("allocation", args.allocation,
         lambda: update_allocation(use_cache=use_cache, offline=offline)),
        ("bl", args.bl, lambda: update_bl(use_cache=use_cache, offline=offline)),
        ("global-macro", args.global_macro,
         lambda: update_global_macro(use_cache=use_cache, offline=offline)),
        # 信号快照依赖周期矩阵/工业/货币-信用/流动性，放在它们之后
        ("signals", args.signals, update_signals),
        # CMA 依赖回测权重与协方差，放在 allocation / bl 之后
        ("cma", args.cma, lambda: update_cma(use_cache=use_cache, offline=offline)),
        # 放在最后：全量更新后立刻按新日期扫描，个别模块失败也能在页面/日志里看出来
        ("freshness", args.freshness, update_freshness),
        ("methodology", args.methodology, update_methodology),
    ]

    selected_flags = [selected for _, selected, _ in tasks]
    run_all = args.all or not any(selected_flags)
    for name, selected, fn in tasks:
        if not (run_all or selected):
            continue
        try:
            fn()
        except Exception as exc:  # 单块失败继续跑完，末尾统一非 0 退出
            traceback.print_exc()
            report.error("步骤", name, f"{type(exc).__name__}: {exc}")

    print("\n" + report.summary())
    code = report.exit_code()
    if code == 0:
        print("\n✅ 数据更新完成")
    else:
        print("\n⚠️ 数据更新存在降级/失败；数据文件已尽量保留上次可用值，请查看上方汇总。")
        print("   如需带着旧数据继续部署：python scripts/update.py --all --allow-stale")
    sys.exit(code)


if __name__ == "__main__":
    main()
