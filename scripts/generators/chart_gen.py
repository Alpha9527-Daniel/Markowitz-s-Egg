"""
图表生成器：把采集到的数据转成 ECharts option JSON

输出到 static/charts/ 下，供博客文章通过 chart_data 引用。
黑金红配色 + 红涨绿跌（A股习惯）。图表落在近黑印张上，骨白文字、hairline 网格。

图表配色（与站点 tokens 一致）：
  涨/红 = #f06057
  跌/绿 = #46bf88
  强调 = #ddba4e（金）
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from generators.inventory import inventory_axes
from utils.json_io import write_json

# 黑金红（与 assets/css/main.css 的 token 同源）
COLOR_UP = "#f06057"
COLOR_DOWN = "#46bf88"
COLOR_ACCENT = "#ddba4e"
COLOR_TEXT = "#a8a090"
COLOR_AXIS = "#2a3038"
COLOR_SPLIT = "#1c222a"
COLOR_SURFACE = "#141a21"
COLOR_INK = "#f2eee4"
COLOR_INK_2 = "#d8d3c6"

# 金红梯度，按固定顺序取，不循环
PALETTE = [
    "#ddba4e", "#b8912f", "#d33a30", "#93742c",
    "#f0d68e", "#7d5c1c", "#8c939c", "#c2532f",
]


def _base_option(title: str = "") -> Dict[str, Any]:
    """暗底基础 option"""
    return {
        "backgroundColor": "transparent",
        "animation": False,
        "title": {
            "text": title,
            "left": "center",
            "textStyle": {"color": COLOR_INK, "fontSize": 14},
        } if title else {"show": False},
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": COLOR_SURFACE,
            "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": COLOR_INK_2},
        },
        "textStyle": {"color": COLOR_TEXT, "fontFamily": "Consolas, ui-monospace, monospace"},
    }


def _axis_line() -> Dict[str, Any]:
    return {"lineStyle": {"color": COLOR_AXIS}}


def _split_line() -> Dict[str, Any]:
    return {"lineStyle": {"color": COLOR_SPLIT}}


class ChartGenerator:
    """ECharts option JSON 生成器"""

    def __init__(self, output_dir: Path):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def save(self, name: str, option: Dict[str, Any]) -> str:
        """保存为 JSON，返回博客内可引用的相对路径 /charts/xxx.json"""
        filepath = self.output_dir / f"{name}.json"
        # 去掉 numpy 类型，确保可 JSON 序列化
        clean = _jsonable(option)
        write_json(filepath, clean)
        rel = f"/charts/{self.output_dir.name}/{name}.json"
        return rel

    # ------------------------------------------------------------
    # 宏观图表
    # ------------------------------------------------------------

    def line_chart(self, dates: List[str], series: List[Dict[str, List[float]]], name: str) -> Dict[str, Any]:
        """通用折线图（宏观指标）"""
        opt = _base_option(name)
        legend = [s["name"] for s in series]
        opt.update({
            "grid": {"top": 50, "right": 30, "bottom": 40, "left": 60},
            "legend": {"data": legend, "textStyle": {"color": COLOR_TEXT}, "top": 10},
            "xAxis": {
                "type": "category",
                "data": dates,
                "axisLine": _axis_line(),
                "axisLabel": {"color": COLOR_TEXT, "rotate": 0},
            },
            "yAxis": {
                "type": "value",
                "splitLine": _split_line(),
                "axisLine": _axis_line(),
                "axisLabel": {"color": COLOR_TEXT},
            },
            "series": [
                {
                    "name": s["name"],
                    "type": "line",
                    "data": s["data"],
                    "smooth": True,
                    "showSymbol": False,
                    "lineStyle": {"width": 2, "color": s.get("color", PALETTE[i % len(PALETTE)])},
                    "itemStyle": {"color": s.get("color", PALETTE[i % len(PALETTE)])},
                }
                for i, s in enumerate(series)
            ],
            "dataZoom": [
                {"type": "inside", "start": 0, "end": 100},
                {"type": "slider", "start": 0, "end": 100, "bottom": 5,
                 "borderColor": COLOR_AXIS, "backgroundColor": COLOR_SPLIT,
                 "textStyle": {"color": COLOR_TEXT}},
            ],
        })
        return opt

    def cpi_line(self, df: pd.DataFrame) -> Dict[str, Any]:
        """CPI 同比走势"""
        dates = df["日期"].dt.strftime("%Y-%m").tolist()
        # 找到同比列
        yoy_col = None
        for col in df.columns:
            if "同比" in col and "全国" in col:
                yoy_col = col
                break
        if yoy_col is None:
            for col in df.columns:
                if "同比" in col:
                    yoy_col = col
                    break
        if yoy_col is None:
            return _base_option("CPI 暂无数据")
        series = [{"name": yoy_col, "data": [round(float(v), 2) if pd.notna(v) else None for v in df[yoy_col]]}]
        return self.line_chart(dates, series, "中国 CPI 同比 (%)")

    def cpi_mom_food(self, df: pd.DataFrame) -> Dict[str, Any]:
        """CPI 环比：食品 vs 非食品"""
        dates = df["日期"].dt.strftime("%Y-%m").tolist()
        food_col = nonfood_col = None
        for col in df.columns:
            if "环比" in col:
                if "食品" in col and "非食品" not in col:
                    food_col = col
                elif "非食品" in col:
                    nonfood_col = col
        series = []
        if food_col:
            series.append({"name": "食品", "data": [round(float(v), 2) if pd.notna(v) else None for v in df[food_col]]})
        if nonfood_col:
            series.append({"name": "非食品", "data": [round(float(v), 2) if pd.notna(v) else None for v in df[nonfood_col]]})
        if not series:
            return _base_option("CPI 环比暂无数据")
        return self.line_chart(dates, series, "CPI 环比：食品 vs 非食品 (%)")

    def ppi_line(self, df: pd.DataFrame) -> Dict[str, Any]:
        """PPI 同比"""
        if df.empty:
            return _base_option("PPI 暂无数据")
        date_col = "日期" if "日期" in df.columns else df.columns[0]
        dates = pd.to_datetime(df[date_col]).dt.strftime("%Y-%m").tolist()
        yoy_col = None
        for col in df.columns:
            if "同比" in col:
                yoy_col = col
                break
        if yoy_col is None:
            yoy_col = [c for c in df.columns if c not in ("日期", "月份")][0]
        series = [{"name": yoy_col, "data": [round(float(v), 2) if pd.notna(v) else None for v in df[yoy_col]]}]
        return self.line_chart(dates, series, "中国 PPI 同比 (%)")

    def pmi_line(self, df: pd.DataFrame) -> Dict[str, Any]:
        """PMI 走势（荣枯线 50）"""
        if df.empty:
            return _base_option("PMI 暂无数据")
        date_col = "日期" if "日期" in df.columns else df.columns[0]
        dates = pd.to_datetime(df[date_col]).dt.strftime("%Y-%m").tolist()
        # 找指数列
        val_col = None
        for col in df.columns:
            if "指数" in col or "制造业" in col or "pmi" in col.lower():
                val_col = col
                break
        if val_col is None:
            val_col = [c for c in df.columns if c not in ("日期", "月份", "date")][0]
        series = [{"name": "PMI", "data": [round(float(v), 2) if pd.notna(v) else None for v in df[val_col]]}]
        opt = self.line_chart(dates, series, "制造业 PMI")
        # 加荣枯线
        opt["series"][0]["markLine"] = {
            "data": [{"yAxis": 50, "name": "荣枯线"}],
            "lineStyle": {"color": COLOR_DOWN, "type": "dashed"},
            "label": {"color": COLOR_TEXT},
        }
        return opt

    def leverage_line(self, df: pd.DataFrame) -> Dict[str, Any]:
        """宏观杠杆率（各部门）"""
        if df.empty:
            return _base_option("杠杆率暂无数据")
        dates = df["日期"].dt.strftime("%Y-%m").tolist()
        cols = ["居民部门", "非金融企业部门", "政府部门", "实体经济部门"]
        series = []
        for col in cols:
            if col in df.columns:
                series.append({
                    "name": col,
                    "data": [round(float(v), 2) if pd.notna(v) else None for v in df[col]],
                })
        if not series:
            return _base_option("杠杆率暂无数据")
        return self.line_chart(dates, series, "中国宏观杠杆率 (%)")

    def cgpi_line(self, df: pd.DataFrame) -> Dict[str, Any]:
        """企业商品价格指数（总指数同比/环比）"""
        if df.empty:
            return _base_option("CGPI 暂无数据")
        dates = df["日期"].dt.strftime("%Y-%m").tolist()
        series = []
        for col, name in [("总指数-同比增长", "同比增长"), ("总指数-环比增长", "环比增长")]:
            if col in df.columns:
                series.append({"name": name, "data": [round(float(v), 2) if pd.notna(v) else None for v in df[col]]})
        if not series:
            return _base_option("CGPI 暂无数据")
        return self.line_chart(dates, series, "企业商品价格指数 CGPI (%)")

    # ============ 利率走廊系列图表 ============

    def lpr_step(self, df: pd.DataFrame) -> Dict[str, Any]:
        """中国 LPR 阶梯线（1Y/5Y），政策利率用阶梯线"""
        if df.empty or "日期" not in df.columns:
            return _base_option("LPR 暂无数据")
        lpr1 = df.dropna(subset=["1年期LPR"]) if "1年期LPR" in df.columns else df
        lpr5 = df.dropna(subset=["5年期以上LPR"]) if "5年期以上LPR" in df.columns else df
        dates = lpr1["日期"].dt.strftime("%Y-%m-%d").tolist()
        series = [
            {"name": "1年期LPR", "type": "step",
             "data": [round(float(v), 2) for v in lpr1["1年期LPR"]]},
        ]
        if len(lpr5):
            series.append({"name": "5年期以上LPR", "type": "step",
                           "data": [round(float(v), 2) for v in lpr5["5年期以上LPR"]]})
        opt = _base_option("中国 LPR 报价利率")
        opt.update({
            "grid": {"top": 50, "right": 30, "bottom": 60, "left": 60},
            "legend": {"data": [s["name"] for s in series], "textStyle": {"color": COLOR_TEXT}, "top": 10},
            "xAxis": {"type": "category", "data": dates,
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT, "rotate": 30}},
            "yAxis": {"type": "value", "name": "%", "splitLine": _split_line(),
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "series": [
                {"name": s["name"], "type": "line", "step": "end", "data": s["data"],
                 "showSymbol": False, "lineStyle": {"width": 2, "color": PALETTE[i]},
                 "itemStyle": {"color": PALETTE[i]}}
                for i, s in enumerate(series)
            ],
            "dataZoom": [{"type": "inside"}, {"type": "slider", "bottom": 5,
                         "borderColor": COLOR_AXIS, "textStyle": {"color": COLOR_TEXT}}],
        })
        return opt

    def shibor_term_structure(self, df: pd.DataFrame) -> Dict[str, Any]:
        """SHIBOR 多期限折线（O/N、1W、1M、3M、1Y）"""
        if df.empty:
            return _base_option("SHIBOR 暂无数据")
        terms = [("O/N-定价", "O/N"), ("1W-定价", "1W"), ("1M-定价", "1M"),
                 ("3M-定价", "3M"), ("1Y-定价", "1Y")]
        dates = df["日期"].dt.strftime("%Y-%m-%d").tolist()
        series = []
        for i, (col, name) in enumerate(terms):
            if col in df.columns:
                series.append({"name": name,
                               "data": [round(float(v), 4) if pd.notna(v) else None for v in df[col]],
                               "color": PALETTE[i]})
        opt = _base_option("SHIBOR 期限结构")
        opt.update({
            "grid": {"top": 50, "right": 30, "bottom": 60, "left": 60},
            "legend": {"data": [s["name"] for s in series], "textStyle": {"color": COLOR_TEXT}, "top": 10},
            "xAxis": {"type": "category", "data": dates,
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "yAxis": {"type": "value", "name": "%", "splitLine": _split_line(),
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "series": [
                {"name": s["name"], "type": "line", "data": s["data"], "smooth": True,
                 "showSymbol": False, "lineStyle": {"width": 1.5, "color": s["color"]},
                 "itemStyle": {"color": s["color"]}}
                for s in series
            ],
            "dataZoom": [{"type": "inside"}, {"type": "slider", "bottom": 5,
                         "borderColor": COLOR_AXIS, "textStyle": {"color": COLOR_TEXT}}],
        })
        return opt

    def cn_us_yield(self, df: pd.DataFrame) -> Dict[str, Any]:
        """中美国债 10Y 收益率 + 中美利差"""
        if df.empty:
            return _base_option("中美利差 暂无数据")
        dates = df["日期"].dt.strftime("%Y-%m").tolist()
        series = []
        col_map = [("中国国债收益率10年", "中国10Y"), ("美国国债收益率10年", "美国10Y")]
        for i, (col, name) in enumerate(col_map):
            if col in df.columns:
                series.append({"name": name,
                               "data": [round(float(v), 3) if pd.notna(v) else None for v in df[col]],
                               "color": PALETTE[i]})
        # 中美利差
        if "中国国债收益率10年" in df.columns and "美国国债收益率10年" in df.columns:
            spread = (df["中国国债收益率10年"] - df["美国国债收益率10年"]).round(3).tolist()
            spread = [v if pd.notna(v) else None for v in spread]
            series.append({"name": "中美利差(右轴)", "data": spread, "color": PALETTE[4], "yAxisIndex": 1})
        opt = _base_option("中美 10Y 国债收益率与利差")
        opt.update({
            "grid": {"top": 50, "right": 60, "bottom": 60, "left": 60},
            "legend": {"data": [s["name"] for s in series], "textStyle": {"color": COLOR_TEXT}, "top": 10},
            "xAxis": {"type": "category", "data": dates,
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "yAxis": [
                {"type": "value", "name": "%", "splitLine": _split_line(),
                 "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
                {"type": "value", "name": "利差%", "splitLine": {"show": False},
                 "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            ],
            "series": [
                {"name": s["name"], "type": "line", "data": s["data"], "smooth": True,
                 "showSymbol": False, "lineStyle": {"width": 2, "color": s["color"]},
                 "itemStyle": {"color": s["color"]},
                 "yAxisIndex": s.get("yAxisIndex", 0)}
                for s in series
            ],
            "dataZoom": [{"type": "inside"}, {"type": "slider", "bottom": 5,
                         "borderColor": COLOR_AXIS, "textStyle": {"color": COLOR_TEXT}}],
        })
        return opt

    def yield_curve(self, df: pd.DataFrame) -> Dict[str, Any]:
        """中国国债收益率曲线（当前 vs 上月，期限 2/5/10/30）"""
        if df.empty:
            return _base_option("收益率曲线 暂无数据")
        terms = ["中国国债收益率2年", "中国国债收益率5年",
                 "中国国债收益率10年", "中国国债收益率30年"]
        term_labels = ["2Y", "5Y", "10Y", "30Y"]
        latest = df.iloc[-1]
        prev = df.iloc[-21] if len(df) > 21 else df.iloc[0]
        cur = [round(float(latest[c]), 3) if pd.notna(latest[c]) else None for c in terms]
        pre = [round(float(prev[c]), 3) if pd.notna(prev[c]) else None for c in terms]
        opt = _base_option("中国国债收益率曲线")
        opt.update({
            "grid": {"top": 50, "right": 30, "bottom": 40, "left": 60},
            "legend": {"data": ["当前", "约1月前"], "textStyle": {"color": COLOR_TEXT}, "top": 10},
            "xAxis": {"type": "category", "data": term_labels,
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "yAxis": {"type": "value", "name": "%", "splitLine": _split_line(),
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "series": [
                {"name": "当前", "type": "line", "data": cur, "smooth": True,
                 "lineStyle": {"width": 2, "color": COLOR_ACCENT}, "itemStyle": {"color": COLOR_ACCENT}},
                {"name": "约1月前", "type": "line", "data": pre, "smooth": True,
                 "lineStyle": {"width": 1.5, "color": "#58a6ff", "type": "dashed"},
                 "itemStyle": {"color": "#58a6ff"}},
            ],
        })
        return opt

    def commodity_price(self, df: pd.DataFrame, name: str, unit: str,
                        color: str = None, tail_days: int = 250) -> Dict[str, Any]:
        """商品价格走势（近 tail_days 交易日，默认约1年）"""
        if df.empty or "收盘" not in df.columns:
            return _base_option(f"{name} 暂无数据")
        d = df.dropna(subset=["收盘"]).tail(tail_days)
        dates = d["日期"].dt.strftime("%Y-%m-%d").tolist()
        data = [round(float(v), 2) for v in d["收盘"]]
        c = color or PALETTE[0]
        opt = _base_option(name)
        opt.update({
            "grid": {"top": 40, "right": 30, "bottom": 40, "left": 70},
            "xAxis": {"type": "category", "data": dates,
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "yAxis": {"type": "value", "name": unit, "scale": True, "splitLine": _split_line(),
                      "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT}},
            "series": [{
                "name": name, "type": "line", "data": data, "smooth": True,
                "showSymbol": False, "lineStyle": {"width": 2, "color": c},
                "itemStyle": {"color": c},
                "areaStyle": {"opacity": 0.12, "color": c},
            }],
            "dataZoom": [{"type": "inside"}, {"type": "slider", "bottom": 5,
                         "borderColor": COLOR_AXIS, "textStyle": {"color": COLOR_TEXT}}],
        })
        return opt


    # ------------------------------------------------------------
    # 工业与库存周期
    # ------------------------------------------------------------

    def industrial_value_added(self, df: pd.DataFrame, months: int = 120) -> Dict[str, Any]:
        """工业增加值同比：当月 + 累计（近 months 个月）"""
        if df.empty or "当月同比" not in df.columns:
            return _base_option("工业增加值暂无数据")
        d = df.dropna(subset=["当月同比"]).tail(months)
        dates = d["日期"].dt.strftime("%Y-%m").tolist()

        def _col(name):
            return [round(float(v), 2) if pd.notna(v) else None for v in d[name]] if name in d.columns else []

        series = [{"name": "当月同比", "data": _col("当月同比"), "color": COLOR_ACCENT}]
        if "累计同比" in d.columns:
            series.append({"name": "累计同比", "data": _col("累计同比"), "color": "#58a6ff"})

        opt = self.line_chart(dates, series, "")
        opt["grid"]["bottom"] = 58
        opt["legend"]["top"] = 4
        opt["yAxis"]["name"] = "%"
        opt["xAxis"]["axisLabel"] = {"color": COLOR_TEXT, "hideOverlap": True, "fontSize": 10}
        opt["dataZoom"][1]["bottom"] = 8
        opt["dataZoom"][1]["height"] = 14
        opt["series"][0]["markLine"] = {
            "silent": True,
            "symbol": "none",
            "data": [{"yAxis": 0}],
            "lineStyle": {"color": COLOR_AXIS, "type": "dashed"},
            "label": {"show": False},
        }
        return opt

    def inventory_cycle(self, df: pd.DataFrame, months: int = 84) -> Dict[str, Any]:
        """库存周期双轴：营业收入单月同比（3 月均，柱）vs 产成品存货同比（线）

        两轴与四象限同源，都用 inventory_axes 的定义，避免图与图之间口径打架。
        """
        ax = inventory_axes(df)
        if ax.empty:
            return _base_option("库存数据暂无")
        d = ax.dropna(subset=["库存"]).tail(months)
        dates = d["日期"].dt.strftime("%Y-%m").tolist()

        def _col(name):
            return [round(float(v), 2) if pd.notna(v) else None for v in d[name]]

        opt = _base_option()
        opt.update({
            "grid": {"top": 44, "right": 62, "bottom": 55, "left": 62},
            "legend": {"data": ["营业收入单月同比（3 月均）", "产成品存货同比"], "top": 4,
                       "left": "center", "textStyle": {"color": COLOR_TEXT},
                       "icon": "roundRect"},
            "tooltip": {"trigger": "axis", "backgroundColor": COLOR_SURFACE,
                        "borderColor": "#414a55", "textStyle": {"color": COLOR_INK_2}},
            "xAxis": {"type": "category", "data": dates, "axisLine": _axis_line(),
                      "axisLabel": {"color": COLOR_TEXT, "hideOverlap": True, "fontSize": 10}},
            "yAxis": [
                {"type": "value", "name": "营收同比 %", "splitLine": _split_line(),
                 "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT},
                 "nameTextStyle": {"color": COLOR_TEXT}},
                {"type": "value", "name": "存货同比 %", "position": "right",
                 "nameLocation": "middle", "nameGap": 40,
                 "splitLine": {"show": False}, "axisLine": _axis_line(),
                 "axisLabel": {"color": COLOR_TEXT}, "nameTextStyle": {"color": COLOR_TEXT}},
            ],
            "series": [
                {"name": "营业收入单月同比（3 月均）", "type": "bar", "yAxisIndex": 0,
                 "data": _col("需求"),
                 "itemStyle": {"color": "#58a6ff", "opacity": 0.55},
                 "barMaxWidth": 14},
                {"name": "产成品存货同比", "type": "line", "yAxisIndex": 1,
                 "data": _col("库存"), "smooth": True, "symbol": "circle",
                 "symbolSize": 5, "lineStyle": {"width": 2, "color": "#f5a623"},
                 "itemStyle": {"color": "#f5a623"}},
            ],
            "dataZoom": [
                {"type": "inside", "start": 0, "end": 100},
                {"type": "slider", "start": 0, "end": 100, "bottom": 8, "height": 16,
                 "borderColor": COLOR_AXIS, "textStyle": {"color": COLOR_TEXT}},
            ],
        })
        return opt

    def inventory_quadrant(self, df: pd.DataFrame, months: int = 96,
                           compact: bool = False) -> Dict[str, Any]:
        """库存周期四象限：营业收入同比 × 产成品存货同比（都是水平值）

        分割线用两轴各自的历史中位数，不用 0：存货同比长期为正，以 0 分割等于没有分割。
        轨迹只连最近 36 个月、全历史压成淡点——十年轨迹连起来会糊成一团，读不出方向。

        compact：给首页首屏那个 632×292 的窗口用。同一张图矮下来之后，纵轴标题会和
        刻度数字挤在一起、中位线文字标签会压住象限标签，所以这版去掉纵轴标题、
        缩小标签与内边距、藏掉中位线文字（两个中位数改由图下 caption 交代，数字仍从
        data/industrial.json 取，不写死）。
        """
        ax = inventory_axes(df).dropna(subset=["需求", "库存"]).reset_index(drop=True)
        if len(ax) < 24:
            return _base_option("库存周期历史长度不足")

        hist = ax.tail(months)
        # 中位线取全样本，与页面上文字读数的 position 同源；只让轴范围随窗口变
        mx = round(float(ax["需求"].median()), 1)
        my = round(float(ax["库存"].median()), 1)

        points = [
            {"name": r["日期"].strftime("%Y-%m"),
             "value": [round(float(r["需求"]), 2), round(float(r["库存"]), 2)]}
            for _, r in hist.iterrows()
        ]
        xs = [p["value"][0] for p in points]
        ys = [p["value"][1] for p in points]
        # 5%–95% 分位定轴，避开 2020–2021 年基数效应造出的离群点；中位线必须落在框内
        xq = pd.Series(xs).quantile([0.05, 0.95])
        yq = pd.Series(ys).quantile([0.05, 0.95])
        pad_x = max(1.0, float(xq.iloc[1] - xq.iloc[0]) * 0.12)
        pad_y = max(1.0, float(yq.iloc[1] - yq.iloc[0]) * 0.12)
        # 取整到刻度，避免出现 18.3 / -6.4 这种边界数字
        x_min = float(int(min(float(xq.iloc[0]) - pad_x, mx - 1.0) // 1))
        x_max = float(-int(-max(float(xq.iloc[1]) + pad_x, mx + 1.0) // 1))
        y_min = float(int(min(float(yq.iloc[0]) - pad_y, my - 1.0) // 1))
        y_max = float(-int(-max(float(yq.iloc[1]) + pad_y, my + 1.0) // 1))

        last = points[-1]
        # 轨迹点带月份名：金线只给方向，悬停才看得出哪个月走到哪
        trail = [{"name": p["name"], "value": [p["value"][0], p["value"][1]]} for p in points[-36:]]
        def zone(name, x0, y0, x1, y1, color, pos):
            return [
                {"name": name, "xAxis": x0, "yAxis": y0,
                 "itemStyle": {"color": color},
                 "label": {"position": pos}},
                {"xAxis": x1, "yAxis": y1},
            ]

        opt = _base_option()
        opt.update({
            "grid": ({"top": 18, "right": 14, "bottom": 30, "left": 44} if compact
                     else {"top": 26, "right": 34, "bottom": 52, "left": 58}),
            "tooltip": {
                "trigger": "item", "backgroundColor": COLOR_SURFACE,
                "borderColor": "#414a55", "borderWidth": 1,
                "textStyle": {"color": COLOR_INK_2},
            },
            "xAxis": {
                "type": "value",
                "name": "营收 3 月均 %" if compact else "营业收入单月同比 3 月均 %",
                "nameLocation": "middle",
                "nameGap": 17 if compact else 28, "min": x_min, "max": x_max,
                "splitLine": _split_line(), "axisLine": _axis_line(), "axisTick": {"show": False},
                "axisLabel": {"color": COLOR_TEXT, "fontSize": 9 if compact else 10},
                "nameTextStyle": {"color": COLOR_TEXT, "fontSize": 10 if compact else 11},
            },
            "yAxis": {
                "type": "value",
                "name": "" if compact else "产成品存货同比 %", "nameLocation": "middle",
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
                                  "padding": [4, 6] if compact else [8, 8]},
                        "data": [
                            zone("主动补库", mx, my, x_max, y_max,
                                 "rgba(240,96,87,0.09)", "insideTopLeft"),
                            zone("被动补库", x_min, my, mx, y_max,
                                 "rgba(221,186,78,0.08)", "insideTopLeft"),
                            zone("被动去库", mx, y_min, x_max, my,
                                 "rgba(70,191,136,0.07)", "insideBottomLeft"),
                            zone("主动去库", x_min, y_min, mx, my,
                                 "rgba(140,147,156,0.05)", "insideBottomLeft"),
                        ],
                    },
                    "markLine": {
                        "silent": True, "symbol": "none",
                        "lineStyle": {"color": "#414a55", "type": "dashed", "width": 1},
                        "label": {"show": not compact, "color": "#8f887a", "fontSize": 10,
                                  "position": "insideEndTop"},
                        "data": [
                            {"xAxis": mx, "label": {"formatter": f"营收中位 {mx}%",
                                                    "rotate": 0, "position": "insideEndTop",
                                                    "align": "left", "verticalAlign": "top"}},
                            {"yAxis": my, "label": {"formatter": f"存货中位 {my}%",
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
                    # 标签给个底：轨迹最后一段几乎水平地穿过标签位置，不加底会被读成删除线
                    "label": {"show": True, "position": "right",
                              "distance": 6 if compact else 8,
                              "formatter": last["name"], "color": COLOR_INK,
                              "fontSize": 10 if compact else 11,
                              "backgroundColor": COLOR_SURFACE, "padding": [2, 3],
                              "borderRadius": 2},
                },
            ],
        })
        return opt


def _jsonable(obj):
    """递归把 numpy 类型转成原生 Python 类型"""
    import numpy as np

    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, float) and (np.isnan(obj) or np.isinf(obj)):
        return None
    return obj
