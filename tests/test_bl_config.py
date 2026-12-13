"""BL 配置器的口径测试：零观点必须还原先验，观点方向必须正确。"""
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators import bl_config as B


def _fake_prices(days: int = 400, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-01", periods=days)
    vols = {"equity": 0.012, "growth": 0.022, "bond": 0.001, "gold": 0.010}
    data = {}
    for k, v in vols.items():
        shocks = rng.normal(0, v, days)
        data[k] = 100 * np.cumprod(1 + shocks)
    return pd.DataFrame(data, index=idx)


def _fake_sources() -> list[dict]:
    return [
        {"key": k, "symbol": s, "name": n, "asset_class": c, "color": "#888"}
        for k, s, n, c in [
            ("equity", "510300", "沪深300ETF", "权益"),
            ("growth", "588000", "科创50ETF", "权益"),
            ("bond", "511010", "5年期国债ETF", "固收"),
            ("gold", "518880", "黄金ETF", "商品"),
        ]
    ]


class CovarianceTest(unittest.TestCase):
    def test_ewma_cov_is_symmetric_and_positive(self):
        prices = _fake_prices()
        cov = B.ewma_cov(prices.pct_change().dropna(), lam=0.99, window=300)
        self.assertEqual(cov.shape, (4, 4))
        self.assertTrue(np.allclose(cov, cov.T))
        self.assertTrue(np.all(np.diag(cov) > 0))
        self.assertTrue(np.all(np.linalg.eigvalsh(cov) > -1e-12))

    def test_clip_returns_caps_and_counts(self):
        df = pd.DataFrame({"a": [0.01, 0.30, -0.25, 0.02]})
        out, clipped = B.clip_returns(df, 0.105)
        self.assertEqual(clipped, 2)
        self.assertTrue(out["a"].abs().max() <= 0.105 + 1e-12)


class RiskParityTest(unittest.TestCase):
    def test_weights_feasible(self):
        cov = B.ewma_cov(_fake_prices().pct_change().dropna(), window=300)
        w = B.risk_parity(cov, 0.05, 0.70)
        self.assertAlmostEqual(float(w.sum()), 1.0, places=9)
        self.assertTrue(np.all(w >= 0.05 - 1e-9))
        self.assertTrue(np.all(w <= 0.70 + 1e-9))

    def test_risk_contributions_equal_when_interior(self):
        cov = np.array([[0.04, 0.005, 0.0], [0.005, 0.09, 0.0], [0.0, 0.0, 0.0225]])
        w = B.risk_parity(cov, 0.05, 0.90)
        rc = w * (cov @ w)
        self.assertLess(float(rc.max() / rc.min()), 1.02)


class BlackLittermanTest(unittest.TestCase):
    def setUp(self):
        self.cfg = B.build(_fake_prices(), _fake_sources())

    def test_zero_views_restore_prior(self):
        out = B.solve_views(self.cfg, [0.0] * len(self.cfg["views"]))
        self.assertTrue(np.allclose(out["weights"], np.array(self.cfg["weight_rp"]), atol=1e-9))

    def test_equity_view_raises_equity_sleeve(self):
        base = np.array(self.cfg["weight_rp"])
        out = B.solve_views(self.cfg, [1.0, 0.0, 0.0, 0.0])
        w = out["weights"]
        self.assertGreater(w[0] + w[1], base[0] + base[1])
        self.assertLess(w[2], base[2])

    def test_pair_view_shifts_within_equity(self):
        out = B.solve_views(self.cfg, [0.0, 0.0, 0.0, 1.0])
        w = out["weights"]
        self.assertGreater(w[0], w[1])

    def test_weights_stay_feasible_and_sum_to_one(self):
        for tilts in ([1, 1, 1, 1], [-1, -1, -1, -1], [0.7, -0.4, 0.2, -0.9]):
            w = B.solve_views(self.cfg, tilts)["weights"]
            self.assertAlmostEqual(float(w.sum()), 1.0, places=8)
            self.assertTrue(np.all(w >= self.cfg["constraints"]["lo"] - 1e-6))
            self.assertTrue(np.all(w <= self.cfg["constraints"]["hi"] + 1e-6))

    def test_payload_shape(self):
        self.assertEqual(self.cfg["order"], B.ASSET_ORDER)
        self.assertEqual(len(self.cfg["P"]), 4)
        self.assertEqual(len(self.cfg["views"]), 4)
        self.assertEqual(len(self.cfg["cov"]), 4)
        self.assertEqual(len(self.cfg["assets"]), 4)
        for a in self.cfg["assets"]:
            self.assertAlmostEqual(sum(x["weight_rp"] for x in self.cfg["assets"]), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
