"""年龄金字塔不能因为 WDI 单点失败而消失。

背景：CI 每次全新 checkout 没有 .cache，WDI 的 34 个年龄组接口任一失败、或各组
最新年份对不齐，都会让 pyramid 变成空 dict，页面上「性别结构」整段（男女年龄
金字塔）随之消失。修复：版本库内放种子快照，缓存缺失时用它初始化；抓取后
pyramid 为空则回退种子/旧缓存，绝不写空。
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "fetchers"))
import population_data as P  # noqa: E402


class PopulationAgeSeedTest(unittest.TestCase):
    def test_seed_exists_and_complete(self):
        seed = P._load_seed()
        self.assertIsInstance(seed, dict, "版本库内应有年龄结构种子")
        self.assertTrue(seed.get("pyramid"), "种子须含金字塔数据")
        years = list(seed["pyramid"])
        self.assertIn("2025", years)
        self.assertEqual(len(seed["pyramid"]["2025"]), 17, "种子应有 17 个年龄组")

    def test_empty_cache_falls_back_to_seed(self):
        """模拟 CI 全新 checkout：无缓存、离线，应从种子恢复 pyramid。"""
        with tempfile.TemporaryDirectory() as td:
            out = P.fetch_age(Path(td), use_cache=True, offline=True)
        years = list(out.get("pyramid", {}))
        self.assertTrue(years, "空缓存时必须从种子恢复 pyramid")
        self.assertEqual(len(out["pyramid"][years[0]]), 17)

    def test_age_series_fail_with_bands_ok_keeps_pyramid(self):
        """34 个年龄组挂掉、但 band 抓到时，旧代码会写空 pyramid 冲掉图。"""
        def fake_series(sid, start=2000):
            if ".MA" in sid or ".FE" in sid:
                raise RuntimeError("WDI timeout")
            return {2025: 1.4e9, 2015: 1.3e9}

        with tempfile.TemporaryDirectory() as td:
            with patch.object(P, "_series", side_effect=fake_series):
                out = P.fetch_age(Path(td), use_cache=True, offline=False)
        self.assertTrue(out.get("pyramid"), "年龄组抓取失败时不能返回空 pyramid")
        self.assertTrue(out.get("bands"), "band 数据仍应保留")

    def test_corrupt_cache_falls_back_to_seed(self):
        """缓存文件损坏时也要能回退到种子，而不是抛异常。"""
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td) / "china_population_age.json"
            cache.write_text("{broken json", encoding="utf-8")
            out = P.fetch_age(Path(td), use_cache=True, offline=True)
        self.assertTrue(out.get("pyramid"), "缓存损坏时应回退种子")


if __name__ == "__main__":
    unittest.main()
