#!/usr/bin/env python3
"""BL 本地调参台：只在本机监听，调观点 → 实时预览 → 落盘目标文件。

公开站不含任何交互代码：滑块、算式、保存都在这里。
前端（tools/bl-studio/index.html）只画界面并调用本服务，
后验权重一律用 generators/bl_config.solve_views 算，只有这一套算式。

用法：
    python scripts/bl_studio.py                 # 打开 http://127.0.0.1:8765/
    python scripts/bl_studio.py --port 9000     # 换端口
    python scripts/bl_studio.py --check         # 只做自检，不开服务

调好后点「保存为目标」→ 写 data/bl-target.json；
再 git commit/push，CI 的 --bl 会生成调仓清单并刷新只读页。
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from generators import bl_config
from utils import autopush
from utils.site_url import local_url

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CONFIG_PATH = DATA / "bl-config.json"
TARGET_PATH = DATA / "bl-target.json"
PAGE_PATH = ROOT / "tools" / "bl-studio" / "index.html"


def load_cfg() -> dict:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError("缺少 data/bl-config.json，先运行 python scripts/update.py --bl")
    cfg = json.loads(CONFIG_PATH.read_bytes().decode("utf-8"))
    if cfg.get("status") != "ok":
        raise ValueError("data/bl-config.json 状态不是 ok")
    return cfg


def preview(cfg: dict, tilts: list[float]) -> dict:
    """把 solve_views 的结果整理成调参台要展示的形状。"""
    res = bl_config.solve_views(cfg, tilts)
    w = res["weights"]
    cov = cfg["cov"]
    sw = [sum(cov[i][j] * w[j] for j in range(len(w))) for i in range(len(w))]
    rc = [float(w[i] * sw[i]) for i in range(len(w))]
    tot = sum(rc) or 1.0
    prior = cfg["weight_rp"]
    return {
        "weights": [round(float(x), 6) for x in w],
        "prior": [round(float(x), 6) for x in prior],
        "mu": [round(float(x), 6) for x in res["mu"]],
        "pi": [round(float(x), 6) for x in cfg["pi"]],
        "vol": round(float(res["vol"]), 6),
        "ret": round(float(res["ret"]), 6),
        "risk_contrib": [round(x / tot, 6) for x in rc],
        "delta_pp": [round(float(w[i] - prior[i]) * 100, 2) for i in range(len(w))],
    }


def clean_note(note: str) -> str:
    """种子备注只是占位说明；调了观点还带着它会把旧说明写进新目标。"""
    text = (note or "").strip()
    return "" if text.startswith("初始种子") else text


def save_target(cfg: dict, tilts: list[float], note: str = "") -> dict:
    """落盘目标：权重由服务端算，不接受前端传来的权重。"""
    pv = preview(cfg, tilts)
    note = clean_note(note)
    target = {
        "status": "ok",
        "set_at": datetime.now().strftime("%Y-%m-%d"),
        "as_of": cfg["as_of"],
        "tilts": [round(float(t), 4) for t in tilts],
        "weights": pv["weights"],
        "note": note,
    }
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = TARGET_PATH.with_suffix(".json.part")
    tmp.write_text(json.dumps(target, ensure_ascii=False, separators=(",", ":")) + "\n",
                   encoding="utf-8")
    tmp.replace(TARGET_PATH)
    return target


def commit_and_push_target(target: dict) -> dict:
    """保存目标后自动提交并推送；推送状态单独返回，不影响本地保存。"""
    tilts = target.get("tilts") or []
    desc = " / ".join(f"{i + 1}:{t:+.1f}" for i, t in enumerate(tilts)) or "零观点"
    message = f"config: 更新 BL 目标 {target.get('set_at', '')}（{desc}）"
    return autopush.commit_and_push(["data/bl-target.json"], message)


class Handler(BaseHTTPRequestHandler):
    cfg: dict | None = None

    def log_message(self, fmt, *args):
        print("[bl-studio] " + fmt % args)

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n) if n else b"{}"
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}
        return obj if isinstance(obj, dict) else {}

    def _tilts(self, obj: dict) -> list[float] | None:
        tilts = obj.get("tilts")
        n = len(self.cfg["views"])
        if not isinstance(tilts, list) or len(tilts) != n:
            return None
        try:
            vals = [float(x) for x in tilts]
        except (TypeError, ValueError):
            return None
        return vals if all(-1.0 <= x <= 1.0 for x in vals) else None

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            if not PAGE_PATH.exists():
                return self._json({"error": "缺少 tools/bl-studio/index.html"}, 500)
            # 页面里的写作台互链由服务端注入，跟 hugo.toml 的 baseURL 路径保持一致
            page = PAGE_PATH.read_bytes().decode("utf-8").replace(
                "__WRITE_URL__", local_url("write/"))
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if self.path == "/api/config":
            cfg = self.cfg
            return self._json({
                "as_of": cfg["as_of"],
                "window": cfg["window"],
                "assets": cfg["assets"],
                "views": cfg["views"],
                "constraints": cfg["constraints"],
                "weight_rp": cfg["weight_rp"],
                "pi": cfg["pi"],
                "note": cfg["note"],
            })
        if self.path == "/api/target":
            if TARGET_PATH.exists():
                return self._json(json.loads(TARGET_PATH.read_bytes().decode("utf-8")))
            return self._json({"status": "none"})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        obj = self._body()
        tilts = self._tilts(obj)
        if tilts is None:
            return self._json({"error": "观点强度须为与观点行数等长的 [-1,1] 数值"}, 400)
        if self.path == "/api/solve":
            return self._json(preview(self.cfg, tilts))
        if self.path == "/api/save":
            note = obj.get("note", "")
            target = save_target(self.cfg, tilts, str(note))
            result = {"status": "ok", "target": target}
            try:
                result["push"] = commit_and_push_target(target)
            except Exception as e:  # noqa: BLE001 - 推送失败不能吞掉已保存的目标
                result["push"] = {"committed": False, "pushed": False,
                                  "error": f"{type(e).__name__}: {e}"}
            return self._json(result)
        self._json({"error": "not found"}, 404)


def main() -> None:
    ap = argparse.ArgumentParser(description="BL 本地调参台")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--check", action="store_true", help="只自检算式与目标读写，不启服务")
    args = ap.parse_args()

    cfg = load_cfg()
    Handler.cfg = cfg

    # 自检：零观点必须逐位回到风险平价先验
    zero = preview(cfg, [0.0] * len(cfg["views"]))
    assert zero["weights"] == zero["prior"], "零观点没有还原先验"
    print(f"[bl-studio] 数据截至 {cfg['as_of']}，零观点自检通过")

    if args.check:
        print("[bl-studio] --check 完成")
        return

    url = f"http://127.0.0.1:{args.port}/"
    print(f"[bl-studio] 本地调参台：{url}")
    print("[bl-studio] 仅监听回环地址；调好后点「保存为目标」，再提交 data/bl-target.json")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
