"""海关「主要出口/进口商品」逐月明细（英文站月报表 13 / 14）。

为什么走英文站：中文站 www.customs.gov.cn 全站挂着瑞数反爬，curl、requests
带全套浏览器头都只回 412（body 里是 `$_ts` 混淆脚本），拿不到表；同一张表
english.customs.gov.cn 直连可下。两边同源同口径，只是标题是英文。

表结构（每个 `<tr>` 八个 `<td>`）：
    [0] 商品名（层级靠 &nbsp; 缩进）  [1] 计量单位
    [2] 当月数量   [3] 当月金额
    [4] 累计数量   [5] 累计金额
    [6] 数量累计同比  [7] 金额累计同比
单位 US$1,000，站内统一用「亿美元」，所以金额要 /1e5。

**当月同比与环比都是自算的**：表里只给累计同比，没有当月同比。做法是把
最近 14 个月的当月金额取出来，当月值比去年同月得同比、比上月得环比。
1、2 月在这里是分月发布的（不是合并数），环比不用特别处理，但春节错月
仍会让 1、2 月的环比读数很跳——页面图注里写明。

缓存：`customs_detail.csv` 一行一个「月份 × 方向 × 商品」，
`customs_detail_keys.json` 记录已抓过的「月份|方向」，避免每个月重复拉全表。
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

try:  # update.py 以 scripts/ 为导入根
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

BASE = "http://english.customs.gov.cn"
INDEX_CURRENT = "/statics/report/monthly.html"
INDEX_YEAR = "/statics/report/monthly{year}.html"

DIRECTIONS = ("export", "import")
TITLES = {"export": "Major Export Commodities", "import": "Major Import Commodities"}
MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DEFAULT_MONTHS = 14  # 当月 + 上月 + 去年同月，够算同比与环比

COLS = ["month", "direction", "item", "unit", "value", "cum_value", "cum_yoy"]


def _curl(url: str, timeout: int = 30) -> Optional[str]:
    """curl 子进程抓取：requests 走系统代理时对这类站点会卡满超时。"""
    cmd = ["curl", "-sSL", "--max-time", str(timeout),
           "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"]
    cmd.append(url)
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
        if out.returncode != 0 or not out.stdout:
            return None
        return out.stdout.decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001
        return None


def _text(cell: str) -> str:
    txt = unescape(re.sub(r"<[^>]+>", "", cell)).replace("\xa0", " ")
    return re.sub(r"\s+", " ", txt).strip()


def _num(cell: str) -> Optional[float]:
    txt = _text(cell).replace(",", "").replace("%", "")
    if not txt or txt in {"-", "--", "*REF!", "#REF!"}:
        return None
    try:
        return float(txt)
    except ValueError:
        return None


def parse_index(html: str, year: int) -> Dict[str, Dict[str, str]]:
    """从月报索引页取出 {方向: {'YYYY-MM': url}}。"""
    out: Dict[str, Dict[str, str]] = {d: {} for d in DIRECTIONS}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)
        if not cells:
            continue
        title = _text(cells[0])
        direction = next((d for d, key in TITLES.items() if key in title), None)
        if direction is None:
            continue
        # 链接不带引号：<a href=http://...>Oct.</a>；未发布的月份是 <span>
        for url, label in re.findall(r"<a href=(http[^>\s]+)>\s*([^<]*?)\s*</a>", row):
            abbr = re.sub(r"[^A-Za-z]", "", label)[:3]
            if abbr in MONTH_ABBR:
                out[direction][f"{year}-{MONTH_ABBR.index(abbr) + 1:02d}"] = url
    return out


def parse_table(html: str) -> List[Dict[str, Any]]:
    body = re.search(r"<table.*?</table>", html, flags=re.S)
    if not body:
        return []
    rows: List[Dict[str, Any]] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body.group(0), flags=re.S):
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S)
        if len(cells) < 8:  # 标题行、表头行、单位行
            continue
        name = _text(cells[0])
        if not name:
            continue
        rows.append({
            "item": name,
            "unit": _text(cells[1]),
            "value": _num(cells[3]),
            "cum_value": _num(cells[5]),
            "cum_yoy": _num(cells[7]),
        })
    return rows


def _load(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=COLS)
    try:
        df = pd.read_csv(path, dtype={"month": str, "direction": str})
        return df if len(df) else pd.DataFrame(columns=COLS)
    except Exception:  # noqa: BLE001
        return pd.DataFrame(columns=COLS)


def _load_keys(path: Path) -> set:
    if not path.exists():
        return set()
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        return set()


def fetch(cache_dir: Path, months: int = DEFAULT_MONTHS,
          use_cache: bool = True, offline: bool = False) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """返回 (明细表, meta)。明细列见 COLS，金额单位为千美元。"""
    cache = Path(cache_dir)
    csv_path = cache / "customs_detail.csv"
    keys_path = cache / "customs_detail_keys.json"

    cached = _load(csv_path)
    keys = _load_keys(keys_path)

    if offline:
        meta = {"source": "海关总署月报（英文站，本地缓存）", "cache": True}
        if cached.empty:
            meta.update({"source": "none", "stale": True, "warning": "无明细缓存"})
        return tag_meta("进出口", "customs_detail", cached, meta)

    # 索引：今年 + 去年，凑够 months 个月
    today = pd.Timestamp.today()
    index: Dict[str, Dict[str, str]] = {d: {} for d in DIRECTIONS}
    warnings: List[str] = []
    for year in (today.year, today.year - 1):
        url = BASE + (INDEX_CURRENT if year == today.year else INDEX_YEAR.format(year=year))
        html = _curl(url)
        if not html:
            warnings.append(f"{year} 索引页抓取失败")
            continue
        got = parse_index(html, year)
        for d in DIRECTIONS:
            index[d].update(got[d])

    target = sorted(index["export"].keys(), reverse=True)[:months]
    if not target:
        meta = {"source": "海关总署月报（英文站，旧缓存）", "cache": True,
                "stale": True, "warning": "；".join(warnings) or "索引页无可用月份"}
        return tag_meta("进出口", "customs_detail", cached, meta)

    new_rows: List[Dict[str, Any]] = []
    fetched = 0
    for month in sorted(target):
        for direction in DIRECTIONS:
            key = f"{month}|{direction}"
            url = index[direction].get(month)
            if not url or key in keys:
                continue
            html = _curl(url)
            if not html:
                warnings.append(f"{month} {direction} 抓取失败")
                continue
            for row in parse_table(html):
                new_rows.append({"month": month, "direction": direction, **row})
            keys.add(key)
            fetched += 1
            time.sleep(0.2)

    if new_rows:
        df = pd.concat([cached, pd.DataFrame(new_rows)], ignore_index=True)
    else:
        df = cached

    if not df.empty:
        df = (df.drop_duplicates(subset=["month", "direction", "item"], keep="last")
                .sort_values(["month", "direction", "item"]).reset_index(drop=True))
        df = df[df["month"].isin(target)].reset_index(drop=True)
        cache.mkdir(parents=True, exist_ok=True)
        df.to_csv(csv_path, index=False, encoding="utf-8")
    keys_path.parent.mkdir(parents=True, exist_ok=True)
    keys_path.write_text(json.dumps(sorted(keys), ensure_ascii=False), encoding="utf-8")

    meta: Dict[str, Any] = {
        "source": "海关总署主要商品月报（英文站）",
        "cache": fetched == 0,
        "months": len(target),
    }
    if warnings:
        meta["warning"] = "；".join(warnings[:3])
    return tag_meta("进出口", "customs_detail", df, meta)
