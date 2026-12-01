"""数据管线报告与缓存策略：严格 / 宽松退出码，离线与失败回退。"""
import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pathlib import Path

import pandas as pd

from utils.pipeline import (
    CACHE, ERROR, FALLBACK, MISSING, OFFLINE,
    PipelineReport, cached_table, report,
)


class ExitCodeTest(unittest.TestCase):
    def setUp(self):
        self.r = PipelineReport()

    def test_clean_run_is_zero(self):
        self.assertEqual(self.r.exit_code(), 0)
        self.r.live("宏观", "CPI")
        self.assertEqual(self.r.exit_code(), 0)

    def test_fallback_fails_only_in_strict_mode(self):
        self.r.configure(strict=True)
        self.r.fallback("宏观", "CPI", "沿用旧缓存")
        self.assertEqual(self.r.exit_code(), 1)

        self.r.configure(strict=False)
        self.r.fallback("宏观", "CPI", "沿用旧缓存")
        self.assertEqual(self.r.exit_code(), 0)

    def test_missing_and_error_always_fail(self):
        for level in (MISSING, ERROR):
            for strict in (True, False):
                with self.subTest(level=level, strict=strict):
                    self.r.configure(strict=strict)
                    self.r.record("宏观", "CPI", level, "测试")
                    self.assertEqual(self.r.exit_code(), 1)

    def test_summary_mentions_mode_and_problems(self):
        self.r.configure(offline=True, strict=False)
        self.r.fallback("宏观", "CPI", "接口失败")
        text = self.r.summary()
        self.assertIn("离线", text)
        self.assertIn("允许旧数据", text)
        self.assertIn("降级", text)
        self.assertIn("宏观.CPI", text)


class CachedTableTest(unittest.TestCase):
    def setUp(self):
        report.configure()

    def _cache(self, root):
        path = root / "sample.csv"
        pd.DataFrame({"日期": pd.to_datetime(["2026-11-28", "2026-11-29"]),
                      "value": [1.0, 2.0]}).to_csv(path, index=False, encoding="utf-8-sig")
        return path

    def test_offline_reads_cache_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = self._cache(root)
            df = cached_table("g", "n", lambda: pd.DataFrame(), path,
                              offline=True, date_cols=("日期",))
            self.assertEqual(len(df), 2)
            self.assertEqual(report.counts()[OFFLINE], 1)
            self.assertEqual(report.exit_code(), 0)

    def test_offline_without_cache_is_missing(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "absent.csv"
            df = cached_table("g", "n", lambda: pd.DataFrame(), path, offline=True)
            self.assertTrue(df.empty)
            self.assertEqual(report.counts()[MISSING], 1)
            self.assertEqual(report.exit_code(), 1)

    def test_online_failure_falls_back_to_stale_cache(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._cache(Path(td))

            def boom():
                raise RuntimeError("network down")

            df = cached_table("g", "n", boom, path, use_cache=False, offline=False)
            self.assertEqual(len(df), 2)
            self.assertEqual(report.counts()[FALLBACK], 1)
            self.assertEqual(report.exit_code(), 1)  # 严格模式下不允许静默降级

    def test_fresh_cache_skips_network(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._cache(Path(td))
            called = []

            def fetcher():
                called.append(True)
                return pd.DataFrame({"日期": [pd.Timestamp("2026-11-30")], "value": [9.0]})

            df = cached_table("g", "n", fetcher, path, use_cache=True,
                              offline=False, max_age_hours=12)
            self.assertEqual(len(df), 2)
            self.assertEqual(called, [])
            self.assertEqual(report.counts()[CACHE], 1)

    def test_corrupt_cache_is_reported_as_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad.csv"
            # 非法 UTF-8 让 pd.read_csv 直接抛错，才会走到「缓存损坏」分支
            path.write_bytes(b"\xff\xfe\x00\x01broken")
            df = cached_table("g", "n", lambda: pd.DataFrame(), path, offline=True)
            self.assertTrue(df.empty)
            self.assertEqual(report.counts()[FALLBACK], 1)
            self.assertEqual(report.counts()[MISSING], 1)


if __name__ == "__main__":
    unittest.main()
