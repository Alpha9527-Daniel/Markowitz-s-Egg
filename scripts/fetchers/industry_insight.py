"""Industry-Insight 看板数据同步。

看板前端（app.js / style.css）和数据都在 static/equity/industry/ 下，
页面本身是 layouts/equity/industry/list.html —— 一个不带站点外壳的独立页。
app.js 里的 `var DATA = 'data/'` 是相对路径，页面在 /equity/industry/ 时
正好解析到 /equity/industry/data/，所以前端代码一行都不用改。

同步源是同一个人在 GitHub Pages 上的那份看板（GitHub Actions 每日北京时间
06:00 抓数归档）。规则：
  - latest / dates / etf / news / history 每次覆盖（会被重算或每天变）
  - daily/ 一天一个文件、写完不再改，存在即跳过；--prune 时清掉 dates.json 里没有的
  - 前端代码默认不动，只有 --code 才覆盖（免得把本地改动冲掉）

用法：
  python scripts/update.py --industry-insight
  python scripts/update.py --industry-insight --ii-code --ii-prune
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.json_io import write_json

import requests

try:
    from utils.pipeline import report
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import report

BASE = "https://alpha9527-daniel.github.io/Industry-Insight"
TIMEOUT = 30
THROTTLE = 0.12  # 117 个文件，别把 Pages 的 CDN 打疼

_UA = {"User-Agent": "Mozilla/5.0 (compatible; markowitz-egg-sync/1.0)"}


def _download(url: str, timeout: int = TIMEOUT) -> Optional[bytes]:
    """优先 curl，requests 兜底。

    这台机器上 requests 走系统代理抓外站会稳定 ReadTimeout，curl 走同一条隧道
    一秒就回；而且 curl 不能带自定义 -A（FRED/GitHub 都会限流），这里也照此处理。
    """
    try:
        out = subprocess.run(
            ["curl", "-sS", "--max-time", str(timeout), url],
            capture_output=True,
        )
        if out.returncode == 0 and out.stdout:
            return out.stdout
    except FileNotFoundError:
        pass

    r = requests.get(url, headers=_UA, timeout=timeout)
    r.raise_for_status()
    return r.content


def _save(url: str, dest: Path) -> bool:
    body = _download(url)
    if not body:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    # 先写临时文件再改名：中途断了不会留下半个 JSON，前端读到的永远是完整的
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(body)
    tmp.replace(dest)
    return True


def _load(url: str) -> Optional[Any]:
    body = _download(url)
    if not body:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except json.JSONDecodeError:
        return None


def _patch_css(path: Path) -> None:
    """覆盖 style.css 后重打本地补丁（幂等）。

    上游文件开头是 `@import url(fonts.googleapis.com...)`：
    ① @import 在取不到时会阻塞整份样式表解析，国内经常超时；
    ② 本站一直不发外部字体请求。
    所以每次 --ii-code 覆盖后都要把这两处改回来，否则某次同步就悄悄退回去了。
    """
    if not path.exists():
        return
    css = path.read_text(encoding="utf-8")
    orig = css

    css = re.sub(r"@import url\('https://fonts\.googleapis\.com[^\n]*\n?", "", css, count=1)
    css = css.replace(
        "'JetBrains Mono', monospace",
        "'JetBrains Mono', 'Cascadia Mono', Consolas, 'SF Mono', ui-monospace, monospace")
    if css != orig:
        path.write_text(css, encoding="utf-8")


def sync(
    dest: Optional[Path] = None,
    code: bool = False,
    prune: bool = False,
    quiet: bool = False,
    offline: bool = False,
) -> Dict[str, Any]:
    """把看板数据拉到本地；离线模式只确认本地归档存在，不发起网络请求。"""
    if dest is None:
        from utils.config import ROOT

        dest = ROOT / "static" / "equity" / "industry"

    data_dir = dest / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    def log(msg: str) -> None:
        if not quiet:
            print(msg)

    if offline:
        latest = data_dir / "latest.json"
        if latest.exists() and latest.stat().st_size > 100:
            report.cache("行业看板", "sync", "离线复用本地归档", offline=True)
            return {"dest": str(dest), "fetched": 0, "skipped": 0,
                    "failed": [], "offline": True}
        report.missing("行业看板", "sync", "离线模式下缺少本地行业看板归档")
        return {"dest": str(dest), "fetched": 0, "skipped": 0,
                "failed": ["offline-missing"], "offline": True}

    failed: List[str] = []
    stats: Dict[str, Any] = {"dest": str(dest), "fetched": 0, "skipped": 0, "failed": failed}

    # ---- 1. 索引与总量文件（每次覆盖） ----
    dates_payload = _load(f"{BASE}/data/dates.json") or {}
    dates: List[str] = [d for d in dates_payload.get("dates", []) if d]
    latest_payload = _load(f"{BASE}/data/latest.json")

    if latest_payload is None:
        raise RuntimeError("latest.json 拉不到，检查网络或看板地址是否还活着")

    write_json(data_dir / "latest.json", latest_payload)
    stats["fetched"] += 1
    stats["latest_date"] = latest_payload.get("date")
    stats["industries"] = len(latest_payload.get("industries") or [])

    for name in ("dates.json", "etf.json", "news.json"):
        if _save(f"{BASE}/data/{name}", data_dir / name):
            stats["fetched"] += 1
        else:
            failed.append(f"data/{name}")

    if not dates:
        dates = [str(latest_payload.get("date", "")).replace("-", "")]

    # ---- 2. 每日快照（只增不改） ----
    daily_dir = data_dir / "daily"
    daily_dir.mkdir(exist_ok=True)
    for i, ds in enumerate(dates):
        target = daily_dir / f"{ds}.json"
        if target.exists() and target.stat().st_size > 500:
            stats["skipped"] += 1
            continue
        if _save(f"{BASE}/data/daily/{ds}.json", target):
            stats["fetched"] += 1
        else:
            failed.append(f"data/daily/{ds}.json")
        if i % 20 == 19:
            log(f"  daily {i + 1}/{len(dates)} …")
        time.sleep(THROTTLE)

    # ---- 3. 各行业走势序列（会被重算，全部覆盖） ----
    hist_dir = data_dir / "history"
    hist_dir.mkdir(exist_ok=True)
    codes = [str(row.get("code")) for row in (latest_payload.get("industries") or []) if row.get("code")]
    for code in codes:
        target = hist_dir / f"{code}.json"
        if _save(f"{BASE}/data/history/{code}.json", target):
            stats["fetched"] += 1
        else:
            failed.append(f"data/history/{code}.json")
        time.sleep(THROTTLE)

    # ---- 4. 前端代码（默认不动） ----
    if code:
        for name in ("app.js", "style.css"):
            if _save(f"{BASE}/{name}", dest / name):
                stats["fetched"] += 1
            else:
                failed.append(name)
        _patch_css(dest / "style.css")

    # ---- 5. 清理归档窗口外的快照 ----
    if prune:
        keep = set(dates)
        removed = 0
        for f in daily_dir.glob("*.json"):
            if f.stem not in keep:
                f.unlink()
                removed += 1
        stats["pruned"] = removed

    stats["synced_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    write_json(dest / "sync.json",
               {k: v for k, v in stats.items() if k != "dest"})

    log(
        f"行业看板同步完成：拉取 {stats['fetched']} 个文件，"
        f"跳过 {stats['skipped']} 个已存在的日快照，失败 {len(failed)} 个；"
        f"最新交易日 {stats.get('latest_date')}"
    )
    if failed and not quiet:
        print("  失败：" + "、".join(failed[:6]) + (" …" if len(failed) > 6 else ""))
    if failed:
        report.fallback("行业看板", "sync", f"{len(failed)} 个文件未更新，沿用本地归档")
    else:
        report.live("行业看板", "sync", f"拉取 {stats['fetched']} 个文件")
    return stats


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    sync(code="--code" in sys.argv, prune="--prune" in sys.argv)
