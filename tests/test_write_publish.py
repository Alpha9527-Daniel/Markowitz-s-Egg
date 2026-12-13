"""随想发布链路测试：只提交指定文件、无远端不假推送、有远端真推送。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import write_server as W


DOC = """---
title: "测试随想"
date: 2026-12-13T10:00:00+08:00
draft: false
type: "thought"
tags: []
summary: ""
---

正文第一段。
"""


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "content" / "thoughts").mkdir(parents=True)
        self.file = self.root / "content" / "thoughts" / "2026-12-13-test-note.md"
        self.file.write_text(DOC, encoding="utf-8")
        self._git("init", "-q")
        self._git("config", "user.name", "Test")
        self._git("config", "user.email", "test@example.com")
        # 无关文件：验证发布不会把它一起提交
        (self.root / "data").mkdir()
        (self.root / "data" / "bl-target.json").write_text('{"tilts":[0]}', encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-qm", "init")
        # 制造两处改动：随想 + 无关文件
        self.file.write_text(DOC + "\n新增一段。\n", encoding="utf-8")
        (self.root / "data" / "bl-target.json").write_text('{"tilts":[1]}', encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")

    def test_commit_message_rules(self):
        doc = {"title": "为什么我不预测点位", "slug": "x"}
        self.assertEqual(W.commit_message(doc), "随想：为什么我不预测点位")
        self.assertEqual(W.commit_message(doc, "  自定义说明  \n 第二行 "), "自定义说明 第二行")
        self.assertEqual(W.commit_message({"slug": "abc"}), "随想：abc")
        self.assertEqual(len(W.commit_message(doc, "字" * 500)), 200)

    def test_status_without_remote(self):
        st = W.publish_status(root=self.root)
        self.assertFalse(st["remote"])
        self.assertEqual(st["remotes"], [])
        self.assertTrue(st["branch"])
        self.assertEqual(st["pending"], 2)

    def test_publish_without_remote_commits_only_thought(self):
        res = W.publish_doc("test-note", root=self.root)
        self.assertTrue(res["ok"])
        self.assertTrue(res["committed"])
        self.assertFalse(res["pushed"])
        self.assertIn("尚未配置", res["note"])
        self.assertEqual(res["file"], "content/thoughts/2026-12-13-test-note.md")
        # 提交里只有随想，BL 目标仍是未提交状态
        shown = self._git("show", "--pretty=format:", "--name-only", "HEAD").stdout
        self.assertIn("content/thoughts/2026-12-13-test-note.md", shown)
        self.assertNotIn("bl-target.json", shown)
        status = self._git("status", "--porcelain").stdout
        self.assertIn("bl-target.json", status)
        # 无远端时不能报推送成功
        log = (self.root / ".cache" / "publish-log.jsonl").read_text(encoding="utf-8")
        self.assertIn('"pushed": false', log)

    def test_second_publish_is_noop(self):
        W.publish_doc("test-note", root=self.root)
        res = W.publish_doc("test-note", root=self.root)
        self.assertTrue(res["ok"])
        self.assertFalse(res["committed"])
        self.assertIn("没有新的改动", res["note"])
        self.assertEqual(self._git("rev-list", "--count", "HEAD").stdout.strip(), "2")

    def test_publish_with_remote_pushes(self):
        bare = self.root.parent / f"{self.root.name}-remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
        self._git("remote", "add", "origin", str(bare))
        res = W.publish_doc("test-note", "发一篇", root=self.root)
        self.assertTrue(res["pushed"])
        self.assertEqual(res["note"], "")
        self.assertEqual(self._git("show", "-s", "--format=%s", "HEAD").stdout.strip(), "发一篇")
        # 远端确实收到了这个 commit
        revs = subprocess.run(["git", "-C", str(bare), "rev-list", "--count", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(revs, "2")

    def test_bad_slug_rejected(self):
        for bad in ["", "../etc/passwd", "中文", "a b", "-x"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                W.publish_doc(bad, root=self.root)

    def test_missing_file_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            W.publish_doc("no-such-post", root=self.root)
        self.assertIn("先点", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
