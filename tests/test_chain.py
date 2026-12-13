"""产业链拆解的口径测试：象限边界、缺行情不按 0 计、共有环节只计一次。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators import chain as C


def _stage(sid="s1", chain="ai", tier="up", mid=20, value="high", companies=None):
    return {
        "id": sid, "chain": chain, "tier": tier, "name": sid, "desc": "",
        "loc": {"mid": mid, "lo": mid - 5, "hi": mid + 5, "caliber": "", "year": "2025"},
        "value": value, "value_note": "", "indicator": "",
        "barrier": {"level": "中", "note": ""},
        "companies": companies or [{"code": "000001", "name": "甲"},
                                   {"code": "000002", "name": "乙"}],
    }


def _spec(stages, threshold=40):
    return {
        "threshold": threshold,
        "chains": [
            {"id": "ai", "name": "AI", "en": "AI", "lede": "",
             "tiers": [{"id": "up", "name": "上游", "sub": "", "note": ""}]},
            {"id": "ic", "name": "IC", "en": "IC", "lede": "",
             "tiers": [{"id": "up", "name": "上游", "sub": "", "note": ""}]},
        ],
        "stages": stages,
    }


class QuadrantTest(unittest.TestCase):
    def test_threshold_is_inclusive_on_the_right(self):
        self.assertEqual(C.quadrant_of(39.9, "high", 40), "tl")
        self.assertEqual(C.quadrant_of(40, "high", 40), "tr")
        self.assertEqual(C.quadrant_of(0, "high", 40), "tl")

    def test_value_decides_row(self):
        self.assertEqual(C.quadrant_of(10, "high", 40), "tl")
        self.assertEqual(C.quadrant_of(10, "low", 40), "bl")
        self.assertEqual(C.quadrant_of(90, "high", 40), "tr")
        self.assertEqual(C.quadrant_of(90, "low", 40), "br")

    def test_threshold_change_moves_the_border(self):
        self.assertEqual(C.quadrant_of(45, "high", 40), "tr")
        self.assertEqual(C.quadrant_of(45, "high", 50), "tl")


class DisplayTest(unittest.TestCase):
    def test_missing_change_is_a_dash(self):
        self.assertEqual(C.chg_text(None), "—")
        self.assertEqual(C.chg_class(None), "")

    def test_zero_change_is_not_missing(self):
        self.assertEqual(C.chg_text(0.0), "+0.00%")
        self.assertEqual(C.chg_class(0.0), "")

    def test_signs(self):
        self.assertEqual(C.chg_text(1.234), "+1.23%")
        self.assertEqual(C.chg_text(-1.235), "-1.24%")
        self.assertEqual(C.chg_class(0.1), "is-up")
        self.assertEqual(C.chg_class(-0.1), "is-down")


class AggregateTest(unittest.TestCase):
    def test_unquoted_companies_do_not_drag_the_average(self):
        st = _stage()
        quotes = {"000001": {"price": 10.0, "chg_pct": 4.0, "amount_yi": 12.0}}
        out = C._agg(st, quotes)
        self.assertEqual(out["n"], 2)
        self.assertEqual(out["quoted"], 1)
        self.assertEqual(out["chg_pct"], 4.0)
        self.assertEqual(out["amount_yi"], 12.0)
        self.assertEqual(out["companies"][1]["chg_txt"], "—")

    def test_no_quotes_means_dash_not_zero(self):
        out = C._agg(_stage(), {})
        self.assertIsNone(out["amount_yi"])
        self.assertEqual(out["amount_txt"], "—")
        self.assertEqual(out["chg_txt"], "—")


class BuildTest(unittest.TestCase):
    def test_shared_stage_appears_in_both_chains_but_counts_once(self):
        stages = [
            _stage("a", "ai", "up", 10),
            _stage("m", "both", "up", 20),
            _stage("i", "ic", "up", 30),
        ]
        payload = C.build(_spec(stages), {}, {"status": "degraded"})
        ai_row = payload["chains"][0]["rows"][0]["stages"]
        ic_row = payload["chains"][1]["rows"][0]["stages"]
        self.assertEqual([s["id"] for s in ai_row], ["a", "m"])
        self.assertEqual([s["id"] for s in ic_row], ["m", "i"])
        counted = sum(len(q["items"]) for q in payload["quadrants"])
        self.assertEqual(counted, 3)

    def test_row_order_is_by_localization_not_by_chain(self):
        # 共有环节在全局排序里自成一组，落进 AI 这一行时要按国产化率插回去
        stages = [
            _stage("a10", "ai", "up", 10),
            _stage("a70", "ai", "up", 70),
            _stage("m20", "both", "up", 20),
        ]
        payload = C.build(_spec(stages), {}, {"status": "degraded"})
        row = payload["chains"][0]["rows"][0]["stages"]
        self.assertEqual([s["id"] for s in row], ["a10", "m20", "a70"])

    def test_table_order_puts_shared_between_the_two_chains(self):
        stages = [
            _stage("i", "ic", "up", 10),
            _stage("a", "ai", "up", 10),
            _stage("m", "both", "up", 10),
        ]
        payload = C.build(_spec(stages), {}, {"status": "degraded"})
        self.assertEqual([s["id"] for s in payload["stages"]], ["a", "m", "i"])

    def test_call_names_the_lowest_three(self):
        stages = [_stage(f"s{v}", "ai", "up", v) for v in (5, 8, 12, 30)]
        payload = C.build(_spec(stages), {}, {"status": "degraded"})
        self.assertIn("s5", payload["call"])
        self.assertIn("s8", payload["call"])
        self.assertIn("s12", payload["call"])
        self.assertNotIn("s30", payload["call"])

    def test_degraded_quote_keeps_structure(self):
        payload = C.build(_spec([_stage()]), {}, {"status": "degraded", "missing": ["000001"]})
        self.assertEqual(payload["quote"]["status"], "degraded")
        self.assertEqual(payload["stages"][0]["amount_txt"], "—")
        self.assertEqual(payload["counts"]["stages"], 1)


class SpecFileTest(unittest.TestCase):
    """仓库里的清单本身也要体检：代码唯一、区间包住中值、口径非空。"""

    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "data" / "chain-spec.json"
        self.spec = C.load_spec(path)

    def test_ids_unique(self):
        ids = [s["id"] for s in self.spec["stages"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_localization_range_brackets_mid(self):
        for s in self.spec["stages"]:
            loc = s["loc"]
            self.assertLessEqual(loc["lo"], loc["mid"], s["id"])
            self.assertLessEqual(loc["mid"], loc["hi"], s["id"])
            self.assertTrue(0 <= loc["lo"] and loc["hi"] <= 100, s["id"])

    def test_every_stage_has_caliber_and_companies(self):
        for s in self.spec["stages"]:
            self.assertTrue(s["loc"]["caliber"].strip(), s["id"])
            self.assertTrue(s["loc"]["year"], s["id"])
            self.assertGreaterEqual(len(s["companies"]), 2, s["id"])

    def test_no_company_listed_twice_across_stages(self):
        seen = {}
        for s in self.spec["stages"]:
            for c in s["companies"]:
                self.assertNotIn(c["code"], seen, f"{c['code']} 同时出现在 {seen.get(c['code'])} 与 {s['id']}")
                seen[c["code"]] = s["id"]

    def test_shared_stage_only_marked_when_used_by_both(self):
        chains = {s["chain"] for s in self.spec["stages"]}
        self.assertIn("both", chains)


if __name__ == "__main__":
    unittest.main()
