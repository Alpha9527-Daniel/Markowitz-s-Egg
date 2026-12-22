"""个股搜索名单的紧凑索引：带市场后缀、去掉空项、字段瘦身。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators.stock_diagnosis import search_index


class SearchIndexTest(unittest.TestCase):
    def test_suffixes_and_shape(self):
        rows = search_index([
            {"code": "000001", "name": "平安银行"},
            {"code": "600519", "name": "贵州茅台"},
            {"code": "830799", "name": "艾融软件"},
            {"code": "430047", "name": "诺思兰德"},
            {"code": "bad", "name": "  "},
            {"code": "", "name": "空代码"},
        ])
        self.assertEqual(rows, [
            ["000001.SZ", "平安银行"],
            ["600519.SH", "贵州茅台"],
            ["830799.BJ", "艾融软件"],
            ["430047.BJ", "诺思兰德"],
            ["bad.SZ", ""],
        ])

    def test_committed_web_list_matches_source(self):
        import json
        root = Path(__file__).resolve().parents[1]
        src = json.loads((root / "data" / "stock-list.json").read_text(encoding="utf-8"))
        web = json.loads((root / "static" / "equity" / "diagnosis" / "data" / "stock-list.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(web, search_index(src))
        # 页面模板不再内联 option 名单
        tpl = (root / "layouts" / "equity" / "diagnosis" / "list.html").read_text(encoding="utf-8")
        self.assertNotIn("<datalist", tpl)


if __name__ == "__main__":
    unittest.main()
