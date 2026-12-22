"""跨模块新鲜度：日期解析与 build()。"""
import json
import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from datetime import date
from pathlib import Path

from generators.freshness import SPECS, build, parse_date


class ParseDateTest(unittest.TestCase):
    def test_supported_formats(self):
        cases = {
            "2026-11-30": date(2026, 11, 30),
            "2026-9-3": date(2026, 9, 3),
            "2026-09": date(2026, 9, 1),
            "2025": date(2025, 12, 31),
            "20261130": date(2026, 11, 30),
            "2026-11-30T10:00:00+08:00": date(2026, 11, 30),
            "as of 2026-11-30 (revision)": date(2026, 11, 30),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_date(raw), expected)

    def test_unparseable_returns_none(self):
        for raw in (None, "", "n/a", "2026-13-01", "2026-02-30", "20260230", "2026/11/30"):
            with self.subTest(raw=raw):
                self.assertIsNone(parse_date(raw))


class BuildTest(unittest.TestCase):
    def _dir_with(self, stem, payload):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        (root / f"{stem}.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        return td, root

    def test_fresh_file_is_ok(self):
        td, root = self._dir_with("market-snapshot", {"date": "2026-11-30"})
        try:
            out = build(root, today=date(2026, 12, 1))
        finally:
            td.cleanup()
        self.assertEqual(len(out["items"]), len(SPECS))
        item = next(i for i in out["items"] if i["key"] == "market-snapshot")
        self.assertEqual(item["status"], "ok")
        self.assertEqual(item["observed"], "2026-11-30")
        self.assertEqual(item["age_days"], 1)
        self.assertEqual(item["threshold_days"], 10)
        self.assertNotIn("market-snapshot", [i["key"] for i in out["stale"]])

    def test_old_file_is_stale(self):
        td, root = self._dir_with("market-snapshot", {"date": "2025-01-01"})
        try:
            out = build(root, today=date(2026, 12, 1))
        finally:
            td.cleanup()
        item = next(i for i in out["items"] if i["key"] == "market-snapshot")
        self.assertEqual(item["status"], "stale")
        self.assertIn("market-snapshot", [i["key"] for i in out["stale"]])
        self.assertGreater(item["age_days"], item["threshold_days"])

    def test_nested_date_field_and_missing_files(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        (root / "industrial.json").write_text(
            json.dumps({"inventory": {"as_of": "2026-11"}}), encoding="utf-8"
        )
        try:
            out = build(root, today=date(2026, 12, 1))
        finally:
            td.cleanup()
        industrial = next(i for i in out["items"] if i["key"] == "industrial")
        # 月频观测按月末计算，2026-11 在 12-01 只过了 1 天
        self.assertEqual(industrial["observed"], "2026-11-30")
        self.assertEqual(industrial["age_days"], 1)
        self.assertEqual(industrial["status"], "ok")
        # 其余未提供文件应标记 unknown 而不是抛异常
        unknowns = [i for i in out["items"] if i["status"] == "unknown"]
        self.assertEqual(len(unknowns), len(SPECS) - 1)
        self.assertEqual(len(out["stale"]), len(SPECS) - 1)

    def test_aging_threshold(self):
        # 10 天窗口的 75% = 7.5 天，8 天应进入 aging
        td, root = self._dir_with("market-snapshot", {"date": "2026-11-23"})
        try:
            out = build(root, today=date(2026, 12, 1))
        finally:
            td.cleanup()
        item = next(i for i in out["items"] if i["key"] == "market-snapshot")
        self.assertEqual(item["status"], "aging")
        self.assertEqual(out["aging"][0]["key"], "market-snapshot")

    def test_month_granularity_uses_month_end(self):
        # 10 月工业数据在 12-22 只是进入 aging，不应因按 10-01 起算被判 stale
        td, root = self._dir_with("industrial", {"inventory": {"as_of": "2026-10"}})
        try:
            out = build(root, today=date(2026, 12, 22))
        finally:
            td.cleanup()
        item = next(i for i in out["items"] if i["key"] == "industrial")
        self.assertEqual(item["observed"], "2026-10-31")
        self.assertEqual(item["age_days"], 52)
        self.assertEqual(item["status"], "aging")

    def test_current_month_is_clamped_to_today(self):
        td, root = self._dir_with("commodity-axis", {"as_of": "2026-12"})
        try:
            out = build(root, today=date(2026, 12, 22))
        finally:
            td.cleanup()
        item = next(i for i in out["items"] if i["key"] == "commodity-axis")
        self.assertEqual(item["observed"], "2026-12-22")
        self.assertEqual(item["age_days"], 0)
        self.assertEqual(item["status"], "ok")
        self.assertEqual(item["frequency"], "月频")


if __name__ == "__main__":
    unittest.main()
