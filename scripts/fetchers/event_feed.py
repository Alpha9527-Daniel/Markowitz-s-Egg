#!/usr/bin/env python3
"""事件日历抓取：华尔街见闻财经日历（宏观数据 + 大事件）。

只做「候选事件」，不直接决定页面内容：
  - 按日抓未来 N 天，每天约 50 条；只保留重要性 >= 3 的（4 星全留，3 星限中国/美国/欧元区）
  - 原始条目落 .cache/event_feed.json，失败时降级用上次缓存，不把空结果当成功
  - 由 generators.event_calendar 与人工清单融合、去重后生成 data/events.json

接口：https://api-one-wscn.awtmt.com/apiv1/finance/macrodatas（AKShare macro_calendar_ws 同源）
不依赖 AKShare 的逐日封装，直接请求底层接口以便控制并发与超时。
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / ".cache" / "event_feed.json"
API = "https://api-one-wscn.awtmt.com/apiv1/finance/macrodatas"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; MarkowitzEgg/1.0)"}
FOCUS = {"中国", "美国", "欧元区", "全球"}
MIN_IMPORTANCE = 3


def _stamp(day: date) -> int:
    """接口要的是 Unix 秒，不是日期字符串；按北京时间零点算。"""
    tz = timezone(timedelta(hours=8))
    return int(datetime(day.year, day.month, day.day, tzinfo=tz).timestamp())


def _fetch_day(day: date, session: requests.Session) -> list[dict]:
    params = {"start": _stamp(day), "end": _stamp(day + timedelta(days=1))}
    r = session.get(API, params=params, headers=HEADERS, timeout=20)
    r.raise_for_status()
    return r.json().get("data", {}).get("items", []) or []


def _beijing(ts: int) -> tuple[str, str]:
    """Unix 秒 → 北京时间 (YYYY-MM-DD, HH:MM)。"""
    dt = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8)))
    return dt.date().isoformat(), dt.strftime("%H:%M")


def _keep(item: dict) -> bool:
    imp = item.get("importance") or 0
    if imp < MIN_IMPORTANCE:
        return False
    if imp >= 4:
        return True
    return item.get("country") in FOCUS


def fetch(days: int = 180, workers: int = 6, today: date | None = None) -> dict:
    """抓未来 days 天并筛出候选。返回 {status, as_of, items, ...}。"""
    today = today or date.today()
    days_list = [today + timedelta(days=i) for i in range(days)]
    items: list[dict] = []
    errors: list[str] = []
    session = requests.Session()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_fetch_day, d, session): d for d in days_list}
        for fut in as_completed(futures):
            d = futures[fut]
            try:
                for it in fut.result():
                    if not _keep(it):
                        continue
                    title = (it.get("title") or "").strip()
                    if not title:
                        continue
                    # public_date 是 Unix 秒；少数事件型为 0，跳过（日期写在中国标题里，
                    # 没有可信结构化日期就不进时间轴，避免编造）
                    ts = it.get("public_date") or 0
                    if not isinstance(ts, (int, float)) or ts <= 0:
                        continue
                    day, hhmm = _beijing(ts)
                    if not (today.isoformat() <= day <= (today + timedelta(days=days)).isoformat()):
                        continue
                    items.append({
                        "date": day,
                        "time": hhmm,
                        "title": title,
                        "region": it.get("country") or "",
                        "importance": int(it.get("importance") or 0),
                        "type": it.get("calendar_type") or "",
                        "foresight": (it.get("foresight") or "").strip(),
                        "url": it.get("uri") or "",
                    })
            except Exception as e:  # noqa: BLE001
                errors.append(f"{d.isoformat()}: {type(e).__name__}")

    # 同一天同一标题去重（接口在跨日边界会重复返回）
    seen: set[tuple[str, str]] = set()
    uniq = []
    for it in sorted(items, key=lambda x: (x["date"], x["time"], x["title"])):
        key = (it["date"], it["title"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)

    result = {
        "status": "ok" if not errors or len(errors) < len(days_list) * 0.2 else "partial",
        "as_of": today.isoformat(),
        "window_days": days,
        "source": "wallstreetcn",
        "source_url": "https://wallstreetcn.com/calendar",
        "count": len(uniq),
        "errors": errors[:20],
        "items": uniq,
    }
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                     encoding="utf-8")
    return result


def load_cache() -> dict | None:
    if not CACHE.exists():
        return None
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="抓华尔街见闻事件日历候选")
    ap.add_argument("--days", type=int, default=180)
    args = ap.parse_args()
    r = fetch(days=args.days)
    print(f"status={r['status']} items={r['count']} errors={len(r['errors'])} → {CACHE}")
