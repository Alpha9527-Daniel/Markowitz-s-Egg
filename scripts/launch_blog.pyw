"""桌面启动器：一键拉起本机工具，复用已在跑的服务。

    launch_blog.pyw                 打开博客首页（原行为）
    launch_blog.pyw --tool bl       BL 观点调参台（8765）
    launch_blog.pyw --tool write    随想写作台（1777 + Hugo）
"""
from __future__ import annotations

import argparse
import ctypes
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from utils.site_url import local_url

ROOT = Path(__file__).resolve().parent.parent
# 本地地址跟着 hugo.toml 的 baseURL 路径走（hugo server 把站点挂在子路径下），
# 写死根路径会在改仓库名后让所有预览变成 404。
URL = local_url()
WRITE_URL = local_url("write/")
BL_URL = "http://127.0.0.1:8765/"
WRITE_HEALTH = "http://127.0.0.1:1777/api/health"
BL_HEALTH = "http://127.0.0.1:8765/api/config"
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


def bl_service_ready(timeout: float = 0.6) -> bool:
    try:
        with urllib.request.urlopen(BL_HEALTH, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def has_science_stack(exe: str) -> bool:
    try:
        return subprocess.run(
            [exe, "-c", "import numpy,pandas"], capture_output=True, timeout=10,
        ).returncode == 0
    except Exception:
        return False


def bl_python() -> str:
    """BL 要用 numpy/pandas；系统 pythonw 未必有，挑一个装齐的解释器。"""
    if has_science_stack(sys.executable):
        return sys.executable
    versions = Path.home() / ".workbuddy" / "binaries" / "python" / "versions"
    if versions.exists():
        for folder in sorted(versions.iterdir(), reverse=True):
            for name in ("pythonw.exe", "python.exe"):
                exe = folder / name
                if exe.exists() and has_science_stack(str(exe)):
                    return str(exe)
    return sys.executable


def start_detached(script: str, log_name: str, ready, tries: int = 20,
                   python: str | None = None) -> None:
    """无窗口拉起一个本机服务；已在跑就不重复起。"""
    if ready():
        return
    cache = ROOT / ".cache"
    cache.mkdir(parents=True, exist_ok=True)
    log = open(cache / log_name, "a", encoding="utf-8")
    flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    subprocess.Popen(
        [python or sys.executable, str(ROOT / "scripts" / script)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=log,
        creationflags=flags,
        close_fds=True,
    )
    log.close()
    for _ in range(tries):
        time.sleep(0.15)
        if ready():
            return


def start_write_service() -> None:
    """写作台的本地保存服务，端口 1777。"""
    start_detached("write_server.py", "write-server.log", write_service_ready)


def start_bl_service() -> bool:
    """BL 调参台，端口 8765。返回是否可用。"""
    start_detached("bl_studio.py", "bl-studio.log", bl_service_ready,
                   python=bl_python())
    return bl_service_ready()


def find_hugo() -> Path | None:
    for candidate in HUGO_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def show_error(message: str) -> None:
    ctypes.windll.user32.MessageBoxW(0, message, "马科维兹的鸡蛋", 0x10)


def port_listening(port: int = 1313) -> bool:
    """1313 端口是否已有进程在听（不必知道是谁）。"""
    try:
        with socket.socket() as s:
            s.settimeout(0.3)
            return s.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        return False


def ensure_hugo() -> bool:
    """复用已运行的 Hugo server；端口空着才无窗口拉起，避免重复抢 1313。"""
    if server_is_ready():
        return True

    # 端口已被占用却打不开预览地址：可能是 Hugo 还在构建，也可能地址路径不对。
    # 这时绝不再拉一个进程，否则只会得到 bind 报错并覆盖掉真正的症状。
    if not port_listening():
        hugo = find_hugo()
        if hugo is None:
            show_error("未找到 Hugo，无法启动本地博客。")
            return False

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
            return True

    msg = "本地博客服务未能启动，请检查 Hugo 或查看 .cache/hugo-launcher.err.log。"
    if port_listening():
        msg = ("1313 端口有服务在跑，但预览地址打不开。\n"
               "多半是 hugo.toml 的 baseURL 与本地地址不一致，或旧 Hugo 进程卡住了。\n"
               f"可直接试着打开：{URL}\n"
               "详情见 .cache/hugo-launcher.err.log。")
    show_error(msg)
    return False


def main() -> None:
    ap = argparse.ArgumentParser(description="马科维兹的鸡蛋 · 桌面启动器")
    ap.add_argument("--tool", choices=["home", "bl", "write"], default="home",
                    help="home=博客首页，bl=BL 观点调参台，write=随想写作台")
    args = ap.parse_args()

    if args.tool == "bl":
        if start_bl_service():
            webbrowser.open(BL_URL)
        else:
            show_error("BL 调参台未能启动。\n请查看 .cache/bl-studio.log；"
                       "若提示缺少 numpy/pandas，运行 pip install -r requirements.txt；"
                       "若提示缺少 data/bl-config.json，先运行 python scripts/update.py --bl。")
        return

    start_write_service()
    if ensure_hugo():
        webbrowser.open(WRITE_URL if args.tool == "write" else URL)


if __name__ == "__main__":
    main()
