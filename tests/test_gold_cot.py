"""黄金 CFTC COT：压缩包解析、净头寸构建与图表 option。"""
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fetchers.gold_cot import _parse_zip, fetch
from generators.gold_cot import build, chart_option

HEADER = [
    "Market and Exchange Names", "As of Date in Form YYYY-MM-DD",
    "Open Interest (All)",
    "Noncommercial Positions-Long (All)", "Noncommercial Positions-Short (All)",
    "Noncommercial Positions-Spreading (All)",
    "Commercial Positions-Long (All)", "Commercial Positions-Short (All)",
    "Nonreportable Positions-Long (All)", "Nonreportable Positions-Short (All)",
]


def _zip_from_rows(rows):
    csv = ",".join(f'"{h}"' for h in HEADER) + "\n"
    csv += "\n".join(",".join(str(x) for x in r) for r in rows) + "\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("annual.txt", csv)
    return buf.getvalue()


def _frame():
    return pd.DataFrame({
        "date": ["2026-12-01", "2026-12-08"],
        "open_interest": [350000, 360000],
        "noncomm_long": [200000, 210000],
        "noncomm_short": [50000, 48000],
        "noncomm_spread": [50000, 50000],
        "comm_long": [50000, 52000],
        "comm_short": [230000, 240000],
        "nonrep_long": [40000, 41000],
        "nonrep_short": [10000, 11000],
        "noncomm_net": [150000, 162000],
        "comm_net": [-180000, -188000],
        "nonrep_net": [30000, 30000],
    })


class ParseTest(unittest.TestCase):
    def test_parse_filters_gold_and_computes_nets(self):
        raw = _zip_from_rows([
            ["GOLD - COMMODITY EXCHANGE INC.", "2026-12-08", 360000,
             210000, 48000, 50000, 52000, 241000, 40000, 13000],
            ["SILVER - COMMODITY EXCHANGE INC.", "2026-12-08", 100000,
             30000, 10000, 0, 40000, 60000, 30000, 10000],
            ["MICRO GOLD - COMMODITY EXCHANGE INC.", "2026-12-08", 90000,
             20000, 10000, 0, 30000, 40000, 30000, 10000],
        ])
        df = _parse_zip(raw)
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["date"], "2026-12-08")
        self.assertEqual(df.iloc[0]["noncomm_net"], 162000)
        self.assertEqual(df.iloc[0]["comm_net"], -189000)
        self.assertEqual(df.iloc[0]["nonrep_net"], 27000)

    def test_offline_empty_dir_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            df, meta = fetch(Path(td), offline=True)
        self.assertTrue(df.empty)
        self.assertEqual(meta["source"], "none")


class BuildTest(unittest.TestCase):
    def test_latest_changes_and_percentile(self):
        p = build(_frame(), updated="2026-12-09")
        self.assertEqual(p["as_of"], "2026-12-08")
        last = p["latest"]
        self.assertEqual(last["noncomm_net"], 162000)
        self.assertEqual(last["comm_net"], -188000)
        self.assertEqual(last["nonrep_net"], 30000)
        self.assertEqual(last["chg"]["noncomm"], 12000)
        self.assertEqual(last["chg"]["comm"], -8000)
        self.assertAlmostEqual(last["noncomm_wan"], 16.2)
        self.assertAlmostEqual(last["comm_wan"], -18.8)
        self.assertEqual(last["percentile"]["noncomm"], 100)
        self.assertEqual(len(p["series"]["dates"]), 2)

    def test_chart_has_three_net_series_and_zero_line(self):
        opt = chart_option(build(_frame()))
        self.assertEqual(len(opt["series"]), 3)
        names = [s["name"] for s in opt["series"]]
        self.assertTrue(any("大机构" in n for n in names))
        self.assertTrue(any("散户" in n for n in names))
        self.assertEqual(opt["series"][0]["data"][-1], 16.2)
        self.assertEqual(opt["series"][1]["data"][-1], -18.8)
        self.assertIn("markLine", opt["series"][0])


if __name__ == "__main__":
    unittest.main()
