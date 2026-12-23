"""P1 新增模块：信号快照/周度 diff、CMA 压力测试、方法与数据总页。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators.cma import build as build_cma
from generators.methodology import build as build_methodology
from generators.signals import build as build_signals


def _write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _sample_files(root: Path, inflation="70.8", stage="5"):
    _write(root / "cycle-matrix.json", {
        "date": "2026-12-22", "current_stage": stage, "current_phase": "滞胀期",
        "best_asset": "现金", "logic": "现金为王",
    })
    _write(root / "macro-indicators.json", {
        "as_of": "2026-12-22", "as_of_daily": "2026-12-22",
        "composite": {"growth": "36.7", "inflation": inflation, "quadrant": "滞胀",
                      "quadrant_asset": "现金与商品，权益杀估值"},
    })
    _write(root / "industrial.json", {
        "inventory": {"as_of": "2026-10"},
        "kitchin": {"phase": "被动补库", "note": "需求转弱", "position": {"zone": "主动补库"}},
    })
    _write(root / "money-credit.json", {
        "as_of": "2026-11",
        "quadrant": {"name": "紧货币紧信用", "asset": "现金", "note": "双紧"},
    })
    _write(root / "liquidity.json", {
        "as_of": "2026-12-21",
        "regime": {"name": "资金松 + 信用阔", "asset": "利差走阔", "tone": "warn",
                   "tight": "False", "wide": "True"},
    })


class SignalsTest(unittest.TestCase):
    def test_snapshot_agreement_and_idempotent_history(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _sample_files(root)
            hist = root / "signal-history.json"
            target = root / "signals.json"

            payload = build_signals(root, hist, target, today="2026-12-22")
            ag = payload["agreement"]
            self.assertEqual(ag["total"], 5)
            self.assertEqual(ag["majority"], "防守")
            self.assertEqual(ag["score"], 100)
            self.assertFalse(payload["weekly"]["available"])

            # 同一天重复生成：只覆盖当天，不重复追加
            build_signals(root, hist, target, today="2026-12-22")
            saved = json.loads(hist.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["snapshots"]), 1)

    def test_weekly_diff_detects_change(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _sample_files(root)
            hist = root / "signal-history.json"
            target = root / "signals.json"
            build_signals(root, hist, target, today="2026-12-14")
            # 把旧快照改成一个不同的读数（模拟 7 天前）
            saved = json.loads(hist.read_text(encoding="utf-8"))
            saved["snapshots"][0]["models"]["macro"] = "增长50 通胀20 复苏"
            saved["snapshots"][0]["sides"]["macro"] = "进攻"
            saved["snapshots"][0]["labels"]["macro"] = "复苏（增长 50 / 通胀 20 分位）"
            hist.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

            payload = build_signals(root, hist, target, today="2026-12-22")
            weekly = payload["weekly"]
            self.assertTrue(weekly["available"])
            self.assertEqual(weekly["from_date"], "2026-12-14")
            keys = [c["key"] for c in weekly["changes"]]
            self.assertIn("macro", keys)
            self.assertEqual(payload["monthly"]["month"], "2026-12")


class CmaTest(unittest.TestCase):
    def test_expected_return_and_scenarios(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "allocation.json", {
                "parameters": {"rf": 0.015},
                "weights": [
                    {"asset_class": "权益", "weight": 20.0},
                    {"asset_class": "固收", "weight": 60.0},
                    {"asset_class": "黄金", "weight": 10.0},
                    {"asset_class": "海外权益", "weight": 10.0},
                ],
            })
            _write(root / "bond.json", {"cn10y": {"value": 1.5}})
            _write(root / "bl-config.json", {"order": ["equity", "bond", "gold", "global"],
                                             "assets": [], "cov": []})
            market = {
                "order": ["equity", "bond", "gold", "global"],
                "names": {"equity": "沪深300ETF", "bond": "5年期国债ETF",
                          "gold": "黄金ETF", "global": "标普500ETF"},
                "vols": {"equity": 0.2, "bond": 0.01, "gold": 0.25, "global": 0.18},
                "cov": [[0.04, 0, 0, 0], [0, 0.0001, 0, 0], [0, 0, 0.0625, 0],
                        [0, 0, 0, 0.0324]],
            }
            payload = build_cma(root, root / "cma.json", market=market)
            rows = {r["key"]: r for r in payload["rows"]}
            self.assertAlmostEqual(rows["equity"]["expected_return"], 7.0, places=2)
            self.assertAlmostEqual(rows["bond"]["expected_return"], 1.5, places=2)
            self.assertAlmostEqual(rows["global"]["expected_return"], 6.0, places=2)
            p = payload["portfolio"]
            # 0.2*7 + 0.6*1.5 + 0.1*2.5 + 0.1*6 = 3.15
            self.assertAlmostEqual(p["expected_return"], 3.15, places=2)
            self.assertGreater(p["volatility"], 0)

            gfc = next(s for s in payload["scenarios"] if s["key"] == "gfc")
            # 0.2*-0.45 + 0.6*0.06 + 0.1*-0.15 + 0.1*-0.35 = -0.104
            self.assertAlmostEqual(gfc["impact_pct"], -10.4, places=1)


class MethodologyTest(unittest.TestCase):
    def test_sources_cutoff_and_changelog(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "freshness.json", {
                "checked_at": "2026-12-23", "ok_count": 1, "total": 1,
                "items": [{
                    "key": "bond", "label": "固收收益率", "as_of": "2026-12-22",
                    "observed": "2026-12-22", "age_days": 1, "threshold_days": 12,
                    "frequency": "日频", "status": "ok", "detail": "在容忍窗口内",
                }],
                "stale": [],
            })
            _write(root / "model-changelog.json", {
                "entries": [{"date": "2026-12-23", "module": "组合回测",
                             "version": "v2.1", "change": "rf=1.5%"}],
            })
            _write(root / "bond.json", {"as_of": "2026-12-22"})
            payload = build_methodology(root, root / "model-changelog.json",
                                        root / "methodology.json")
            self.assertEqual(len(payload["sources"]), 1)
            src = payload["sources"][0]
            self.assertEqual(src["key"], "bond")
            self.assertIn("中债", src["source"])
            cutoff = payload["cutoff"][0]
            self.assertEqual(cutoff["threshold_days"], 12)
            self.assertTrue(cutoff["deadline"])
            self.assertEqual(payload["changelog"][0]["version"], "v2.1")
            self.assertTrue(any(l["module"] == "固收收益率" for l in payload["limitations"]))


if __name__ == "__main__":
    unittest.main()
