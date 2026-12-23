"""本机工具 git 子进程封装与调参台备注清理测试。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from utils.gitsub import describe_failure, run_git

import bl_studio as S


class GitSubTest(unittest.TestCase):
    def test_run_git_in_temp_repo(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q"], cwd=d, check=True)
            r = run_git(["rev-parse", "--is-inside-work-tree"], d)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout.strip(), "true")

    def test_empty_output_failure_mentions_status_code(self):
        r = subprocess.CompletedProcess(["git", "commit"], 3221225786, "", "")
        msg = describe_failure(r, "git commit")
        self.assertIn("git commit 失败", msg)
        # 0xC000013A：被中止时两大输出都是空的，必须把返回码带出来
        self.assertIn("C000013A", msg)

    def test_stderr_preferred(self):
        r = subprocess.CompletedProcess(["git", "push"], 1, "out", "err detail")
        msg = describe_failure(r, "git push")
        self.assertIn("err detail", msg)
        self.assertNotIn("out", msg)


class NoteCleanTest(unittest.TestCase):
    def test_seed_note_dropped(self):
        self.assertEqual(S.clean_note("初始种子：尚未在本机调参台设定观点"), "")
        self.assertEqual(S.clean_note("  初始种子  "), "")

    def test_real_note_kept(self):
        self.assertEqual(S.clean_note("  降低权益波动敞口  "), "降低权益波动敞口")
        self.assertEqual(S.clean_note(""), "")
        self.assertEqual(S.clean_note(None), "")


if __name__ == "__main__":
    unittest.main()
