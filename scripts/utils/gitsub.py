"""本机工具调用 git 的统一入口。

桌面快捷方式用 pythonw 启动服务时不挂控制台，子进程若不指定
CREATE_NO_WINDOW，git 可能被按 Ctrl+C 终止（返回码 0xC000013A，
且 stderr/stdout 都是空串），界面只会看到「RuntimeError: 」。这里统一：
  - Windows 下加 CREATE_NO_WINDOW，不再生成/继承控制台
  - stdin 接 DEVNULL，避免 git 等待终端输入
  - 关闭终端的交互提示（GIT_TERMINAL_PROMPT=0）与分页器
"""
from __future__ import annotations

import os
import subprocess


def _env() -> dict:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_PAGER"] = "cat"
    return env


def run_git(args: list[str], root: str, timeout: int = 60) -> subprocess.CompletedProcess:
    extra: dict = {}
    if os.name == "nt":
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        ["git", *args], cwd=str(root), capture_output=True, text=True,
        encoding="utf-8", errors="replace", shell=False, timeout=timeout,
        stdin=subprocess.DEVNULL, env=_env(), **extra,
    )


def describe_failure(result: subprocess.CompletedProcess, what: str) -> str:
    """把 git 的失败返回整理成能给人看的一句话；空输出时带上返回码。"""
    detail = (result.stderr or "").strip() or (result.stdout or "").strip()
    code = result.returncode
    if not detail:
        detail = f"git 没有输出错误信息（返回码 {code} / 0x{code & 0xFFFFFFFF:08X}）"
    return f"{what} 失败：{detail}"
