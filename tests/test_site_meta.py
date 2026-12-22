"""栏目元数据单一来源：data/site.json 与模板、脚本配置、巡检、CMS 保持一致。"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import config


class SiteMetaTest(unittest.TestCase):
    def setUp(self):
        self.site = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))

    def test_sections_loaded_by_config(self):
        expected = {
            s["slug"]: {
                "name": s["name"],
                "subs": {sub["slug"]: sub["name"] for sub in s["subs"]},
            }
            for s in self.site["sections"]
        }
        self.assertEqual(config.SECTIONS, expected)

    def test_every_section_and_sub_has_content(self):
        for sec in self.site["sections"]:
            self.assertTrue((ROOT / "content" / sec["slug"]).is_dir(), sec["slug"])
            for sub in sec["subs"]:
                path = ROOT / "content" / sec["slug"] / sub["slug"]
                self.assertTrue(path.is_dir(), f"{sec['slug']}/{sub['slug']}")

    def test_templates_use_site_data_not_params(self):
        hugo = (ROOT / "hugo.toml").read_text(encoding="utf-8")
        self.assertNotIn("[[params.sections]]", hugo)
        for rel in ("layouts/index.html", "layouts/partials/nav.html",
                    "layouts/partials/footer.html", "layouts/partials/section-tabs.html"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn('(index hugo.Data "site").sections', text, rel)
            self.assertNotIn("Params.sections", text, rel)

    def test_cms_repo_matches_baseurl(self):
        hugo = (ROOT / "hugo.toml").read_text(encoding="utf-8")
        base = re.search(r"baseURL\s*=\s*['\"]([^'\"]+)['\"]", hugo).group(1)
        slug = base.rstrip("/").rsplit("/", 1)[-1]
        cms = (ROOT / "static" / "admin" / "config.yml").read_text(encoding="utf-8")
        repo = re.search(r"^\s*repo:\s*(\S+)", cms, re.M).group(1).strip("'\"")
        self.assertEqual(repo.lower().rsplit("/", 1)[-1], slug.lower())
        self.assertTrue(slug == "Markowitz-s-Egg")

    def test_audit_paths_include_standalone_pages(self):
        audit = (ROOT / "scripts" / "audit.mjs").read_text(encoding="utf-8")
        self.assertIn("data/site.json", audit)
        self.assertIn("auditExtraPaths", audit)
        extras = set(self.site["auditExtraPaths"])
        for required in ("/about/", "/tags/", "/equity/indices/"):
            self.assertIn(required, extras)


if __name__ == "__main__":
    unittest.main()
