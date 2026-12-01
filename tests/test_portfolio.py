"""回测核心纯函数：权重投影、风险平价、EWMA 协方差与绩效指标。"""
import math
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import numpy as np
import pandas as pd

from generators.portfolio import (
    _normalize_with_bounds,
    ewma_covariance,
    performance_metrics,
    risk_contributions,
    risk_parity_weights,
)


class NormalizeWithBoundsTest(unittest.TestCase):
    def test_sums_to_one_and_respects_bounds(self):
        w = _normalize_with_bounds(np.array([0.8, 0.1, 0.1]), 0.05, 0.70)
        self.assertAlmostEqual(float(w.sum()), 1.0, places=10)
        self.assertTrue((w >= 0.05 - 1e-9).all())
        self.assertTrue((w <= 0.70 + 1e-9).all())

    def test_projection_does_not_simply_clip_and_renormalize(self):
        # 简单 clip + /sum 会把 0.8 拉回 0.615 而破坏上限语义；
        # 这里验证投影后仍严格落在上限内且满仓。
        w = _normalize_with_bounds(np.array([0.9, 0.05, 0.05]), 0.05, 0.60)
        self.assertAlmostEqual(float(w.sum()), 1.0, places=10)
        self.assertLessEqual(float(w.max()), 0.60 + 1e-9)

    def test_incompatible_bounds_raise(self):
        with self.assertRaises(ValueError):
            _normalize_with_bounds(np.array([0.2, 0.2, 0.2]), 0.10, 0.20)


class RiskParityTest(unittest.TestCase):
    def test_diagonal_covariance_gives_inverse_volatility_weights(self):
        cov = pd.DataFrame(
            np.diag([0.04, 0.01]), index=["equity", "bond"], columns=["equity", "bond"]
        )
        w = risk_parity_weights(cov)
        self.assertAlmostEqual(float(w.sum()), 1.0, places=8)
        self.assertAlmostEqual(float(w["equity"]), 1.0 / 3.0, delta=0.02)
        self.assertAlmostEqual(float(w["bond"]), 2.0 / 3.0, delta=0.02)
        self.assertTrue((w >= 0.05 - 1e-9).all())
        self.assertTrue((w <= 0.70 + 1e-9).all())

    def test_equal_covariance_gives_equal_weights(self):
        cov = pd.DataFrame(np.eye(3) * 0.02,
                           index=list("abc"), columns=list("abc"))
        w = risk_parity_weights(cov)
        np.testing.assert_allclose(w.to_numpy(), np.repeat(1 / 3, 3), atol=1e-6)

    def test_invalid_covariance_raises(self):
        with self.assertRaises(ValueError):
            risk_parity_weights(pd.DataFrame([[0.01]]))
        with self.assertRaises(ValueError):
            risk_parity_weights(pd.DataFrame([[0.01, np.nan], [np.nan, 0.01]]))


class EwmaCovarianceTest(unittest.TestCase):
    def test_constant_returns_recover_variance(self):
        df = pd.DataFrame({"a": [0.01] * 80, "b": [-0.005] * 80})
        cov = ewma_covariance(df, lam=0.94, min_periods=60)
        self.assertEqual(list(cov.index), ["a", "b"])
        self.assertEqual(list(cov.columns), ["a", "b"])
        self.assertAlmostEqual(float(cov.loc["a", "a"]), 0.0001, places=10)
        self.assertAlmostEqual(float(cov.loc["a", "b"]), -0.00005, places=10)
        np.testing.assert_allclose(cov.to_numpy(), cov.to_numpy().T, atol=1e-15)

    def test_recent_observation_has_more_weight(self):
        # 早期平静、末期放大的序列，EWMA 方差应高于等权样本方差
        values = [0.001] * 100 + [0.05] * 5
        df = pd.DataFrame({"a": values, "b": values})
        cov_ewma = ewma_covariance(df, lam=0.90, min_periods=60)
        self.assertGreater(float(cov_ewma.loc["a", "a"]), np.var(np.array(values), ddof=1))

    def test_validation(self):
        df = pd.DataFrame({"a": [0.01] * 80, "b": [0.01] * 80})
        for lam in (0.0, 1.0, -0.5):
            with self.assertRaises(ValueError):
                ewma_covariance(df, lam=lam)
        with self.assertRaises(ValueError):
            ewma_covariance(df[["a"]])
        with self.assertRaises(ValueError):
            ewma_covariance(df.head(10), min_periods=60)


class PerformanceMetricsTest(unittest.TestCase):
    def test_constant_positive_returns(self):
        r = pd.Series([0.001] * 252)
        m = performance_metrics(r)
        self.assertGreater(m["total_return"], 0)
        self.assertGreater(m["annual_return"], 0)
        self.assertAlmostEqual(m["volatility"], 0.0, places=12)
        self.assertIsNone(m["sharpe"])  # 零波动时夏普不定义
        self.assertAlmostEqual(m["max_drawdown"], 0.0, places=12)

    def test_drawdown_is_negative_and_measured(self):
        r = pd.Series([0.01, 0.01, -0.5, 0.01] * 63)
        m = performance_metrics(r)
        self.assertLess(m["max_drawdown"], -0.4)
        self.assertLessEqual(m["max_drawdown"], 0.0)
        self.assertGreater(m["volatility"], 0)

    def test_too_short_raises(self):
        with self.assertRaises(ValueError):
            performance_metrics(pd.Series([0.01]))

    def test_risk_contributions_sum_to_one(self):
        cov = pd.DataFrame(np.diag([0.04, 0.01]),
                           index=["equity", "bond"], columns=["equity", "bond"])
        w = pd.Series({"equity": 0.5, "bond": 0.5})
        rc = risk_contributions(w, cov)
        self.assertAlmostEqual(float(rc.sum()), 1.0, places=10)
        self.assertGreater(float(rc["equity"]), float(rc["bond"]))


if __name__ == "__main__":
    unittest.main()
