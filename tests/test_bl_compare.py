"""配置概览的对照回放：风险平价 vs BL 目标（同一面板、同一成本）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from generators import bl_compare
from generators.portfolio import run_target_comparison


def _fake_prices(days: int = 420, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-01", periods=days)
    vols = {"equity": 0.012, "growth": 0.02, "bond": 0.0015, "gold": 0.009}
    data = {}
    for k, v in vols.items():
        data[k] = 100 * np.cumprod(1 + rng.normal(0, v, days))
    return pd.DataFrame(data, index=idx)


def _fake_cfg() -> dict:
    assets = [
        {"key": "equity", "name": "沪深300ETF", "code": "510300", "asset_class": "权益",
         "color": "#d33a30", "vol": 0.18},
        {"key": "growth", "name": "科创50ETF", "code": "588000", "asset_class": "权益",
         "color": "#6f86d6", "vol": 0.45},
        {"key": "bond", "name": "5年期国债ETF", "code": "511010", "asset_class": "固收",
         "color": "#b8912f", "vol": 0.008},
        {"key": "gold", "name": "黄金ETF", "code": "518880", "asset_class": "商品",
         "color": "#f0d68e", "vol": 0.25},
    ]
    return {
        "as_of": "2026-12-18",
        "window": {"days": 500, "basis": "近 500 个交易日"},
        "order": [a["key"] for a in assets],
        "assets": assets,
        "corr": [[1.0, 0.8, 0.0, 0.4], [0.8, 1.0, 0.0, 0.3],
                 [0.0, 0.0, 1.0, 0.1], [0.4, 0.3, 0.1, 1.0]],
    }


class TargetComparisonTest(unittest.TestCase):
    def test_same_length_and_feasible(self):
        prices = _fake_prices()
        res = run_target_comparison(
            prices, {"equity": 0.25, "growth": 0.10, "bond": 0.55, "gold": 0.10},
            lookback=120, years=5, cost_bps=5.0,
        )
        self.assertEqual(len(res["risk_parity"]["nav"]), len(res["target"]["nav"]))
        self.assertEqual(set(res["metrics"]), {"risk_parity", "bl_target"})
        for key in ("annual_return", "volatility", "sharpe", "max_drawdown"):
            self.assertIn(key, res["metrics"]["risk_parity"])
            self.assertIn(key, res["metrics"]["bl_target"])
        self.assertAlmostEqual(float(res["target_weights"].sum()), 1.0, places=10)
        self.assertAlmostEqual(float(res["current_weights"].sum()), 1.0, places=8)

    def test_bad_target_raises(self):
        prices = _fake_prices()
        with self.assertRaises(ValueError):
            run_target_comparison(prices, {"equity": 0.0, "growth": 0.0, "bond": 0.0, "gold": 0.0})

    def test_start_date_sets_comparison_start(self):
        prices = _fake_prices(500)
        all_ret = prices.pct_change(fill_method=None).dropna()
        # 选一个非交易日（周末），起点应落在其后首个交易日
        start_ts = all_ret.index[200] + pd.Timedelta(days=2)
        expected_first = all_ret.index[int(all_ret.index.searchsorted(start_ts, side="left"))]
        res = run_target_comparison(
            prices, {"equity": 0.25, "growth": 0.10, "bond": 0.55, "gold": 0.10},
            start_date=start_ts.strftime("%Y-%m-%d"),
        )
        self.assertEqual(res["start_date"], expected_first)
        self.assertEqual(res["observations"], len(all_ret) - int(all_ret.index.searchsorted(start_ts, side="left")))
        self.assertEqual(len(res["target"]["returns"]), res["observations"])
        self.assertAlmostEqual(float(res["target"]["nav"].iloc[0]), 1.0, places=12)

    def test_start_date_too_late_raises(self):
        prices = _fake_prices(300)
        last_day = prices.index[-1].strftime("%Y-%m-%d")
        with self.assertRaises(ValueError):
            run_target_comparison(
                prices, {"equity": 0.25, "growth": 0.1, "bond": 0.55, "gold": 0.1},
                start_date=last_day,
            )


class BlComparePayloadTest(unittest.TestCase):
    def test_payload_and_write_strips_series(self):
        prices = _fake_prices(420)
        cfg = _fake_cfg()
        target = {"set_at": "2026-12-24", "as_of": "2026-12-18",
                  "weights": [0.25, 0.10, 0.55, 0.10], "tilts": [0.5, 0, 0, 0]}
        payload = bl_compare.build(prices, cfg, target)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["weights"]), 4)
        self.assertAlmostEqual(sum(w["bl_target"] for w in payload["weights"]), 100.0, delta=0.1)
        self.assertEqual({g["asset_class"] for g in payload["groups"]}, {"权益", "固收", "商品"})
        self.assertEqual(len(payload["sensitivity"]), 8)
        self.assertIn("_series", payload)
        with tempfile.TemporaryDirectory() as tmp:
            out = bl_compare.write_outputs(payload, Path(tmp))
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertNotIn("_series", saved)
            self.assertEqual(saved["target_set_at"], "2026-12-24")

    def test_since_set_short_sample_flags_insufficient(self):
        prices = _fake_prices(500)
        cfg = _fake_cfg()
        start_str = prices.index[-20].strftime("%Y-%m-%d")
        target = {"set_at": start_str, "effective_since": start_str,
                  "as_of": start_str, "weights": [0.25, 0.10, 0.55, 0.10], "tilts": [0.5, 0, 0, 0]}
        payload = bl_compare.build(prices, cfg, target, start_date=start_str)
        self.assertEqual(payload["start_mode"], "since_set")
        self.assertFalse(payload["sample_sufficient"])
        self.assertLess(payload["observations"], payload["min_annual_days"])
        self.assertEqual(payload["start_date"], start_str)
        # 累计收益字段仍在且为数值，供短样本卡片展示
        self.assertIsInstance(payload["metrics"]["bl_target"]["total_return"], (int, float))


if __name__ == "__main__":
    unittest.main()
