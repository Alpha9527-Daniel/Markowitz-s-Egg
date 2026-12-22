"""天然气基本面：NOAA 解析、EIA 库存构建、度日周度聚合与图表 option。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fetchers.ng_fundamentals import (
    SERIES, STORAGE_COLS, _parse_noaa, fetch_storage, fetch_weather,
)
from generators.ng_fundamentals import (
    build, build_storage, build_weather, storage_chart, weather_chart,
)


def _storage_frame():
    dates = pd.date_range("2021-01-01", "2026-12-11", freq="7D")
    n = len(dates)
    total = [3000 + i for i in range(n)]
    data = {"date": dates.strftime("%Y-%m-%d"), "total": total}
    for k, key in enumerate([c for c in SERIES if c != "total"]):
        data[key] = [v / 5 + k for v in total]
    return pd.DataFrame(data)


def _weather_frames():
    dates = pd.date_range("2021-01-01", "2026-12-20", freq="D")
    doy = dates.day_of_year
    hdd = np.where((doy < 90) | (doy > 300), 10.0, 0.0)
    cdd = np.where((doy >= 150) & (doy <= 240), 4.0, 0.0)
    daily = pd.DataFrame({"date": dates.strftime("%Y-%m-%d"),
                          "hdd": hdd, "cdd": cdd})
    fdates = pd.date_range("2026-12-22", periods=7, freq="D")
    forecast = pd.DataFrame({
        "date": fdates.strftime("%Y-%m-%d"),
        "hdd": [10.0] * 7, "cdd": [0.0] * 7, "issue": "2026-12-22",
    })
    return daily, forecast


class NoaaParseTest(unittest.TestCase):
    def test_parse_daily_takes_conus_row(self):
        text = "\n".join([
            "Product: Daily Heating Degree Days",
            "Regions: CPC::Regions::CensusDivisions",
            "Weights: Utility Gas",
            "Region|20261219|20261220",
            "1|40|42",
            "CONUS|31|35",
        ])
        df = _parse_noaa(text)
        self.assertEqual(len(df), 2)
        self.assertEqual(df["value"].tolist(), [31.0, 35.0])
        self.assertEqual(df["date"].iloc[0], pd.Timestamp("2026-12-19"))

    def test_parse_forecast_ignores_total_column(self):
        text = "\n".join([
            "Product: Daily Heating Degree Days Forecast Based on NDFD Data",
            "Region|20261222|20261223|Total",
            "1|30|25|55",
            "CONUS|28|24|52",
        ])
        df = _parse_noaa(text)
        self.assertEqual(df["value"].tolist(), [28.0, 24.0])
        self.assertEqual(len(df), 2)

    def test_parse_missing_conus_raises(self):
        with self.assertRaises(ValueError):
            _parse_noaa("Region|20261222\n1|10\n")


class StorageBuildTest(unittest.TestCase):
    def test_latest_stats_alignment(self):
        df = _storage_frame()
        s = build_storage(df)
        self.assertEqual(s["as_of"], "2026-12-11")
        self.assertEqual(s["latest"], 3310.0)
        self.assertEqual(s["week_chg"], 1.0)
        # 去年同周（约 52 周前）少 52；近 5 年同周均值少 156
        self.assertEqual(s["yoy"], 52.0)
        self.assertAlmostEqual(s["vs_5y_avg"], 156.0, delta=5)
        self.assertEqual(s["percentile"], 100)
        self.assertEqual(s["week_chg_5y"], 1.0)
        self.assertEqual(len(s["regions"]), 5)
        self.assertEqual(s["regions"][0]["name"], "东部")
        self.assertAlmostEqual(s["regions"][0]["chg"], 0.2, places=1)

    def test_seasonal_series_aligned_and_not_extrapolated(self):
        df = _storage_frame()
        s = build_storage(df)
        sea = s["seasonal"]
        self.assertEqual(len(sea["labels"]), 365)
        self.assertEqual(len(sea["current"]), 365)
        self.assertEqual(sea["labels"][0], "01-01")
        self.assertNotIn("02-29", sea["labels"])
        # 当前年最后一个观测 12-11 之后不再外推
        idx = sea["labels"].index("12-11")
        self.assertEqual(sea["current"][idx], 3310.0)
        self.assertIsNone(sea["current"][idx + 10])
        self.assertIsNotNone(sea["avg"][idx])
        self.assertGreaterEqual(sea["max"][idx], sea["avg"][idx])


class WeatherBuildTest(unittest.TestCase):
    def test_latest_and_forecast_anomaly(self):
        daily, fc = _weather_frames()
        w = build_weather(daily, fc)
        self.assertEqual(w["as_of"], "2026-12-20")
        self.assertEqual(w["forecast_issue"], "2026-12-22")
        l7 = w["latest_7d"]
        self.assertEqual(l7["hdd"], 70.0)
        self.assertEqual(l7["total"], 70.0)
        self.assertEqual(l7["normal"], 70.0)
        self.assertEqual(l7["anom_pct"], 0.0)
        f7 = w["forecast_7d"]
        self.assertEqual(f7["total"], 70.0)
        self.assertEqual(f7["normal"], 70.0)

    def test_chart_arrays_share_length_and_forecast_tail(self):
        daily, fc = _weather_frames()
        w = build_weather(daily, fc)
        c = w["chart"]
        lens = {k: len(v) for k, v in c.items()}
        self.assertEqual(len(set(lens.values())), 1)
        self.assertEqual(len(c["labels"]), 105)
        self.assertIsNone(c["actual"][-1])
        # 预测线从最后一个实际点接出（虚线段），末端再落到未来 7 天合计
        self.assertEqual(c["forecast"][-2], c["actual"][-2])
        self.assertEqual(c["forecast"][-1], 70.0)
        self.assertTrue(all(v is None for v in c["forecast"][:-2]))
        self.assertIsNotNone(c["normal_avg"][-1])

    def test_no_forecast_leaves_none_tail(self):
        daily, _ = _weather_frames()
        w = build_weather(daily, None)
        self.assertIsNone(w["forecast_7d"])
        c = w["chart"]
        self.assertEqual(len(c["labels"]), 104)
        self.assertEqual(c["forecast"], [None] * 104)


class ChartOptionTest(unittest.TestCase):
    def _payload(self):
        daily, fc = _weather_frames()
        return build(_storage_frame(), daily, fc, updated="2026-12-22")

    def test_storage_chart_band_stack(self):
        p = self._payload()
        opt = storage_chart(p["storage"])
        self.assertEqual(opt["yAxis"]["name"], "BCF")
        self.assertEqual(len(opt["series"]), 5)
        self.assertEqual(opt["series"][0]["stack"], "band")
        self.assertEqual(opt["series"][1]["stack"], "band")
        self.assertEqual(opt["legend"]["data"], ["5年均值", "去年", "今年"])
        self.assertEqual(len(opt["series"][4]["data"]), 365)

    def test_weather_chart_series_names(self):
        p = self._payload()
        opt = weather_chart(p["weather"])
        self.assertEqual(opt["yAxis"]["name"], "度日")
        self.assertEqual(len(opt["series"]), 5)
        names = [s["name"] for s in opt["series"]]
        self.assertEqual(names, ["正常下沿", "正常区间", "正常均值", "实际周度", "未来7天"])
        self.assertEqual(opt["series"][1]["stack"], "normal")
        self.assertEqual(len(opt["series"][3]["data"]), 105)

    def test_root_as_of_is_older_of_two(self):
        p = self._payload()
        self.assertEqual(p["as_of"], "2026-12-11")
        self.assertEqual(p["storage_as_of"], "2026-12-11")
        self.assertEqual(p["weather_as_of"], "2026-12-20")


class FetchTest(unittest.TestCase):
    def test_fetch_storage_parses_and_caches(self):
        dates = pd.date_range("2024-01-05", periods=110, freq="7D")
        rows = []
        for i, d in enumerate(dates):
            for key, code in SERIES.items():
                rows.append({"period": d.strftime("%Y-%m-%d"), "series": code,
                             "value": str(3000 + i)})
        payload = json.dumps({"response": {"data": rows}}).encode()
        with tempfile.TemporaryDirectory() as td:
            with patch("fetchers.ng_fundamentals._download", return_value=payload):
                df, meta = fetch_storage(Path(td), use_cache=True)
            self.assertEqual(len(df), 110)
            self.assertFalse(meta["cache"])
            self.assertTrue((Path(td) / "ng_storage.csv").exists())
            # 第二次走缓存，不再下载
            with patch("fetchers.ng_fundamentals._download",
                       side_effect=AssertionError("不应联网")):
                df2, meta2 = fetch_storage(Path(td), use_cache=True)
            self.assertTrue(meta2["cache"])
            self.assertEqual(len(df2), 110)

    def test_fetch_storage_rejects_html(self):
        with tempfile.TemporaryDirectory() as td:
            with patch("fetchers.ng_fundamentals._download",
                       return_value=b"<HTML><HEAD><TITLE>Access Denied</TITLE>"):
                df, meta = fetch_storage(Path(td), use_cache=False)
            self.assertTrue(df.empty)
            self.assertIn("warning", meta)

    def test_fetch_weather_offline_empty(self):
        with tempfile.TemporaryDirectory() as td:
            daily, fc, meta = fetch_weather(Path(td), offline=True)
        self.assertTrue(daily.empty)
        self.assertTrue(fc.empty)
        self.assertEqual(meta["source"], "none")


if __name__ == "__main__":
    unittest.main()
