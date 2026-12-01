"""统一 JSON 落盘工具的纯函数测试。"""
import json
import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pathlib import Path

import numpy as np

from utils.json_io import compact_numbers, dumps, write_json


class CompactNumbersTest(unittest.TestCase):
    def test_floats_are_rounded_and_non_finite_becomes_none(self):
        out = compact_numbers({
            "a": 1.23456789,
            "b": [float("nan"), float("inf"), -float("inf")],
            "c": True,
            "d": None,
            "e": 3,
            "f": "2026-11-30",
        })
        self.assertEqual(out["a"], 1.2346)
        self.assertEqual(out["b"], [None, None, None])
        self.assertIs(out["c"], True)
        self.assertIsNone(out["d"])
        self.assertEqual(out["e"], 3)
        self.assertEqual(out["f"], "2026-11-30")

    def test_numpy_scalars_are_native(self):
        out = compact_numbers({"x": np.float64(1.23456789), "y": np.int64(7)})
        self.assertEqual(out, {"x": 1.2346, "y": 7})
        self.assertIsInstance(out["x"], float)
        self.assertIsInstance(out["y"], int)

    def test_decimals_argument(self):
        self.assertEqual(compact_numbers(1.234567, decimals=2), 1.23)


class DumpsTest(unittest.TestCase):
    def test_compact_by_default(self):
        self.assertEqual(dumps({"x": 1.23456789, "y": [1, 2]}), '{"x":1.2346,"y":[1,2]}')

    def test_pretty_uses_indent(self):
        text = dumps({"x": 1}, pretty=True)
        self.assertIn("\n", text)
        self.assertEqual(json.loads(text), {"x": 1})

    def test_no_nan_literal(self):
        text = dumps({"x": float("nan")})
        self.assertNotIn("NaN", text)
        self.assertEqual(json.loads(text), {"x": None})


class WriteJsonTest(unittest.TestCase):
    def test_atomic_replace_and_no_part_leftover(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "nested" / "chart.json"
            payload = {"value": 1.23456789, "series": [1.0, None, 2.0]}
            returned = write_json(target, payload)

            self.assertEqual(returned, target)
            self.assertTrue(target.exists())
            self.assertFalse(Path(str(target) + ".part").exists())
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")),
                             {"value": 1.2346, "series": [1.0, None, 2.0]})
            # 紧凑输出：没有缩进空格
            self.assertNotIn("\n  ", target.read_text(encoding="utf-8"))

    def test_overwrite_keeps_valid_json(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "a.json"
            write_json(target, {"v": 1})
            write_json(target, {"v": 2, "long": 3.14159265})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")),
                             {"v": 2, "long": 3.1416})


if __name__ == "__main__":
    unittest.main()
