"""事件日历抓取融合测试：去重、分类、影响分级、来源标注。"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "fetchers"))

from generators import event_calendar as E
import event_feed as F


def manual():
    return [{
        "date": "2026-12-15", "date_end": None, "label": "12月15日",
        "title": "美联储 12 月议息会议", "category": "macro", "category_name": "宏观政策",
        "color": "#ddba4e", "certainty": "确定", "impact": "高", "days_to": 2,
        "sectors": ["贵金属", "成长股"], "logic": "人工逻辑", "watch": "人工观察",
    }]


def feed(items):
    return {"status": "ok", "as_of": "2026-12-13", "source": "wallstreetcn",
            "count": len(items), "items": items}


def item(day, title, imp=4, region="中国"):
    return {"date": day, "time": "10:00", "title": title, "region": region,
            "importance": imp, "type": "FD", "foresight": "", "url": ""}


class EventFeedTest(unittest.TestCase):
    def test_time_stamp_beijing(self):
        self.assertEqual(F._beijing(1797282000), ("2026-12-15", "05:00"))

    def test_stamp_roundtrip(self):
        d = date(2026, 12, 15)
        self.assertEqual(F._beijing(F._stamp(d))[0], "2026-12-15")

    def test_importance_filter(self):
        self.assertTrue(F._keep({"importance": 4, "country": "英国"}))
        self.assertTrue(F._keep({"importance": 3, "country": "中国"}))
        self.assertFalse(F._keep({"importance": 3, "country": "英国"}))
        self.assertFalse(F._keep({"importance": 2, "country": "中国"}))

    def test_fuse_adds_and_marks_source(self):
        ev, meta = E.fuse_feed(manual(), feed([item("2026-12-16", "统计局发布 11 月 CPI 数据")]),
                               date(2026, 12, 13), date(2027, 6, 11))
        self.assertEqual(meta["added"], 1)
        self.assertEqual(len(ev), 2)
        auto = ev[-1]
        self.assertEqual(auto["source"], "feed")
        self.assertEqual(auto["impact"], "高")
        self.assertEqual(auto["category"], "macro")
        self.assertIn("CPI", auto["title"])

    def test_fuse_dedup_by_title(self):
        ev, meta = E.fuse_feed(
            manual(),
            feed([item("2026-12-16", "11月70个大中城市商品住宅销售价格公布"),
                  item("2026-12-17", "11月 70 个大中城市商品住宅销售价格公布")]),
            date(2026, 12, 13), date(2027, 6, 11))
        self.assertEqual(meta["added"], 1)
        self.assertEqual(meta["deduped"], 1)
        self.assertEqual(len(ev), 2)

    def test_fuse_skips_manual_duplicate(self):
        ev, meta = E.fuse_feed(
            manual(), feed([item("2026-12-15", "美联储12月议息会议")]),
            date(2026, 12, 13), date(2027, 6, 11))
        self.assertEqual(meta["added"], 0)
        self.assertEqual(meta["deduped"], 1)
        self.assertEqual(len(ev), 1)

    def test_fuse_three_star_is_mid(self):
        ev, _ = E.fuse_feed(manual(), feed([item("2026-12-16", "11月工业增加值", imp=3)]),
                            date(2026, 12, 13), date(2027, 6, 11))
        self.assertEqual(ev[-1]["impact"], "中")

    def test_fuse_out_of_window_ignored(self):
        ev, meta = E.fuse_feed(manual(), feed([item("2026-01-01", "陈旧数据")]),
                               date(2026, 12, 13), date(2027, 6, 11))
        self.assertEqual(meta["added"], 0)

    def test_no_feed_returns_manual_only(self):
        for f in (None, {}, {"status": "error"}, {"status": "ok", "items": []}):
            with self.subTest(f=f):
                ev, meta = E.fuse_feed(manual(), f, date(2026, 12, 13), date(2027, 6, 11))
                self.assertEqual(len(ev), 1)
                self.assertFalse(meta["fetched"])

    def test_build_embeds_feed_meta(self):
        p = E.build(today=date(2026, 12, 13), window_days=180,
                    feed=feed([item("2026-12-16", "统计局发布 11 月 CPI 数据")]))
        self.assertTrue(p["feed_meta"]["fetched"])
        self.assertGreaterEqual(p["total"], 2)
        self.assertIn("华尔街见闻", p["note"])


if __name__ == "__main__":
    unittest.main()
