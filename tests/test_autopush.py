"""本机工具自动推送测试：只提交指定文件、无远端不假推送、有远端真推送。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from utils import autopush as A


class AutoPushTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "data").mkdir()
        (self.root / "data" / "bl-target.json").write_text('{"tilts":[0]}', encoding="utf-8")
        (self.root / "README.md").write_text("keep", encoding="utf-8")
        self._git("init", "-q")
        self._git("config", "user.name", "Test")
        self._git("config", "user.email", "test@example.com")
        self._git("add", "-A")
        self._git("commit", "-qm", "init")
        (self.root / "data" / "bl-target.json").write_text('{"tilts":[1]}', encoding="utf-8")
        (self.root / "README.md").write_text("changed", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")

    def test_no_remote_commits_only_named_file(self):
        res = A.commit_and_push(["data/bl-target.json"], "config: BL 目标", root=self.root)
        self.assertTrue(res["committed"])
        self.assertFalse(res["pushed"])
        self.assertFalse(res["remote"])
        self.assertIn("尚未配置", res["note"])
        shown = self._git("show", "--pretty=format:", "--name-only", "HEAD").stdout
        self.assertIn("bl-target.json", shown)
        self.assertNotIn("README.md", shown)
        self.assertIn("README.md", self._git("status", "--porcelain").stdout)

    def test_with_remote_pushes(self):
        bare = self.root.parent / f"{self.root.name}-remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
        self._git("remote", "add", "origin", str(bare))
        res = A.commit_and_push(["data/bl-target.json"], "config: BL 目标", root=self.root)
        self.assertTrue(res["pushed"])
        self.assertIn("已推送", res["note"])
        n = subprocess.run(["git", "-C", str(bare), "rev-list", "--count", "HEAD"],
                           capture_output=True, text=True).stdout.strip()
        self.assertEqual(n, "2")

    def test_no_change_is_noop(self):
        A.commit_and_push(["data/bl-target.json"], "first", root=self.root)
        res = A.commit_and_push(["data/bl-target.json"], "second", root=self.root)
        self.assertFalse(res["committed"])
        self.assertIn("没有变化", res["note"])
        self.assertEqual(self._git("rev-list", "--count", "HEAD").stdout.strip(), "2")

    def test_path_traversal_rejected(self):
        for bad in ["../secret", "/etc/passwd", "data/../../x"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                A.commit_and_push([bad], "x", root=self.root)


if __name__ == "__main__":
    unittest.main()
