"""桌面启动器：复用已运行服务，否则无窗口启动 Hugo 并打开浏览器。"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:1313/"
WRITE_HEALTH = "http://127.0.0.1:1777/api/health"
HUGO_CANDIDATES = [
    Path.home() / "bin" / "hugo.exe",
    Path(r"C:\Program Files\Hugo\hugo.exe"),
]


def server_is_ready(timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def write_service_ready(timeout: float = 0.6) -> bool:
    try:
        with urllib.request.urlopen(WRITE_HEALTH, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def start_write_service() -> None:
    """写作台的本地保存服务，端口 1777；已经在跑就不重复起。"""
    if write_service_ready():
        return
    cache = ROOT / ".cache"
    cache.mkdir(parents=True, exist_ok=True)
    log = open(cache / "write-server.log", "a", encoding="utf-8")
    flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "write_server.py")],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=log,
        creationflags=flags,
        close_fds=True,
    )
    log.close()
    for _ in range(20):
        time.sleep(0.15)
        if write_service_ready():
            return


def find_hugo() -> Path | None:
    for candidate in HUGO_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def show_error(message: str) -> None:
    ctypes.windll.user32.MessageBoxW(0, message, "马科维兹的鸡蛋", 0x10)


def main() -> None:
    start_write_service()

    if server_is_ready():
        webbrowser.open(URL)
        return

    hugo = find_hugo()
    if hugo is None:
        show_error("未找到 Hugo，无法启动本地博客。")
        return

    cache = ROOT / ".cache"
    cache.mkdir(parents=True, exist_ok=True)
    out = open(cache / "hugo-launcher.out.log", "a", encoding="utf-8")
    err = open(cache / "hugo-launcher.err.log", "a", encoding="utf-8")
    flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    subprocess.Popen(
        [
            str(hugo), "server",
            "--source", str(ROOT),
            "--bind", "127.0.0.1",
            "--port", "1313",
            "--noHTTPCache",
        ],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=out,
        stderr=err,
        creationflags=flags,
        close_fds=True,
    )
    out.close()
    err.close()

    for _ in range(60):
        time.sleep(0.25)
        if server_is_ready():
            webbrowser.open(URL)
            return

    show_error("本地博客服务未能启动，请检查 Hugo 或查看 .cache/hugo-launcher.err.log。")


if __name__ == "__main__":
    main()
