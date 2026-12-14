"""本地站点地址必须跟着 hugo.toml 的 baseURL 路径走。

背景：GitHub Pages 仓库名不是 username.github.io，baseURL 带 /Markowitz-s-Egg/，
hugo server 会把站点挂在这个子路径下；桌面启动器曾写死根路径，导致预览 404、
误判服务未启动、反复抢 1313 端口。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from utils import site_url  # noqa: E402


class SiteUrlTest(unittest.TestCase):
    def _prefix(self, text):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "hugo.toml"
            cfg.write_text(text, encoding="utf-8")
            with patch.object(site_url, "_CONFIG", cfg):
                return site_url.site_prefix(), site_url.local_url("write/")

    def test_real_config_has_repo_prefix(self):
        p = site_url.site_prefix()
        self.assertEqual(p, "/Markowitz-s-Egg/")
        self.assertEqual(site_url.local_url(), "http://127.0.0.1:1313/Markowitz-s-Egg/")
        self.assertEqual(site_url.local_url("write/"),
                         "http://127.0.0.1:1313/Markowitz-s-Egg/write/")

    def test_leading_slash_optional(self):
        self.assertEqual(site_url.local_url("write/"), site_url.local_url("/write/"))

    def test_project_path(self):
        p, u = self._prefix("baseURL = 'https://example.github.io/my-blog/'\n")
        self.assertEqual(p, "/my-blog/")
        self.assertEqual(u, "http://127.0.0.1:1313/my-blog/write/")

    def test_path_without_trailing_slash(self):
        p, _ = self._prefix('baseURL = "https://example.github.io/my-blog"\n')
        self.assertEqual(p, "/my-blog/")

    def test_root_baseurl(self):
        p, u = self._prefix("baseURL = 'https://example.github.io/'\n")
        self.assertEqual(p, "/")
        self.assertEqual(u, "http://127.0.0.1:1313/write/")

    def test_double_quotes_and_indent(self):
        p, _ = self._prefix('  baseURL = "https://x.io/a/b/"  # comment\n')
        self.assertEqual(p, "/a/b/")

    def test_missing_config_falls_back_to_root(self):
        with patch.object(site_url, "_CONFIG", Path("/definitely/not/here/hugo.toml")):
            self.assertEqual(site_url.site_prefix(), "/")

    def test_no_baseurl_falls_back_to_root(self):
        p, _ = self._prefix("title = 'x'\nlocale = 'zh-CN'\n")
        self.assertEqual(p, "/")


if __name__ == "__main__":
    unittest.main()
