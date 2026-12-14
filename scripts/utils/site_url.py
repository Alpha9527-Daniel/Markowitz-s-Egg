"""本地预览地址的唯一来源：跟着 hugo.toml 的 baseURL 路径走。

hugo server 会把整个站点挂在 baseURL 的 path 之下（例如 /Markowitz-s-Egg/），
所以本地所有指向 1313 端口的 URL 都必须带这个前缀，否则一律 404。
改仓库名或自定义域名时，只需改 hugo.toml，桌面工具的地址会一起跟着变。
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
LOCAL_ORIGIN = "http://127.0.0.1:1313"
_CONFIG = ROOT / "hugo.toml"


def site_prefix() -> str:
    """返回 baseURL 的路径部分，保证首尾都有斜杠；读不到时回退到根路径。"""
    try:
        text = _CONFIG.read_bytes().decode("utf-8")
    except OSError:
        return "/"
    m = re.search(r"^\s*baseURL\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    if not m:
        return "/"
    path = urlparse(m.group(1).strip()).path or "/"
    return path if path.endswith("/") else path + "/"


def local_url(path: str = "") -> str:
    """本地站点 URL；path 带不带前导斜杠都行。"""
    return LOCAL_ORIGIN + site_prefix() + path.lstrip("/")
