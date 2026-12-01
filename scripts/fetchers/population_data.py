"""人口：世界银行 WDI（免 key，CSV/JSON 直出）。

为什么不用国内接口：统计局人口数据没有稳定的月度/年度 open API，AKShare 也没有
对应封装；世界银行 WDI 覆盖 1960 年至今、口径统一、可复现，缺点是中国官方数字
与其有几十万人的差异（2025 年总人口 14.07 亿 vs 统计局 14.08 亿），
页面上注明来源即可，不做校准。

四个序列：
  SP.POP.TOTL        总人口
  SP.POP.65UP.TO.ZS  65 岁及以上占比
  SP.DYN.CBRT.IN     出生率（每千人）
  SP.POP.GROW        人口年增长率
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Optional

import requests

API = ("https://api.worldbank.org/v2/country/CHN/indicator/{sid}"
       "?format=json&per_page=200&date=1960:2026")
SERIES = {
    "total": "SP.POP.TOTL",
    "share65": "SP.POP.65UP.TO.ZS",
    "birth_rate": "SP.DYN.CBRT.IN",
    "growth": "SP.POP.GROW",
}
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}


def _download(url: str, timeout: int = 40) -> str:
    """curl 优先、requests 兜底——这台机器上 requests 走系统代理会卡满超时。"""
    try:
        out = subprocess.run(["curl", "-sS", "--max-time", str(timeout), url],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace")
        if out.returncode == 0 and len(out.stdout) > 200:
            return out.stdout
    except FileNotFoundError:
        pass
    r = requests.get(url, headers=_UA, timeout=timeout)
    r.raise_for_status()
    return r.text


def _rows(payload: str) -> list[dict]:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list) or len(data) < 2 or not data[1]:
        return []
    return data[1]


def fetch(cache_dir: Path, use_cache: bool = True, offline: bool = False,
          max_age_days: int = 180) -> dict:
    """返回 {"updated": ..., "series": {key: {year: value}}}"""
    cache = Path(cache_dir)
    path = cache / "china_population.json"
    payload: Optional[dict] = None
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            payload = None
    if payload and (offline or use_cache):
        return payload
    if offline:
        return payload or {"series": {}}

    series: dict[str, dict[int, float]] = {}
    for key, sid in SERIES.items():
        rows = _rows(_download(API.format(sid=sid)))
        if not rows:
            continue
        series[key] = {
            int(r["date"]): round(float(r["value"]), 3)
            for r in rows if r.get("value") is not None
        }
    if not series:
        if payload:
            return payload
        raise RuntimeError("世界银行人口接口无有效返回")

    payload = {"updated": __import__("datetime").date.today().isoformat(),
               "source": "世界银行 WDI", "series": series}
    cache.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload
