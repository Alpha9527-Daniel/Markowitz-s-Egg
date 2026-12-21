"""科技信用（美国科技公司 5Y CDS）：CSV 解析、payload 构建、图表 option、缓存回退。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fetchers import tech_credit as P
from generators.tech_credit import build, chart_option


def _frame():
    return pd.DataFrame({
        "code": ["AAPL"] * 3 + ["MSFT"] * 6 + ["ORCL"] * 3,
        "date": [
            "2026-09-01", "2026-11-01", "2026-12-18",
            "2026-08-01", "2026-09-01", "2026-10-01",
            "2026-11-01", "2026-11-15", "2026-12-18",
            "2026-09-01", "2026-11-01", "2026-12-18",
        ],
        "spread": [
            30.0, 36.0, 44.5,
            50.0, 55.0, 60.0, 50.0, 48.0, 44.0,
            100.0, 200.0, 352.0,
        ],
    })


class ParseTest(unittest.TestCase):
    def test_parse_csv_to_long_frame(self):
        raw = "date,close\n2026-12-16,0\n2026-12-17,44\n2026-12-18,44.5\nnot-a-date,10\n"
        df = P._parse(raw, "AAPL")
        self.assertEqual(len(df), 2, "0 值与坏日期应被剔除")
        self.assertEqual(list(df.columns), ["code", "date", "spread"])
        self.assertEqual(df.iloc[-1]["date"], "2026-12-18")
        self.assertAlmostEqual(df.iloc[-1]["spread"], 44.5)
        self.assertTrue((df["spread"] > 0).all())

    def test_offline_empty_dir_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            df, meta = P.fetch(Path(td), offline=True)
        self.assertTrue(df.empty)
        self.assertEqual(meta["source"], "none")


class FetchCacheTest(unittest.TestCase):
    def _fake(self, price=44.0):
        calls = []

        def fake(code, timeout=25, years=5):
            calls.append(code)
            return f"date,close\n2026-12-17,{price}\n2026-12-18,{price + 0.5}\n"

        return fake, calls

    def test_fetch_writes_cache_then_hits_it(self):
        fake, calls = self._fake()
        with tempfile.TemporaryDirectory() as td:
            with patch.object(P, "_download", fake):
                df, meta = P.fetch(Path(td), use_cache=True)
            self.assertEqual(len(calls), len(P.CODES))
            self.assertEqual(len(df), len(P.CODES) * 2)
            self.assertTrue((Path(td) / "tech_credit.csv").exists())
            self.assertFalse(meta.get("cache"))

            calls.clear()
            with patch.object(P, "_download", fake):
                df2, meta2 = P.fetch(Path(td), use_cache=True)
            self.assertEqual(len(calls), 0, "缓存未过期时不应再发请求")
            self.assertTrue(meta2.get("cache"))
            self.assertEqual(len(df2), len(df))

    def test_failed_company_falls_back_to_cached_rows(self):
        fake, _ = self._fake()
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            with patch.object(P, "_download", fake):
                P.fetch(cache_dir, use_cache=True)
            # 把缓存改旧，强制重新抓取；只让 NVDA 成功，其余失败
            cache_file = cache_dir / "tech_credit.csv"
            old = 1000000000
            os.utime(cache_file, (old, old))

            def partial(code, timeout=25, years=5):
                if code == "NVDA":
                    return "date,close\n2026-12-18,999\n"
                raise RuntimeError("timeout")

            with patch.object(P, "_download", partial):
                df, meta = P.fetch(cache_dir, use_cache=True)
            self.assertEqual(float(df[df["code"] == "NVDA"]["spread"].iloc[-1]), 999.0)
            # 其它公司沿用旧缓存的 44.5 而不是丢失
            others = df[df["code"] == "AAPL"]["spread"].tolist()
            self.assertEqual(others, [44.0, 44.5])
            self.assertTrue(meta.get("stale"))
            # NVDA 成功，不应出现在失败提示里；其余公司应被记入 warning
            self.assertNotIn("NVDA", meta.get("warning", ""))
            self.assertIn("AAPL", meta.get("warning", ""))


class BuildTest(unittest.TestCase):
    def test_build_orders_by_spread_and_computes_changes(self):
        p = build(_frame(), updated="2026-12-21")
        self.assertEqual(p["as_of"], "2026-12-18")
        codes = [c["code"] for c in p["companies"]]
        self.assertEqual(codes, ["ORCL", "AAPL", "MSFT"])

        orcl = p["companies"][0]
        self.assertEqual(orcl["spread"], 352.0)
        self.assertEqual(orcl["chg"], 152.0)
        self.assertEqual(orcl["chg_1m"], 152.0)
        self.assertEqual(orcl["chg_text"], "+152.0")
        self.assertEqual(orcl["chg_cls"], "up")

        aapl = p["companies"][1]
        self.assertEqual(aapl["name"], "Apple")
        self.assertAlmostEqual(aapl["chg"], 8.5)
        self.assertAlmostEqual(aapl["chg_1m"], 8.5)
        # 只有 3 个观测点，不给分位
        self.assertIsNone(aapl["pct"])
        self.assertEqual(aapl["pct_text"], "—")

        msft = p["companies"][2]
        self.assertEqual(msft["name"], "Microsoft")
        self.assertEqual(msft["chg"], -4.0)
        self.assertEqual(msft["chg_cls"], "down")
        self.assertEqual(msft["chg_text"], "-4.0")
        self.assertEqual(msft["points"], 6)
        self.assertEqual(msft["low"], 44.0)
        self.assertEqual(msft["high"], 60.0)
        self.assertEqual(msft["pct"], 17)
        self.assertEqual(msft["pct_text"], "17%")

        s = p["summary"]
        self.assertEqual(s["n"], 3)
        self.assertEqual(s["max"]["code"], "ORCL")
        self.assertEqual(s["min"]["code"], "MSFT")
        self.assertEqual(s["widest_1m"]["code"], "ORCL")
        self.assertIn("CDS", p["note"])
        self.assertIn("ORCL", s["judge"])

    def test_chart_option_has_time_axis_and_series_per_company(self):
        p = build(_frame())
        opt = chart_option(p)
        self.assertEqual(opt["xAxis"]["type"], "time")
        self.assertEqual(len(opt["series"]), 3)
        self.assertEqual(opt["series"][0]["name"], "ORCL Oracle")
        self.assertEqual(opt["series"][0]["data"], [["2026-09-01", 100.0], ["2026-11-01", 200.0], ["2026-12-18", 352.0]])
        self.assertTrue(opt.get("dataZoom"))
        self.assertFalse(opt["title"].get("text"))


if __name__ == "__main__":
    unittest.main()
