"""货币-信用模型的纯函数：信用脉冲与分位。"""
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import numpy as np
import pandas as pd

from generators.money_credit import _pct_rank, credit_impulse


def _monthly(values):
    return pd.Series(
        np.asarray(values, dtype=float),
        index=pd.period_range("2023-01", periods=len(values), freq="M"),
    )


class CreditImpulseTest(unittest.TestCase):
    def test_constant_loans_give_zero_impulse(self):
        impulse = credit_impulse(_monthly([100.0] * 36))
        self.assertEqual(len(impulse), 13)  # 12 月滚动 + 12 月同比
        np.testing.assert_allclose(impulse.to_numpy(), 0.0, atol=1e-9)

    def test_growing_loans_give_positive_impulse(self):
        impulse = credit_impulse(_monthly(np.arange(1, 37, dtype=float)))
        self.assertGreater(float(impulse.iloc[-1]), 0)
        self.assertFalse(impulse.isna().any())

    def test_shrinking_loans_give_negative_impulse(self):
        impulse = credit_impulse(_monthly(np.arange(36, 0, -1, dtype=float)))
        self.assertLess(float(impulse.iloc[-1]), 0)

    def test_nan_months_are_dropped_before_rolling(self):
        values = [100.0] * 36
        values[5] = np.nan
        impulse = credit_impulse(_monthly(values))
        self.assertFalse(impulse.isna().any())
        self.assertEqual(len(impulse), 12)  # 少一个月有效观测


class PctRankTest(unittest.TestCase):
    def test_maximum_is_100th_percentile(self):
        s = pd.Series(np.arange(30, dtype=float))
        self.assertEqual(_pct_rank(s, window=60), 100.0)

    def test_short_series_returns_none(self):
        self.assertIsNone(_pct_rank(pd.Series([1.0, 2.0, 3.0]), window=60))

    def test_middle_value_is_around_50(self):
        s = pd.Series(np.arange(60, dtype=float))
        s.iloc[-1] = 28.5  # 恰好 30/60 个观测不高于它（含自身）
        self.assertAlmostEqual(_pct_rank(s, window=60), 50.0, places=1)


if __name__ == "__main__":
    unittest.main()
