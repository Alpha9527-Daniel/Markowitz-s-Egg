"""美联储点阵图：FOMC 经济预测摘要（SEP）里的利率路径。

数据源是美联储理事会官网的 SEP 网页（fomcprojtabl{YYYYMMDD}.htm）：

- `fomccalendars.htm` 列出历次会议的 SEP 页面链接；
- SEP 页面里的 Figure 2 是完整的点阵分布表：每行是一档目标区间中点，
  每列是一个预测年份（含 Longer run），单元格是「落在这一档的参与者人数」。

所以不需要解析 PDF 或图片，直接读 HTML 表格即可复原每位参与者的一票。
取最新一期作「本次」，上一期作对比；缓存 `rates_cache/fomc_dots.json`，
同一天只抓一次，离线或失败自动回退旧缓存。
"""
from __future__ import annotations

import json
import html as html_lib
import re
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import requests

try:
    from utils.pipeline import tag_meta
    from utils.json_io import write_json
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta
    from scripts.utils.json_io import write_json

CAL_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
PROJ_URL = "https://www.federalreserve.gov/monetarypolicy/fomcprojtabl{ymd}.htm"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
CACHE_NAME = "fomc_dots.json"
_GROUP = "全球利率"
_NAME = "FOMC点阵图"

_LINK_RE = re.compile(r"/monetarypolicy/fomcprojtabl(\d{8})\.htm")
_CELL_RE = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>", re.S | re.I)
_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")


def _download(url: str, timeout: int = 20, attempts: int = 2) -> str:
    """Mini 版下载器：curl 优先、requests 兜底，失败退避重试一次。"""
    last_exc: Optional[Exception] = None
    for i in range(attempts):
        try:
            try:
                out = subprocess.run(
                    ["curl", "-sS", "--max-time", str(timeout), "-A", UA, url],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                )
                if out.returncode == 0 and len(out.stdout) > 1000:
                    return out.stdout
            except FileNotFoundError:
                pass
            r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
            r.raise_for_status()
            if len(r.text) > 1000:
                return r.text
            last_exc = ValueError(f"页面过短（{len(r.text)} 字节）")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
        if i < attempts - 1:
            time.sleep(1.5)
    raise last_exc or RuntimeError("美联储页面下载失败")


def _read_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("dist") or not data.get("years"):
        return None
    return data


def _iso(ymd: str) -> str:
    return f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"


def parse_calendar(html_text: str) -> list[str]:
    """从 FOMC 日历页取出所有 SEP 页面日期（YYYYMMDD，升序去重）。"""
    return sorted(set(_LINK_RE.findall(html_text or "")))


def pick_meetings(dates: list[str], today: date) -> tuple[Optional[str], Optional[str]]:
    """选出不晚于 today 的最新一期 SEP 与它前一期的日期。"""
    stamp = today.strftime("%Y%m%d")
    eligible = [d for d in dates if d <= stamp]
    if not eligible:
        return None, None
    latest = eligible[-1]
    prev = eligible[-2] if len(eligible) >= 2 else None
    return latest, prev


def parse_dots(html_text: str) -> dict[str, Any]:
    """解析 SEP 页面 Figure 2 点阵表，返回 {years, dist}。

    dist[year] = [[rate, count], ...]，按利率升序；year 中 "Longer run" 归一为 "长期"。
    找不到表或表内没有有效点时报错，由调用方决定回退旧缓存还是跳过。
    """
    text = html_text or ""
    start = text.find("Figure 2.")
    if start == -1:
        raise ValueError("SEP 页面未找到 Figure 2 点阵表")
    end = text.find("Figure 3", start)
    segment = text[start:end if end != -1 else len(text)]

    rows: list[list[str]] = []
    for tr in _ROW_RE.findall(segment):
        cells = []
        for cell in _CELL_RE.findall(tr):
            plain = html_lib.unescape(_TAG_RE.sub("", cell)).replace("\xa0", " ")
            cells.append(re.sub(r"\s+", " ", plain).strip())
        if cells:
            rows.append(cells)
    if len(rows) < 2:
        raise ValueError("Figure 2 表格为空")

    header = rows[0]
    raw_years: list[tuple[int, str]] = []
    for idx, cell in enumerate(header[1:], start=1):
        if re.fullmatch(r"(19|20)\d{2}", cell):
            raw_years.append((idx, cell))
        elif "longer" in cell.lower():
            raw_years.append((idx, "长期"))
    if not raw_years:
        raise ValueError("Figure 2 表头没有预测年份列")

    dist: dict[str, list[list[float | int]]] = {label: [] for _, label in raw_years}
    for row in rows[1:]:
        if not row or not re.fullmatch(r"\d+(?:\.\d+)?", row[0]):
            continue
        rate = round(float(row[0]), 4)
        for idx, label in raw_years:
            if idx >= len(row):
                continue
            cell = row[idx].replace(",", "").strip()
            if not re.fullmatch(r"\d+", cell):
                continue
            count = int(cell)
            if count > 0:
                dist[label].append([rate, count])

    years = [label for _, label in raw_years if dist.get(label)]
    dist = {label: sorted(dist[label]) for label in years}
    if not years:
        raise ValueError("Figure 2 表格没有可用的点阵数据")
    return {"years": years, "dist": dist}


def fetch_target_range(cache_dir: Path, use_cache: bool = True,
                       offline: bool = False) -> Optional[dict[str, Any]]:
    """当前联邦基金利率目标区间，来自 FRED 日度序列 DFEDTARL / DFEDTARU。"""
    try:
        from fetchers.rates_data import fetch_fred
    except ImportError:  # pragma: no cover
        from scripts.fetchers.rates_data import fetch_fred

    upper = fetch_fred("DFEDTARU", cache_dir, use_cache=use_cache, offline=offline)
    lower = fetch_fred("DFEDTARL", cache_dir, use_cache=use_cache, offline=offline)
    if upper is None or lower is None or upper.empty or lower.empty:
        return None
    common = upper.index.intersection(lower.index)
    if len(common) == 0:
        return None
    day = common.max()
    lo = float(lower.loc[day])
    hi = float(upper.loc[day])
    if hi < lo:
        lo, hi = hi, lo
    return {
        "lower": round(lo, 2),
        "upper": round(hi, 2),
        "mid": round((lo + hi) / 2, 3),
        "as_of": day.strftime("%Y-%m-%d"),
    }


def fetch_fed_dots(cache_dir: Path, use_cache: bool = True, offline: bool = False,
                   today: Optional[date] = None) -> Optional[dict[str, Any]]:
    """抓取最新一期及上一期 SEP 点阵表；同一天复用缓存，失败回退旧缓存。"""
    cache_dir = Path(cache_dir)
    path = cache_dir / CACHE_NAME
    cached = _read_json(path)
    today = today or date.today()

    if offline:
        if cached:
            tag_meta(_GROUP, _NAME, cached,
                     {"source": "美联储 SEP（离线本地缓存）", "cache": True})
            return cached
        tag_meta(_GROUP, _NAME, None, {"source": "none"})
        return None

    if (use_cache and cached
            and str(cached.get("fetched_at", ""))[:10] == today.isoformat()):
        tag_meta(_GROUP, _NAME, cached,
                 {"source": "美联储 SEP（今日已抓取）", "cache": True})
        return cached

    try:
        cal_html = _download(CAL_URL)
        dates = parse_calendar(cal_html)
        if not dates:
            raise ValueError("FOMC 日历页没有 SEP 链接")
        latest, prev = pick_meetings(dates, today)
        if not latest:
            raise ValueError("没有可用的 SEP 会议日期")

        latest_url = PROJ_URL.format(ymd=latest)
        latest_dots = parse_dots(_download(latest_url))

        prev_block = None
        if prev:
            try:
                prev_dots = parse_dots(_download(PROJ_URL.format(ymd=prev)))
                prev_block = {
                    "meeting": _iso(prev),
                    "years": prev_dots["years"],
                    "dist": prev_dots["dist"],
                }
            except Exception as exc:  # noqa: BLE001
                print(f"  提示：上一期 SEP（{prev}）解析失败，仅展示本次：{exc}")

        data = {
            "meeting": _iso(latest),
            "years": latest_dots["years"],
            "dist": latest_dots["dist"],
            "prev": prev_block,
            "page": latest_url,
            "fetched_at": datetime.now().replace(microsecond=0).isoformat(),
        }
        write_json(path, data)
        tag_meta(_GROUP, _NAME, data,
                 {"source": f"美联储 SEP {data['meeting']}（实时）", "cache": False})
        return data
    except Exception as exc:  # noqa: BLE001
        if cached:
            tag_meta(_GROUP, _NAME, cached,
                     {"source": "美联储 SEP（旧缓存）", "cache": True, "stale": True,
                      "warning": f"{type(exc).__name__}: {exc}"})
            return cached
        tag_meta(_GROUP, _NAME, None, {"source": "none", "warning": str(exc)})
        return None
