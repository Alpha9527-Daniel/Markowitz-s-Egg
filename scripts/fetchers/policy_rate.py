"""央行公开市场操作利率（OMO），从人民银行公告原文抓。

为什么不用 akshare：它没有公开市场操作接口；chinamoney 的 OMO 接口要逆向参数，
而且随时可能改。公告是权威原文，每篇都带「期限 / 操作利率 / 投标量 / 中标量」表，
正则反而最稳。

抓法：列表页取最近若干条公告链接 → 逐条抓详情 → 正则取「隔夜 / 7 天 + x.xx%」。
缓存：结果写 .cache/data/policy_cache/omo.json，6 小时内不重复抓（公告一天一两篇）。
失败：有缓存退缓存，没缓存返回空——不让 --all 挂在这一步。

口径提醒：隔夜逆回购是 2024 年 7 月起才有的工具，利率通常比 7 天低 15–20bp，
它才是当下事实上的短端下限；7 天逆回购利率仍是名义政策利率。
"""
from __future__ import annotations

from utils.json_io import write_json

import json
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from utils.pipeline import report
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import report

LIST_URL = "https://www.pbc.gov.cn/zhengcehuobisi/125207/125213/125431/125475/index.html"
BASE = "https://www.pbc.gov.cn"
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

MAX_PAGES = 8          # 最多追问多少篇公告
CACHE_HOURS = 6


def _get(url: str, timeout: int = 20) -> str:
    """curl 子进程抓 HTML。requests 在这台机器上走代理容易超时，见 rates_data 的说明。"""
    try:
        out = subprocess.run(
            ["curl", "-sS", "--max-time", str(timeout), "-A", _UA, url],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if out.returncode == 0 and len(out.stdout) > 500:
            return out.stdout
    except FileNotFoundError:
        pass
    try:
        import requests
        r = requests.get(url, headers={"User-Agent": _UA}, timeout=timeout)
        r.raise_for_status()
        return r.text
    except Exception:
        return ""


def _strip(html: str) -> str:
    txt = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    txt = re.sub(r"<style.*?</style>", " ", txt, flags=re.S | re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = txt.replace("&nbsp;", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", txt)


def list_announcements(html: str, limit: int = MAX_PAGES) -> List[Dict[str, str]]:
    """从列表页取 [(date, url)]，按页面顺序（新→旧）。"""
    out: List[Dict[str, str]] = []
    for m in re.finditer(r'href="(/zhengcehuobisi/[^"]+?/index\.html)"[^>]*>公开市场业务交易公告', html):
        url = BASE + m.group(1)
        window = html[m.end(): m.end() + 400]
        d = re.search(r"(\d{4}-\d{2}-\d{2})", window)
        if not d:
            continue
        if any(x["url"] == url for x in out):
            continue
        out.append({"date": d.group(1), "url": url})
        if len(out) >= limit:
            break
    return out


def parse_ops(text: str) -> List[Dict[str, Any]]:
    """从公告正文里取操作明细：[{tenor, rate, amount}]。"""
    ops: List[Dict[str, Any]] = []
    for m in re.finditer(r"(隔夜|7天|14天|28天)\s*(\d{1,2})\s*[.．]\s*(\d{1,2})\s*%", text):
        tenor = m.group(1)
        rate = float(f"{m.group(2)}.{m.group(3)}")
        after = text[m.end(): m.end() + 60]
        amt = re.search(r"([\d]+(?:\.\d+)?)\s*亿元", after)
        ops.append({
            "tenor": tenor,
            "rate": rate,
            "amount": float(amt.group(1)) if amt else None,
        })
    return ops


def _cache_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / "omo.json"


def _fresh(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        ts = datetime.fromisoformat(d["fetched_at"])
        if datetime.now() - ts <= timedelta(hours=CACHE_HOURS):
            return d
    except Exception:
        return None
    return None


def fetch_omo(cache_dir: Path, offline: bool = False) -> Dict[str, Any]:
    """返回 {"fetched_at", "ops": [...]}；所有降级都写入管线报告。"""
    path = _cache_path(cache_dir)
    cached = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            cached = None
    empty = {"fetched_at": None, "ops": []}
    name = "omo"

    def fallback(reason: str) -> Dict[str, Any]:
        if cached and cached.get("ops"):
            report.fallback("政策利率", name, f"{reason}；沿用缓存")
            return cached
        report.missing("政策利率", name, f"{reason}；无缓存可回退")
        return empty

    if offline:
        if cached and cached.get("ops"):
            report.cache("政策利率", name, "离线读取 omo.json", offline=True)
            return cached
        report.missing("政策利率", name, "离线模式下缺少 omo.json")
        return empty

    hit = _fresh(path)
    if hit:
        report.cache("政策利率", name, "6 小时新鲜缓存")
        return hit

    listing = _get(LIST_URL)
    anns = list_announcements(listing) if listing else []
    if not anns:
        return fallback("公告列表不可达或解析为空")

    ops: List[Dict[str, Any]] = []
    for ann in anns:
        page = _get(ann["url"])
        if not page:
            continue
        for op in parse_ops(_strip(page)):
            ops.append({**op, "date": ann["date"], "url": ann["url"]})
        # 已经拿到隔夜与 7 天两种，且最新一条就是操作公告，不必再往前翻
        tenors = {o["tenor"] for o in ops}
        if "隔夜" in tenors and "7天" in tenors:
            break

    if not ops:
        return fallback("公告正文未解析出操作利率")

    # 与旧缓存合并，保留较长的历史（公告页只列最近一屏）
    if cached and cached.get("ops"):
        seen = {(o["date"], o["tenor"], o["rate"]) for o in ops}
        ops += [o for o in cached["ops"] if (o["date"], o["tenor"], o["rate"]) not in seen]
    ops.sort(key=lambda o: (o["date"], o["tenor"]), reverse=True)

    payload = {"fetched_at": datetime.now().isoformat(timespec="seconds"), "ops": ops[:40]}
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, payload)
    report.live("政策利率", "omo", f"解析 {len(ops[:40])} 条操作")
    return payload
