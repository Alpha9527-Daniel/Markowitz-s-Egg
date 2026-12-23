#!/usr/bin/env python3
"""本机工具保存/发布后自动提交并推送指定文件。

只 git add 传入的路径，不碰工作区里的其他改动；没有 remote 时明确告知，
绝不把「已提交本地」说成「已发布」。两条工具链共用这一份实现：
  - BL 调参台：data/bl-target.json
  - 随想写作台：content/thoughts/<file>.md（后者有自己的 commit 逻辑，
    但同样依赖 remote 判断与推送，见 write_server.publish_doc）
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from utils.gitsub import describe_failure, run_git

ROOT = Path(__file__).resolve().parents[2]


def git(*args: str, root: Path = ROOT) -> subprocess.CompletedProcess:
    # 走统一的子进程入口：无控制台启动 + stdin 关闭，避免 git 被 Ctrl+C 静默中止
    return run_git(list(args), str(root))


def remotes(root: Path = ROOT) -> list[str]:
    r = git("remote", root=root)
    return [x.strip() for x in r.stdout.splitlines() if x.strip()] if r.returncode == 0 else []


def branch(root: Path = ROOT) -> str:
    r = git("rev-parse", "--abbrev-ref", "HEAD", root=root)
    return r.stdout.strip() if r.returncode == 0 else ""


def commit_and_push(rel_paths: list[str], message: str,
                    root: Path = ROOT) -> dict:
    """提交指定文件；有 origin 就 push。返回结果给界面显示。"""
    if not rel_paths:
        raise ValueError("没有要提交的文件")
    # 路径白名单：只允许仓库内的相对路径，杜绝 ../ 与绝对路径
    safe = []
    for p in rel_paths:
        q = Path(p)
        # Path.is_absolute() 在 Windows 上认不出 "/etc" 这种 POSIX 绝对路径
        if (q.is_absolute() or p.startswith(("/", "\\")) or ".." in q.parts
                or (len(p) >= 2 and p[1] == ":") or not p.strip()):
            raise ValueError(f"非法路径：{p}")
        safe.append(str(q))

    rs = remotes(root=root)
    br = branch(root=root)

    added = git("add", "--", *safe, root=root)
    if added.returncode != 0:
        raise RuntimeError(describe_failure(added, "git add"))

    diff = git("diff", "--cached", "--quiet", "--", *safe, root=root)
    if diff.returncode == 0:
        return {"committed": False, "pushed": False, "remote": bool(rs),
                "note": "内容没有变化，无需提交"}

    c = git("commit", "-m", message, root=root)
    if c.returncode != 0:
        detail = c.stderr.strip() or c.stdout.strip()
        if "Author identity unknown" in detail or "unable to auto-detect" in detail:
            detail += "；请先配置 git user.name 与 user.email"
            raise RuntimeError(f"git commit 失败：{detail}")
        raise RuntimeError(describe_failure(c, "git commit"))

    head = git("rev-parse", "--short", "HEAD", root=root)
    sha = head.stdout.strip() if head.returncode == 0 else ""
    out: dict = {"committed": True, "pushed": False, "remote": bool(rs),
                 "sha": sha, "branch": br}

    if not rs:
        out["note"] = "已提交到本地。仓库尚未配置 GitHub 远端，无法推送上线。"
        return out

    origin = "origin" if "origin" in rs else rs[0]
    target = br or "HEAD"
    p = git("push", origin, f"HEAD:refs/heads/{target}", root=root)
    if p.returncode == 0:
        out["pushed"] = True
        out["note"] = f"已推送到 {origin}/{target}，流水线将自动刷新博客。"
    else:
        out["note"] = ("已提交到本地，推送失败：" +
                       describe_failure(p, "git push")[:300])
    return out
