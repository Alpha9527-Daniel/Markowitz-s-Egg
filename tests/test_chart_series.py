"""长序列图表抽稀：保留首尾、压到预算内、阶梯线只留变点。"""
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators.chart_gen import ChartGenerator
from utils.chart_series import thin_option, thin_points, thin_step


class ThinPointsTest(unittest.TestCase):
    def test_short_series_untouched(self):
        pts = [["2026-01-01", 1.0], ["2026-01-02", 2.0]]
        self.assertEqual(thin_points(pts, max_points=720), pts)

    def test_endpoints_kept_and_budget_respected(self):
        pts = [[f"2026-01-{i:02d}", i % 30] for i in range(1, 2601)]
        out = thin_points(pts, max_points=100)
        self.assertEqual(len(out), 100)
        self.assertEqual(out[0], pts[0])
        self.assertEqual(out[-1], pts[-1])

    def test_spike_is_preserved(self):
        # 中间一个尖峰：LTTB 应选中它，而不是均匀抽样错过
        pts = [[f"d{i}", 0.0] for i in range(1000)]
        pts[500][1] = 99.0
        out = thin_points(pts, max_points=100)
        self.assertIn(["d500", 99.0], out)

    def test_none_values_do_not_crash(self):
        pts = [[f"d{i}", None if i < 5 else float(i)] for i in range(600)]
        out = thin_points(pts, max_points=80)
        self.assertLessEqual(len(out), 80)
        self.assertEqual(out[-1], pts[-1])

    def test_step_compresses_to_change_points(self):
        pts = [["d1", 2.0], ["d2", 2.0], ["d3", 1.5], ["d4", 1.5], ["d5", 2.0]]
        self.assertEqual(thin_step(pts), [["d1", 2.0], ["d3", 1.5], ["d5", 2.0]])

    def test_step_keeps_last_date_when_value_flat(self):
        pts = [["d1", 2.0], ["d2", 2.0], ["d3", 2.0]]
        self.assertEqual(thin_step(pts), [["d1", 2.0], ["d3", 2.0]])

    def test_option_thins_line_and_step_only(self):
        pts = [[f"d{i}", float(i)] for i in range(1000)]
        opt = {
            "xAxis": {"type": "category", "data": pts},  # 非 series 不动
            "series": [
                {"name": "line", "type": "line", "data": list(pts)},
                {"name": "step", "type": "line", "step": "end", "data": [["d0", 1], ["d1", 1]]},
                {"name": "plain", "type": "line", "data": [1, 2, 3]},
            ],
        }
        thin_option(opt, max_points=50)
        self.assertEqual(len(opt["series"][0]["data"]), 50)
        self.assertEqual(opt["series"][1]["data"], [["d0", 1], ["d1", 1]])
        self.assertEqual(opt["series"][2]["data"], [1, 2, 3])
        self.assertEqual(len(opt["xAxis"]["data"]), 1000)


class BuilderThinningTest(unittest.TestCase):
    def test_cn_us_yield_is_thinned(self):
        dates = pd.date_range("2015-01-01", periods=3000, freq="D")
        df = pd.DataFrame({
            "日期": dates,
            "中国国债收益率10年": [2.0 + i / 10000 for i in range(len(dates))],
            "美国国债收益率10年": [3.0 + i / 10000 for i in range(len(dates))],
        })
        opt = ChartGenerator(Path(".")).cn_us_yield(df)
        for s in opt["series"]:
            self.assertLessEqual(len(s["data"]), 720)
            self.assertEqual(s["data"][-1][0], dates[-1].strftime("%Y-%m-%d"))


if __name__ == "__main__":
    unittest.main()


class ThinCategoryDataTest(unittest.TestCase):
    def test_preserves_alignment_and_caps_points(self):
        from utils.chart_series import thin_category_data
        cats = [f"2000-{i:02d}" for i in range(1, 241)]
        vals = [float((i * 7) % 13) for i in range(240)]
        c, v = thin_category_data(cats, vals, max_points=50)
        self.assertLessEqual(len(c), 50)
        self.assertEqual(len(c), len(v))
        self.assertEqual(c[0], cats[0])
        self.assertEqual(c[-1], cats[-1])
        mapping = dict(zip(cats, vals))
        for cat, val in zip(c, v):
            self.assertEqual(mapping[cat], val)

    def test_short_series_untouched(self):
        from utils.chart_series import thin_category_data
        self.assertEqual(thin_category_data(["a", "b"], [1, 2]), (["a", "b"], [1, 2]))

    def test_length_mismatch_raises(self):
        from utils.chart_series import thin_category_data
        with self.assertRaises(ValueError):
            thin_category_data(["a", "b"], [1])
