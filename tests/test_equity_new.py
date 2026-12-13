"""权益新增两模块：股票代码规范化 + 事件日历窗口/分组。"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fetchers.stock_diagnosis import (
    _call_with_retry, load_industry_map, norm_code,
)
from generators.event_calendar import CATEGORIES, build
from generators.index_quote import (
    _downsample, _nice_bounds, _spark, build_one, daily_option, intraday_option,
)
from generators.stock_diagnosis import _health, _report


class FinancialReportTest(unittest.TestCase):
    """原始报表科目取数：列名是科目、值按报告日索引（防回归）。"""

    def test_report_picks_column_not_date(self):
        import pandas as pd
        df = pd.DataFrame({
            "报告日": ["20260930", "20260630"],
            "应收账款": [1.0, 2.0],
            "货币资金": [3.0, 4.0],
        })
        self.assertEqual(_report(df, "应收账款"),
                         {"20260930": 1.0, "20260630": 2.0})
        self.assertEqual(_report(df, "存货"), {})  # 无此列

    def test_report_multi_subject_fallback(self):
        import pandas as pd
        df = pd.DataFrame({"报告日": ["20260930"], "客户存款(吸收存款)": [9.0]})
        self.assertEqual(_report(df, "客户存款(吸收存款)", "吸收存款"),
                         {"20260930": 9.0})

    def test_ocf_ratio_is_percent_not_multiple(self):
        """摘要给的是倍数（1.30），页面须显示 130% 而不是 1.30%。"""
        import pandas as pd
        abstract = pd.DataFrame({
            "指标": ["经营活动净现金/归属母公司的净利润"],
            "20260930": [1.30],
        })
        h = _health(abstract, None, None, None, {})
        ocf = next(x for x in h["core"] if x["key"] == "ocfNet")
        self.assertAlmostEqual(ocf["value"], 130.0)

    def test_bank_uses_deposit_structure(self):
        import pandas as pd
        balance = pd.DataFrame({
            "报告日": ["20260930"],
            "客户存款(吸收存款)": [1000.0],
            "发放贷款及垫款净额": [700.0],
        })
        h = _health(None, balance, None, None, {}, industry="银行")
        self.assertEqual([x["name"] for x in h["deposit"]],
                         ["客户存款", "发放贷款", "存贷比"])
        self.assertEqual(h["deposit"][2]["value"], "70.00%")

        # 非金融企业即使报表残留「客户存款」列，也走货币资金/短借口径
        balance2 = pd.DataFrame({
            "报告日": ["20260930"],
            "货币资金": [500.0], "短期借款": [100.0],
            "客户存款(吸收存款)": [0.0],
        })
        h2 = _health(None, balance2, None, None, {}, industry="食品饮料")
        self.assertEqual([x["name"] for x in h2["deposit"]],
                         ["货币资金", "短期借款", "存贷双高"])


class NormCodeTest(unittest.TestCase):
    def test_common_forms(self):
        cases = {
            "000001": ("000001", "sz000001"),
            "000001.SH": ("000001", "sz000001"),
            "600519.SH": ("600519", "sh600519"),
            "600519.SS": ("600519", "sh600519"),
            "sz000001": ("000001", "sz000001"),
            "300750.SZ": ("300750", "sz300750"),
            "  000001  ": ("000001", "sz000001"),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(norm_code(raw), expected)

    def test_short_digits_padded(self):
        self.assertEqual(norm_code("1"), ("000001", "sz000001"))

    def test_non_digit_has_no_sina(self):
        pure, sina = norm_code("平安银行")
        self.assertEqual(sina, "")


class RetryTest(unittest.TestCase):
    def test_retries_then_succeeds(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise RuntimeError("network blip")
            return "ok"

        self.assertEqual(_call_with_retry(flaky, tries=3, wait=0.01), "ok")
        self.assertEqual(calls["n"], 3)

    def test_raises_last_after_exhausted(self):
        calls = {"n": 0}

        def always_fail():
            calls["n"] += 1
            raise ValueError("down")

        with self.assertRaises(ValueError):
            _call_with_retry(always_fail, tries=2, wait=0.01)
        self.assertEqual(calls["n"], 2)


class IndustryMapTest(unittest.TestCase):
    def test_committed_map_covers_defaults(self):
        root = Path(__file__).resolve().parents[1]
        m = load_industry_map(root / "data")
        self.assertGreater(len(m), 4000)
        for code, name in {"000001": "银行", "600519": "食品饮料",
                           "300750": "电力设备"}.items():
            self.assertEqual(m.get(code), name)

    def test_missing_map_returns_empty(self):
        self.assertEqual(load_industry_map(Path(".") / "no-such-dir"), {})


class WordingTest(unittest.TestCase):
    """结论是数据描述，不含量化筛选之外的买卖/评级词（合规底线）。"""

    BANNED = {"回避", "警惕", "稳健", "买入", "卖出", "推荐", "建议买入", "建议卖出",
              "先排雷", "提款机", "纸面利润", "画饼", "定罪"}

    def test_summary_judge_are_neutral(self):
        root = Path(__file__).resolve().parents[1]
        p = json.loads((root / "data" / "stock-diagnosis.json").read_text(encoding="utf-8"))
        text = json.dumps({"summary": p["health"]["summary"], "judge": p["judge"],
                           "note": p["health"]["note"]}, ensure_ascii=False)
        for w in self.BANNED:
            self.assertNotIn(w, text, f"发现带推荐/定性嫌疑的措辞：{w}")

    def test_summary_has_level(self):
        root = Path(__file__).resolve().parents[1]
        p = json.loads((root / "data" / "stock-diagnosis.json").read_text(encoding="utf-8"))
        self.assertIn(p["health"]["summary"]["level"], {"ok", "warn", "danger"})


class EventCalendarTest(unittest.TestCase):
    def test_window_filters_events(self):
        p = build(today=date(2026, 12, 8), window_days=180)
        self.assertEqual(p["window"]["start"], "2026-12-08")
        self.assertEqual(p["window"]["end"], "2027-06-06")
        self.assertGreater(p["total"], 0)
        # 全部事件都落在窗口内
        for e in p["events"]:
            self.assertLessEqual(e["date"], "2027-06-06")
            self.assertGreaterEqual(e["date"], "2026-12-08")

    def test_days_to_is_consistent(self):
        p = build(today=date(2026, 12, 8), window_days=180)
        for e in p["events"]:
            y, m, d = map(int, e["date"].split("-"))
            self.assertEqual(e["days_to"], (date(y, m, d) - date(2026, 12, 8)).days)

    def test_months_group_matches_total(self):
        p = build(today=date(2026, 12, 8), window_days=180)
        self.assertEqual(sum(len(m["events"]) for m in p["months"]), p["total"])
        self.assertEqual(sum(c["count"] for c in p["categories"]), p["total"])

    def test_short_window_has_fewer_events(self):
        long = build(today=date(2026, 12, 8), window_days=180)
        short = build(today=date(2026, 12, 8), window_days=30)
        self.assertLess(short["total"], long["total"])


class IndexQuoteTest(unittest.TestCase):
    """指数速览：谁算昨收、缩略图坐标、轴范围与 option 结构（防回归）。"""

    @staticmethod
    def _frames():
        import pandas as pd
        minute = pd.DataFrame({
            "time": ["2026-12-11 09:31:00", "2026-12-11 09:32:00",
                     "2026-12-11 09:33:00", "2026-12-11 15:00:00"],
            "open": [3600.0, 3610.0, 3620.0, 3630.0],
            "high": [3612.0, 3622.0, 3632.0, 3635.0],
            "low": [3598.0, 3608.0, 3618.0, 3628.0],
            "close": [3610.0, 3620.0, 3630.0, 3629.0],
            "volume": [1e6, 2e6, 1.5e6, 5e8],
            "amount": [3.6e9, 7.2e9, 5.4e9, 1.8e10],
        })
        daily = pd.DataFrame({
            "date": ["2026-12-09", "2026-12-10", "2026-12-11"],
            "open": [3580.0, 3600.0, 3616.0],
            "high": [3610.0, 3640.0, 3635.0],
            "low": [3570.0, 3595.0, 3600.0],
            "close": [3600.0, 3652.0, 3629.0],
            "volume": [1e8, 1.2e8, 1.1e8],
        })
        return minute, daily

    def test_prev_close_from_daily_not_minute(self):
        minute, daily = self._frames()
        it = build_one({"key": "sh000001", "symbol": "sh000001", "code": "000001",
                        "name": "上证指数", "short": "上证"}, minute, daily)
        self.assertEqual(it["prev_close"], 3652.0)
        self.assertEqual(it["close"], 3629.0)
        self.assertAlmostEqual(it["chg"], -23.0, places=2)
        self.assertFalse(it["up"])

    def test_first_minute_labelled_open(self):
        minute, daily = self._frames()
        it = build_one({"key": "k", "symbol": "s", "code": "000001",
                        "name": "n", "short": "s"}, minute, daily)
        self.assertEqual(it["spark"]["t0"], "09:30")

    def test_spark_path_within_viewbox(self):
        sp = _spark([10.0, 20.0, 15.0], 18.0)
        self.assertTrue(sp["line"].startswith("M"))
        self.assertIn("L", sp["area"])
        self.assertTrue(0 <= sp["base_y"] <= 56)
        self.assertEqual(sp["last_x"], 198.0)
        self.assertTrue(0 <= sp["last_y"] <= 56)

    def test_downsample_keeps_last_point(self):
        vals = list(range(500))
        out = _downsample(vals, 120)
        self.assertEqual(len(out), 120)
        self.assertEqual(out[-1], 499)

    def test_nice_bounds_are_round(self):
        lo, hi = _nice_bounds(3604.43, 3652.71)
        self.assertLessEqual(lo, 3604.43)
        self.assertGreaterEqual(hi, 3652.71)
        self.assertEqual(lo % 10, 0)
        self.assertEqual(hi % 10, 0)

    def test_options_have_two_series_and_clock_axis(self):
        minute, daily = self._frames()
        it = build_one({"key": "k", "symbol": "s", "code": "000001",
                        "name": "n", "short": "s"}, minute, daily)
        opt = intraday_option(it)
        self.assertEqual(len(opt["series"]), 2)
        self.assertEqual(opt["xAxis"][0]["axisLabel"]["formatter"], "market-clock")
        self.assertIsNotNone(opt["yAxis"][1].get("max"))   # 量能封顶，别被收盘巨量压扁
        d = daily_option(it)
        self.assertEqual(len(d["series"]), 1)
        self.assertLessEqual(d["yAxis"]["min"], min(r["close"] for r in it["daily"]))

    def test_empty_minute_returns_none(self):
        import pandas as pd
        self.assertIsNone(build_one({"key": "k", "symbol": "s", "code": "",
                                     "name": "n", "short": "s"},
                                    pd.DataFrame(), pd.DataFrame()))


if __name__ == "__main__":
    unittest.main()
