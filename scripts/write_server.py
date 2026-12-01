#!/usr/bin/env python3
"""
随想写作服务：给 /write/ 写作台提供本地读写接口。

只用标准库，绑定 127.0.0.1，不给局域网开。前台（Hugo 静态页）通过 fetch 调它：
  GET    /api/health              服务是否在线
  GET    /api/thoughts            列出全部随想（标题、日期、标签、草稿）
  GET    /api/thoughts/<slug>     读一篇（含正文）
  POST   /api/thoughts            新建或更新（JSON: title/date/slug/tags/summary/draft/body）
  DELETE /api/thoughts/<slug>     移到 .cache/trash/，不真删

用法：
    python scripts/write_server.py            # 前台常驻
    python scripts/write_server.py --open      # 顺手打开写作台
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
THOUGHTS = ROOT / "content" / "thoughts"
TRASH = ROOT / ".cache" / "trash"
HOST = "127.0.0.1"
PORT = 1777
SITE = "http://127.0.0.1:1313/write/"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
WRITE_LOCK = threading.Lock()


# ---------------------------------------------------------------- front matter

def _unquote(v: str) -> str:
    """去掉 YAML 引号；JSON 字符串用 json.loads 解，失败就原样返回。"""
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        inner = v[1:-1]
        try:
            return json.loads(v) if v[0] == '"' else inner
        except Exception:
            return inner
    return v


def parse_doc(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    meta: dict = {}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("\n---", 1)
        head = parts[0].lstrip("-").strip("\n")
        rest = parts[1] if len(parts) > 1 else ""
        body = rest.split("\n", 1)[1] if "\n" in rest else ""
        lines = head.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            if ":" in line and not line.startswith((" ", "\t", "-")):
                key, val = line.split(":", 1)
                key, val = key.strip(), val.strip()
                if key == "tags":
                    tags: list[str] = []
                    if val.startswith("["):
                        tags = [_unquote(t) for t in val.strip("[]").split(",") if t.strip()]
                    else:
                        j = i + 1
                        while j < len(lines) and (lines[j].startswith("  -") or lines[j].startswith("- ")):
                            tags.append(_unquote(lines[j].split("-", 1)[1]))
                            j += 1
                        i = j - 1
                    meta[key] = tags
                else:
                    meta[key] = _unquote(val)
            i += 1

    stem = path.stem
    m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)$", stem)
    slug = m.group(2) if m else stem
    date = meta.get("date", m.group(1) if m else "")[:10]
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in re.split(r"[,，]", tags) if t.strip()]

    return {
        "slug": slug,
        "file": path.name,
        "title": meta.get("title", slug),
        "date": date,
        "tags": tags,
        "summary": meta.get("summary", ""),
        "draft": str(meta.get("draft", "false")).lower() == "true",
        "body": body.lstrip("\n"),
        "mtime": int(path.stat().st_mtime),
    }


def render_doc(doc: dict) -> str:
    title = doc.get("title", "").strip()
    if not title:
        raise ValueError("标题不能为空")
    date = doc.get("date") or datetime.now().strftime("%Y-%m-%d")
    # tags 允许传列表，也允许传逗号串（写作台早先版本传的就是字符串，
    # 直接当列表遍历会把 "t, e, s, t" 拆成一个个字符写进 front matter）
    raw_tags = doc.get("tags") or []
    if isinstance(raw_tags, str):
        raw_tags = re.split(r"[,，]", raw_tags)
    tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    summary = (doc.get("summary") or "").strip()
    draft = bool(doc.get("draft"))

    # 已有完整时间戳的保留时分秒，否则用当前时间补齐
    stamp = date.split("T", 1)[1] if "T" in date else f"{datetime.now():%H:%M:%S}"
    date = date[:10]

    front = ["---", f'title: {json.dumps(title, ensure_ascii=False)}',
             f"date: {date}T{stamp}+08:00",
             f"draft: {'true' if draft else 'false'}",
             'type: "thought"']
    if tags:
        front.append("tags:")
        front.extend(f"  - {json.dumps(t, ensure_ascii=False)}" for t in tags)
    else:
        front.append("tags: []")
    front.append(f"summary: {json.dumps(summary, ensure_ascii=False)}")
    front.append("---")
    body = (doc.get("body") or "").strip("\n")
    return "\n".join(front) + "\n\n" + body + "\n"


def find_by_slug(slug: str) -> Path | None:
    for p in THOUGHTS.glob(f"*-{slug}.md"):
        return p
    return None


def list_docs() -> list[dict]:
    if not THOUGHTS.exists():
        return []
    out = []
    for p in THOUGHTS.glob("*.md"):
        if p.name.startswith("_"):
            continue
        try:
            d = parse_doc(p)
        except Exception:
            continue
        out.append({k: d[k] for k in ("slug", "title", "date", "tags", "summary", "draft", "mtime")})
    out.sort(key=lambda d: (d["date"], d["mtime"]), reverse=True)
    return out


# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = "EggWrite/1.0"

    def log_message(self, fmt, *args):  # 安静一点
        if "/api/health" not in (args[0] if args else ""):
            print(f"  {self.address_string()} {fmt % args}")

    # -- helpers

    def _cors(self) -> None:
        origin = self.headers.get("Origin", "")
        if origin.startswith(("http://127.0.0.1", "http://localhost")):
            self.send_header("Access-Control-Allow-Origin", origin)
        else:
            self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:1313")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Vary", "Origin")

    def _json(self, code: int, payload) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    # -- routes

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/health":
            self._json(200, {"ok": True, "dir": str(THOUGHTS), "port": PORT})
            return
        if path == "/api/thoughts":
            self._json(200, {"items": list_docs()})
            return
        m = re.match(r"^/api/thoughts/([a-z0-9-]+)$", path)
        if m:
            p = find_by_slug(m.group(1))
            if not p:
                self._json(404, {"error": "没有这篇"})
                return
            self._json(200, parse_doc(p))
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        if path != "/api/thoughts":
            self._json(404, {"error": "not found"})
            return
        try:
            doc = self._body()
            title = (doc.get("title") or "").strip()
            slug = (doc.get("slug") or "").strip().lower()
            if not slug:
                slug = "note-" + datetime.now().strftime("%Y%m%d-%H%M")
            slug = re.sub(r"[^a-z0-9-]+", "-", slug).strip("-")[:80] or (
                "note-" + datetime.now().strftime("%Y%m%d-%H%M"))
            if not SLUG_RE.match(slug):
                self._json(400, {"error": "文件名只能用英文小写、数字和连字符"})
                return
            if not title:
                self._json(400, {"error": "标题不能为空"})
                return

            date = (doc.get("date") or datetime.now().strftime("%Y-%m-%d"))[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
                self._json(400, {"error": "日期格式应为 YYYY-MM-DD"})
                return

            doc.update(slug=slug, date=date)
            text = render_doc(doc)

            with WRITE_LOCK:
                THOUGHTS.mkdir(parents=True, exist_ok=True)
                existing = find_by_slug(slug)
                target = THOUGHTS / f"{date}-{slug}.md"
                if existing and existing != target:
                    if target.exists():
                        self._json(409, {"error": "同一天已有同名文件"})
                        return
                    existing.rename(target)
                tmp = target.with_suffix(".md.tmp")
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(target)

            self._json(200, {"ok": True, "slug": slug, "file": str(target),
                             "rel": f"content/thoughts/{target.name}",
                             "url": f"http://127.0.0.1:1313/thoughts/{slug}/"})
        except ValueError as e:
            self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_DELETE(self):
        path = unquote(urlparse(self.path).path)
        m = re.match(r"^/api/thoughts/([a-z0-9-]+)$", path)
        if not m:
            self._json(404, {"error": "not found"})
            return
        p = find_by_slug(m.group(1))
        if not p:
            self._json(404, {"error": "没有这篇"})
            return
        TRASH.mkdir(parents=True, exist_ok=True)
        dest = TRASH / f"{datetime.now():%Y%m%d-%H%M%S}-{p.name}"
        shutil.move(str(p), str(dest))
        self._json(200, {"ok": True, "moved_to": str(dest)})


def main() -> None:
    ap = argparse.ArgumentParser(description="随想写作服务")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--open", action="store_true", help="启动后打开写作台")
    args = ap.parse_args()

    srv = ThreadingHTTPServer((HOST, args.port), Handler)
    print(f"写作服务已启动：http://{HOST}:{args.port}")
    print(f"随想目录：{THOUGHTS}")
    print(f"写作台：{SITE}  （另开一个终端跑 hugo server，或双击桌面启动按钮）")
    if args.open:
        webbrowser.open(SITE)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
