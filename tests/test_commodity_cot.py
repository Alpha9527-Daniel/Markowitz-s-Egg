"""商品 CFTC COT：压缩包解析、五品种构建、RSI 加速度与图表 option。"""
import csv
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fetchers.commodity_cot import _parse_zip, fetch
from generators.commodity_cot import (
    build, chart_options, osc_chart, position_chart,
)

HEADER = [
    "Market and Exchange Names", "As of Date in Form YYYY-MM-DD",
    "Open Interest (All)",
    "Noncommercial Positions-Long (All)", "Noncommercial Positions-Short (All)",
    "Noncommercial Positions-Spreading (All)",
    "Commercial Positions-Long (All)", "Commercial Positions-Short (All)",
    "Nonreportable Positions-Long (All)", "Nonreportable Positions-Short (All)",
]

CONTRACTS = {
    "gold": "GOLD - COMMODITY EXCHANGE INC.",
    "silver": "SILVER - COMMODITY EXCHANGE INC.",
    "copper": "COPPER- #1 - COMMODITY EXCHANGE INC.",
    "oil": "WTI FINANCIAL CRUDE OIL - NEW YORK MERCANTILE EXCHANGE",
    "ng": "NAT GAS NYME - NEW YORK MERCANTILE EXCHANGE",
}


def _zip_from_rows(rows):
    text = io.StringIO()
    w = csv.writer(text)
    w.writerow(HEADER)
    w.writerows(rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("annual.txt", text.getvalue())
    return buf.getvalue()


def _frame(key="gold", n=20):
    dates = pd.date_range("2026-08-05", periods=n, freq="7D").strftime("%Y-%m-%d")
    rows = []
    for i, d in enumerate(dates):
        noncomm = 150000 + i * 1000
        comm = -180000 + (i % 3) * 500 - i * 400
        rows.append({
            "key": key, "date": d,
            "open_interest": 350000 + i * 500,
            "noncomm_long": 200000 + i * 1000, "noncomm_short": 50000,
            "noncomm_spread": 50000,
            "comm_long": 50000, "comm_short": 230000 + i * 400,
            "nonrep_long": 40000, "nonrep_short": 10000,
            "noncomm_net": noncomm,
            "comm_net": comm,
            "nonrep_net": -(noncomm + comm),
        })
    return pd.DataFrame(rows)


def _prices(n=200):
    d = pd.date_range("2026-07-01", periods=n, freq="D")
    return pd.DataFrame({
        "日期": d,
        "收盘": [3600 + i * 1.5 for i in range(n)],
    })


def _price_on(day: str) -> float:
    idx = (pd.Timestamp(day) - pd.Timestamp("2026-07-01")).days
    return 3600 + idx * 1.5


class ParseTest(unittest.TestCase):
    def test_parse_keeps_five_markets_and_computes_nets(self):
        rows = []
        for name in CONTRACTS.values():
            rows.append([name, "2026-12-08", 360000,
                         210000, 48000, 50000, 52000, 241000, 40000, 13000])
        # 微型合约与其他交易所合约必须被排除
        rows.append(["MICRO GOLD - COMMODITY EXCHANGE INC.", "2026-12-08", 90000,
                     20000, 10000, 0, 30000, 40000, 30000, 10000])
        rows.append(["GOLD -1 TROY OUNCE - COINBASE DERIVATIVES, LLC", "2026-12-08", 9000,
                     2000, 1000, 0, 3000, 4000, 3000, 1000])
        df = _parse_zip(_zip_from_rows(rows))
        self.assertEqual(len(df), 5)
        self.assertEqual(set(df["key"]), set(CONTRACTS))
        gold = df[df["key"] == "gold"].iloc[0]
        self.assertEqual(gold["date"], "2026-12-08")
        self.assertEqual(gold["noncomm_net"], 162000)
        self.assertEqual(gold["comm_net"], -189000)
        self.assertEqual(gold["nonrep_net"], 27000)

    def test_offline_empty_dir_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            df, meta = fetch(Path(td), offline=True)
        self.assertTrue(df.empty)
        self.assertEqual(meta["source"], "none")


class BuildTest(unittest.TestCase):
    def test_latest_changes_percentile_and_price(self):
        p = build(_frame(), prices={"gold": _prices()}, updated="2026-12-09")
        self.assertEqual(p["as_of"], "2026-12-16")
        m = p["markets"]["gold"]
        last = m["latest"]
        self.assertEqual(last["noncomm_net"], 169000)
        self.assertEqual(last["weeks"], 20)
        self.assertEqual(last["chg"]["noncomm"], 1000)
        self.assertAlmostEqual(last["noncomm_wan"], 16.9)
        self.assertEqual(last["percentile"]["noncomm"], 100)
        self.assertEqual(m["series"]["price"][-1], _price_on("2026-12-16"))
        self.assertEqual(len(m["series"]["dates"]), 20)

    def test_osc_is_rsi_0_100_with_warmup_none(self):
        p = build(_frame())
        osc = p["markets"]["gold"]["osc"]
        self.assertEqual(osc["period"], 14)
        week = osc["week"]
        self.assertEqual(week["change"], 1)
        self.assertIsNone(week["noncomm"][0])
        self.assertIsNone(week["noncomm"][13])
        vals = [v for v in week["noncomm"] if v is not None]
        self.assertTrue(vals)
        for v in vals:
            self.assertTrue(0 <= v <= 100)
        # 大机构净头寸单调上行 → RSI 应接近满格
        self.assertGreater(week["latest"]["noncomm"], 95)

    def test_osc_month_uses_four_week_change(self):
        p = build(_frame())
        osc = p["markets"]["gold"]["osc"]
        month = osc["month"]
        self.assertEqual(month["change"], 4)
        # 4 周差分再经 14 期平滑：预热比周度口径长 4 周
        self.assertIsNone(month["noncomm"][16])
        self.assertIsNotNone(month["noncomm"][17])
        self.assertEqual(len(month["noncomm"]), 20)
        self.assertEqual(len(month["dates"]), 20)
        for v in [v for v in month["noncomm"] if v is not None]:
            self.assertTrue(0 <= v <= 100)
        self.assertGreater(month["latest"]["noncomm"], 95)

    def test_position_chart_dual_axis_with_candles(self):
        market = build(_frame(), prices={"gold": _prices()})["markets"]["gold"]
        pos = chart_options(market)["position"]
        self.assertEqual(len(pos["series"]), 4)
        self.assertEqual(pos["series"][3]["yAxisIndex"], 1)
        self.assertEqual(pos["series"][3]["type"], "candlestick")
        # 蜡烛数据顺序 [open, close, low, high]，收盘价与最新价一致
        candle = pos["series"][3]["data"][-1]
        self.assertEqual(len(candle), 4)
        self.assertEqual(candle[1], _price_on("2026-12-16"))
        self.assertLessEqual(candle[2], min(candle[0], candle[1]))
        self.assertGreaterEqual(candle[3], max(candle[0], candle[1]))
        self.assertEqual(market["series"]["price"][-1], candle[1])
        self.assertEqual(len(pos["yAxis"]), 2)
        self.assertEqual(pos["yAxis"][1]["position"], "right")
        self.assertIn("markLine", pos["series"][0])
        # 三条净头寸全部实线，只靠颜色/线宽区分
        types = [s_["lineStyle"]["type"] for s_ in pos["series"][:3]]
        self.assertEqual(types, ["solid", "solid", "solid"])
        self.assertNotIn("areaStyle", pos["series"][3])
        self.assertLess(pos["series"][3]["z"], pos["series"][0]["z"])
        self.assertEqual(market["latest"]["price"], _price_on("2026-12-16"))

    def test_weekly_candle_aggregates_daily_ohlc(self):
        days = pd.date_range("2026-08-05", periods=10, freq="D")
        opens = [100 + i for i in range(10)]
        highs = [o + 2 for o in opens]
        lows = [o - 1 for o in opens]
        closes = [o + 0.5 for o in opens]
        px = pd.DataFrame({"日期": days, "open": opens, "high": highs,
                           "low": lows, "收盘": closes})
        m = build(_frame(n=3), prices={"gold": px})["markets"]["gold"]
        candles = m["series"]["candles"]
        # 第 1 周（8/5 周二）：窗口 7/30–8/5 只有当天
        self.assertEqual(candles[0], [100.0, 100.5, 99.0, 102.0])
        # 第 2 周（8/12 周二）：窗口 8/6–8/12 共 7 天 → 开=101, 收=107.5, 低=100, 高=109
        self.assertEqual(candles[1], [101.0, 107.5, 100.0, 109.0])

    def test_tooltip_has_no_popup_box(self):
        opts = chart_options(build(_frame(), prices={"gold": _prices()})["markets"]["gold"])
        for chart in (opts["position"], opts["osc"], opts["osc_month"]):
            self.assertFalse(chart["tooltip"].get("showContent", True))
            self.assertFalse(chart["tooltip"]["axisPointer"]["label"]["show"])
            self.assertFalse(chart["xAxis"]["axisPointer"]["label"]["show"])
            self.assertNotIn("formatter", chart["tooltip"])

    def test_position_chart_without_price_has_three_series(self):
        pos = position_chart(build(_frame())["markets"]["gold"])
        self.assertEqual(len(pos["series"]), 3)
        self.assertEqual(len(pos["yAxis"]), 1)

    def test_osc_chart_three_series_and_range(self):
        osc = osc_chart(build(_frame())["markets"]["gold"])
        self.assertEqual(len(osc["series"]), 3)
        self.assertEqual(osc["yAxis"]["min"], 0)
        self.assertEqual(osc["yAxis"]["max"], 100)
        self.assertTrue(any("加速度" in s["name"] or "净头寸" in s["name"] for s in osc["series"]))

    def test_both_charts_share_grid_and_axis_and_month_variant(self):
        market = build(_frame(), prices={"gold": _prices()})["markets"]["gold"]
        opts = chart_options(market)
        pos, week, month = opts["position"], opts["osc"], opts["osc_month"]
        # 上下两图 grid 完全一致 → 日期竖向对齐；时间轴与 dataZoom 一致
        self.assertEqual(pos["grid"], week["grid"])
        self.assertEqual(week["grid"], month["grid"])
        self.assertEqual(pos["xAxis"]["data"], week["xAxis"]["data"])
        self.assertEqual(pos["dataZoom"][0]["start"], week["dataZoom"][0]["start"])
        # 上下图均为实线，颜色一致，方便对照
        self.assertEqual([x["lineStyle"]["type"] for x in week["series"]],
                         [x["lineStyle"]["type"] for x in pos["series"][:3]])
        self.assertEqual([x["lineStyle"]["color"] for x in week["series"]],
                         [x["lineStyle"]["color"] for x in pos["series"][:3]])
        # 1 月口径与 1 周口径确实不同（预热更长）
        self.assertEqual(week["series"][0]["data"][:14], [None] * 14)
        self.assertEqual(month["series"][0]["data"][:17], [None] * 17)
        self.assertNotEqual(week["series"][0]["data"], month["series"][0]["data"])

    def test_ratios_computed_from_prices(self):
        prices = {
            "gold": _prices(),
            "silver": _prices().assign(收盘=lambda d: d["收盘"] / 40),
            "copper": _prices().assign(收盘=lambda d: d["收盘"] / 6),
            "oil": _prices().assign(收盘=lambda d: d["收盘"] / 50),
            "ng": _prices().assign(收盘=lambda d: d["收盘"] / 900),
        }
        p = build(_frame(), prices=prices)
        r = p["ratios"]
        for key in ("gold_silver", "gold_copper", "gold_oil", "oil_gas"):
            self.assertIn(key, r)
            self.assertTrue(0 <= r[key]["percentile"] <= 100)
            self.assertTrue(r[key]["display"])
        self.assertAlmostEqual(r["gold_silver"]["value"], 40.0, places=1)
        self.assertAlmostEqual(r["gold_copper"]["value"], 600.0, places=0)


if __name__ == "__main__":
    unittest.main()
