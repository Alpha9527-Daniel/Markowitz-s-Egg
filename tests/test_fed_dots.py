"""美联储点阵图：SEP 表格解析、会议选取、中位/摘要构建与 ECharts option。"""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fetchers.fomc_dots as fd
from generators.fed_dots import build, chart_option, median_of

# 取 2026-12 SEP Figure 2 的完整分布（行序打乱，验证解析后排序）
FIG2 = """
<html><body>
<h4>Table 1. Economic projections</h4>
<table><tr><th>x</th></tr></table>
<h4>Figure 2. FOMC participants' assessments of appropriate monetary policy:
Midpoint of target range or target level for the federal funds rate</h4>
<p>Number of participants with projected midpoint of target range or target level</p>
<table class="pubtables">
<thead><tr>
  <th>Midpoint of target range or target level (Percent)</th>
  <th>2026</th><th>2027</th><th>2028</th><th>2029</th><th>Longer run</th>
</tr></thead>
<tbody>
<tr><th>4.875</th><td>&nbsp;</td><td>8</td><td>1</td><td>&nbsp;</td><td>&nbsp;</td></tr>
<tr><th>4.625</th><td>&nbsp;</td><td>9</td><td>3</td><td>&nbsp;</td><td>&nbsp;</td></tr>
<tr><th>4.125</th><td>18</td><td>&nbsp;</td><td>5</td><td>2</td><td>&nbsp;</td></tr>
<tr><th>3.875</th><td>&nbsp;</td><td>&nbsp;</td><td>5</td><td>6</td><td>2</td></tr>
<tr><th>3.625</th><td>&nbsp;</td><td>1</td><td>1</td><td>4</td><td>3</td></tr>
<tr><th>3.500</th><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>3</td></tr>
<tr><th>3.375</th><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>3</td><td>3</td></tr>
<tr><th>3.250</th><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>2</td></tr>
<tr><th>3.125</th><td>&nbsp;</td><td>&nbsp;</td><td>2</td><td>2</td><td>1</td></tr>
<tr><th>3.000</th><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>3</td></tr>
<tr><th>4.000</th><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td><td>1</td></tr>
</tbody></table>
<h4>Figure 3.A. Distribution of participants' projections</h4>
<table><tr><th>99</th><td>999</td></tr></table>
</body></html>
"""

PREV_DIST = {
    "2026": [[3.875, 2], [4.125, 12], [4.375, 4]],
    "2027": [[3.125, 1], [3.625, 3], [4.125, 6], [4.375, 8]],
    "2028": [[3.125, 4], [3.375, 1], [3.625, 3], [3.875, 5], [4.125, 4]],
    "2029": [[2.875, 1], [3.125, 4], [3.375, 2], [3.625, 7], [3.875, 3]],
    "长期": [
        [2.875, 1], [3.0, 6], [3.125, 1], [3.25, 2], [3.375, 1],
        [3.5, 2], [3.625, 2], [3.75, 1], [3.875, 2],
    ],
}

TARGET = {"lower": 4.0, "upper": 4.25, "mid": 4.125, "as_of": "2026-12-23"}


def _latest_data():
    parsed = fd.parse_dots(FIG2)
    return {
        "meeting": "2026-12-09",
        "years": parsed["years"],
        "dist": parsed["dist"],
        "prev": {"meeting": "2026-09-16", "years": list(PREV_DIST), "dist": PREV_DIST},
    }


class ParseTest(unittest.TestCase):
    def test_parse_figure2_distribution(self):
        out = fd.parse_dots(FIG2)
        self.assertEqual(out["years"], ["2026", "2027", "2028", "2029", "长期"])
        # 每一年的参与者人数
        counts = {y: sum(c for _, c in dots) for y, dots in out["dist"].items()}
        self.assertEqual(counts, {"2026": 18, "2027": 18, "2028": 17, "2029": 17, "长期": 18})
        # 行序被打乱，解析后按利率升序，且不会读进 Figure 3 的 99/999
        self.assertEqual(out["dist"]["2027"], [[3.625, 1], [4.625, 9], [4.875, 8]])
        self.assertEqual(max(r for r, _ in out["dist"]["长期"]), 4.0)
        self.assertEqual(out["dist"]["2026"], [[4.125, 18]])

    def test_missing_table_raises(self):
        with self.assertRaises(ValueError):
            fd.parse_dots("<html><body>nothing here</body></html>")

    def test_empty_table_raises(self):
        html = ("Figure 2. FOMC participants <table><tr><th>Midpoint</th><th>2026</th></tr></thead>"
                "<tbody><tr><th>4.125</th><td>&nbsp;</td></tr></tbody></table> Figure 3")
        with self.assertRaises(ValueError):
            fd.parse_dots(html)

    def test_calendar_and_meeting_pick(self):
        cal = """
        <a href="/monetarypolicy/fomcprojtabl20260916.htm">HTML</a>
        <a href="/monetarypolicy/fomcprojtabl20261209.htm">HTML</a>
        <a href="/monetarypolicy/fomcprojtabl20260318.htm">HTML</a>
        <a href="/monetarypolicy/fomcprojtabl20270317.htm">HTML</a>
        """
        dates = fd.parse_calendar(cal)
        self.assertEqual(dates, ["20260318", "20260916", "20261209", "20270317"])
        latest, prev = fd.pick_meetings(dates, date(2026, 12, 23))
        self.assertEqual((latest, prev), ("20261209", "20260916"))
        # 2027-03 的链接尚未发布时不能当「已发布」，只能取到 2026-03 且没有上一期
        latest, prev = fd.pick_meetings(dates, date(2026, 4, 1))
        self.assertEqual(latest, "20260318")
        self.assertIsNone(prev)
        # 全部链接都晚于今天：没有已发布的一期，不拿未来数据
        self.assertEqual(fd.pick_meetings(dates, date(2025, 12, 1)), (None, None))


class CacheTest(unittest.TestCase):
    def test_offline_and_same_day_cache_no_network(self):
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            cached = _latest_data()
            cached["fetched_at"] = "2026-12-23T08:00:00"
            (cache_dir / fd.CACHE_NAME).write_text(
                json.dumps(cached, ensure_ascii=False), encoding="utf-8"
            )
            # 离线读缓存
            got = fd.fetch_fed_dots(cache_dir, offline=True)
            self.assertEqual(got["meeting"], "2026-12-09")
            # 同日在线也直接复用缓存（不联网）
            got = fd.fetch_fed_dots(cache_dir, today=date(2026, 12, 23))
            self.assertEqual(got["meeting"], "2026-12-09")
            self.assertEqual(got["fetched_at"], "2026-12-23T08:00:00")


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.data = _latest_data()
        self.payload = build(self.data, TARGET)

    def test_median_of(self):
        self.assertEqual(median_of([[4.125, 18]]), 4.125)
        self.assertEqual(median_of([[3.625, 1], [4.625, 9], [4.875, 8]]), 4.625)
        # 偶数个、中间两档不同：取均值
        self.assertEqual(median_of([[3.25, 1], [3.5, 1]]), 3.375)
        self.assertIsNone(median_of([]))

    def test_medians_and_changes(self):
        rows = self.payload["medians"]
        self.assertEqual([m["value"] for m in rows], [4.125, 4.625, 4.125, 3.625, 3.4375])
        self.assertEqual([m["text"] for m in rows], ["4.125%", "4.625%", "4.125%", "3.625%", "3.438%"])
        self.assertEqual([m["chg_text"] for m in rows], ["持平", "+50bp", "+25bp", "持平", "+19bp"])
        self.assertEqual([m["dir"] for m in rows], ["flat", "up", "up", "flat", "up"])
        self.assertEqual(self.payload["participants"], 18)
        self.assertEqual(self.payload["meeting_label"], "2026 年 12 月 SEP")
        self.assertEqual(self.payload["prev_label"], "9 月")
        self.assertEqual(rows[0]["level_count"], 1)
        self.assertEqual(rows[1]["level_count"], 3)

    def test_target_and_summary(self):
        self.assertEqual(self.payload["target"]["lower_text"], "4.00%")
        self.assertEqual(self.payload["target"]["upper_text"], "4.25%")
        self.assertEqual(self.payload["target"]["mid_text"], "4.125%")
        summary = self.payload["summary"]
        self.assertIn("2026 年 18 位参与者一致落在当前区间中点 4.125%", summary)
        self.assertIn("较 9 月中位：2027 +50bp、2028 +25bp、长期 +19bp", summary)
        self.assertIn("2026、2029 持平", summary)
        self.assertIn("2027 中位 4.625%，较当前区间中点 4.125% 高 50bp", summary)
        note = self.payload["note"]
        self.assertIn("2028、2029 17 位", note)
        self.assertIn("2026-09-16 SEP", note)
        self.assertIn("4.00%–4.25%", note)

    def test_without_target_or_prev(self):
        data = _latest_data()
        data.pop("prev")
        payload = build(data, None)
        self.assertIsNone(payload["target"])
        self.assertIsNone(payload["prev_label"])
        self.assertEqual(payload["medians"][1]["chg_text"], "")
        self.assertNotIn("较", payload["summary"])
        self.assertNotIn("当前区间", payload["note"])

    def test_chart_option(self):
        opt = chart_option(self.data, self.payload)
        self.assertEqual(opt["tooltip"]["formatter"], "fed-dot")
        self.assertEqual(opt["xAxis"]["data"], ["2026", "2027", "2028", "2029", "长期"])
        self.assertEqual((opt["yAxis"]["min"], opt["yAxis"]["max"]), (2.5, 5.0))
        dots = opt["series"][0]["data"]
        self.assertEqual(len(dots), 88)
        # 2026 年 18 个点全部落在 4.125，横向偏移左右对称
        row = [d for d in dots if d["year"] == "2026"]
        self.assertEqual(len(row), 18)
        self.assertTrue(all(d["value"] == [0, 4.125] for d in row))
        offsets = [d["symbolOffset"][0] for d in row]
        self.assertAlmostEqual(sum(offsets), 0.0, places=5)
        self.assertEqual(len(set(offsets)), 18)
        self.assertTrue(all(abs(o) <= 58 for o in offsets))
        self.assertEqual(row[0]["count"], 18)
        self.assertEqual(row[0]["total"], 18)
        self.assertEqual(row[0]["median"], 4.125)
        # 中位线 5 个点；上一期虚线 5 个点
        self.assertEqual(opt["series"][1]["data"][:2], [[0, 4.125], [1, 4.625]])
        self.assertEqual(opt["series"][2]["data"][0], [0, 4.125])
        self.assertEqual(opt["series"][2]["lineStyle"]["type"], "dashed")
        # JSON 可直接序列化（无 NaN）
        json.dumps(opt, allow_nan=False, ensure_ascii=False)

    def test_chart_without_prev_has_two_series(self):
        data = _latest_data()
        data.pop("prev")
        payload = build(data, TARGET)
        opt = chart_option(data, payload)
        self.assertEqual(len(opt["series"]), 2)


class GeneratedFileTest(unittest.TestCase):
    """仓库里落盘的数据与图表应保持同源、完整。"""

    root = Path(__file__).resolve().parents[1]

    def test_data_file(self):
        path = self.root / "data" / "fed-dots.json"
        if not path.exists():
            self.skipTest("fed-dots.json 尚未生成")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["medians"]), len(data["years"]))
        self.assertTrue(data["meeting"])
        self.assertTrue(data["summary"])
        self.assertTrue(data["note"])
        self.assertTrue(any(m["level_count"] == 1 for m in data["medians"]))

    def test_chart_file(self):
        path = self.root / "static" / "charts" / "macro" / "fed-dots.json"
        if not path.exists():
            self.skipTest("fed-dots.json 图表尚未生成")
        opt = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(opt["tooltip"]["formatter"], "fed-dot")
        self.assertGreater(len(opt["series"][0]["data"]), 50)
        self.assertEqual(len(opt["series"][1]["data"]), 5)


if __name__ == "__main__":
    unittest.main()
