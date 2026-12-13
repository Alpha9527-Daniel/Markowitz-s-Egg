"""图表标题口径：标题由页面 sheet 头承担，option 里不再画（防重复标题回归）。"""
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators.chart_gen import ChartGenerator


class ChartTitleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cg = ChartGenerator(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_yield_curve_title_is_page_level(self):
        dates = pd.date_range("2026-01-01", periods=25, freq="D")
        df = pd.DataFrame({
            "日期": dates,
            "中国国债收益率2年": [1.1 + i * 0.01 for i in range(25)],
            "中国国债收益率5年": [1.3 + i * 0.01 for i in range(25)],
            "中国国债收益率10年": [1.5 + i * 0.01 for i in range(25)],
            "中国国债收益率30年": [2.0 + i * 0.01 for i in range(25)],
        })
        opt = self.cg.yield_curve(df)
        self.assertEqual(opt["title"], {"show": False})
        self.assertEqual(opt["legend"]["top"], 4)
        self.assertEqual(opt["grid"]["top"], 30)

    def test_commodity_title_is_page_level(self):
        df = pd.DataFrame({
            "日期": pd.date_range("2026-01-01", periods=5, freq="D"),
            "收盘": [3600.0, 3610.0, 3605.0, 3620.0, 3636.24],
        })
        opt = self.cg.commodity_price(df, "COMEX黄金", "美元/盎司")
        self.assertEqual(opt["title"], {"show": False})
        self.assertEqual(opt["grid"]["top"], 16)
        self.assertEqual(opt["series"][0]["name"], "COMEX黄金")


if __name__ == "__main__":
    unittest.main()
