"""BL 本地目标与 CI 调仓清单测试。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators import bl_config as B
from generators import bl_target as T


def _cfg():
    rng = np.random.default_rng(11)
    n = 300
    idx = pd.bdate_range("2024-01-01", periods=n)
    cols = {}
    for k, v in [("equity", 0.012), ("growth", 0.022), ("bond", 0.001), ("gold", 0.010)]:
        cols[k] = 100 * np.cumprod(1 + rng.normal(0, v, n))
    prices = pd.DataFrame(cols, index=idx)
    sources = [
        {"key": k, "symbol": s, "name": nm, "asset_class": cl, "color": "#888"}
        for k, s, nm, cl in [
            ("equity", "510300", "沪深300ETF", "权益"),
            ("growth", "588000", "科创50ETF", "权益"),
            ("bond", "511010", "5年期国债ETF", "固收"),
            ("gold", "518880", "黄金ETF", "商品"),
        ]
    ]
    return B.build(prices, sources)


class SeedAndLoadTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _cfg()

    def test_seed_is_prior(self):
        s = T.seed_target(self.cfg)
        self.assertTrue(all(t == 0 for t in s["tilts"]))
        self.assertEqual(s["weights"], self.cfg["weight_rp"])

    def test_missing_file_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            t = T.load_target(Path(d) / "none.json", self.cfg)
        self.assertEqual(t["tilts"], [0.0] * 4)

    def test_bad_tilts_fall_back(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.json"
            p.write_text(json.dumps({"tilts": [1, 2]}))
            self.assertEqual(T.load_target(p, self.cfg)["tilts"], [0.0] * 4)
            p.write_text(json.dumps({"tilts": [2, 0, 0, 0]}))
            self.assertEqual(T.load_target(p, self.cfg)["tilts"], [0.0] * 4)

    def test_weights_recomputed_when_missing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.json"
            p.write_text(json.dumps({"tilts": [1, 0, 0, 0], "set_at": "2026-12-13"}))
            t = T.load_target(p, self.cfg)
        expect = B.solve_views(self.cfg, [1, 0, 0, 0])["weights"]
        self.assertTrue(np.allclose(t["weights"], expect, atol=1e-6))


class RebalanceTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _cfg()
        self.target = {
            "set_at": "2026-12-13", "as_of": self.cfg["as_of"],
            "tilts": [1, 0, 0, 0],
            "weights": [float(x) for x in B.solve_views(self.cfg, [1, 0, 0, 0])["weights"]],
            "note": "t",
        }

    def test_first_baseline_is_prior(self):
        rb = T.build(self.cfg, self.target, None)
        self.assertEqual(rb["baseline"], "prior")
        self.assertTrue(np.allclose(rb["previous"]["weights"], self.cfg["weight_rp"]))

    def test_actions_match_delta(self):
        rb = T.build(self.cfg, self.target, None)
        for r, a in zip(rb["actions"], self.cfg["assets"]):
            i = [x["key"] for x in self.cfg["assets"]].index(a["key"])
            self.assertAlmostEqual(r["delta_pp"], (self.target["weights"][i] - self.cfg["weight_rp"][i]) * 100, places=2)

    def test_turnover_is_half_l1(self):
        rb = T.build(self.cfg, self.target, None)
        self.assertAlmostEqual(rb["turnover_pp"],
                               sum(abs(r["delta_pp"]) for r in rb["actions"]) / 2, places=2)

    def test_same_target_keeps_previous_actions(self):
        rb1 = T.build(self.cfg, self.target, None)
        again = dict(self.target)
        rb2 = T.build(self.cfg, again, rb1)
        self.assertEqual(rb2["actions"], rb1["actions"])
        self.assertEqual(rb2["baseline"], rb1["baseline"])

    def test_changed_target_uses_last_as_baseline(self):
        rb1 = T.build(self.cfg, self.target, None)
        nxt = dict(self.target, set_at="2026-12-14", tilts=[-1, 0, 0, 0],
                   weights=[float(x) for x in B.solve_views(self.cfg, [-1, 0, 0, 0])["weights"]])
        rb2 = T.build(self.cfg, nxt, rb1)
        self.assertEqual(rb2["baseline"], "previous")
        self.assertTrue(np.allclose(rb2["previous"]["weights"], rb1["target"]["weights"]))

    def test_resave_same_tilts_keeps_actions_but_updates_date(self):
        rb1 = T.build(self.cfg, self.target, None)
        again = dict(self.target, set_at="2026-12-20", note="重新保存")
        rb2 = T.build(self.cfg, again, rb1)
        self.assertEqual(rb2["baseline"], rb1["baseline"])
        self.assertEqual(rb2["actions"], rb1["actions"])
        self.assertEqual(rb2["set_at"], "2026-12-20")
        self.assertEqual(rb2["target"]["note"], "重新保存")

    def test_zero_tilt_target_has_no_actions(self):
        zero = dict(self.target, tilts=[0, 0, 0, 0],
                    weights=[float(x) for x in self.cfg["weight_rp"]])
        rb = T.build(self.cfg, zero, None)
        self.assertTrue(all(r["side"] == "hold" for r in rb["actions"]))
        self.assertEqual(rb["turnover_pp"], 0.0)

    def test_write_outputs_creates_files(self):
        rb = T.build(self.cfg, self.target, None)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            paths = T.write_outputs(rb, root / "data", root / "static" / "bl-rebalance.json")
            self.assertEqual(len(paths), 2)
            for p in paths:
                self.assertTrue(p.exists())
                self.assertEqual(json.loads(p.read_bytes().decode("utf-8"))["set_at"], "2026-12-13")


if __name__ == "__main__":
    unittest.main()
