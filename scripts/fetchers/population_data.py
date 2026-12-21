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

另有一组「结构」序列（见 fetch_age）：按 5 岁分组的分性别人口，以及 0-14 / 15-64 / 65+
三段的绝对人数。金字塔只有分性别分年龄才画得出来，主口径的总量序列里没有。
"""
from __future__ import annotations

from utils.json_io import write_json

import json
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import requests

try:
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

API = ("https://api.worldbank.org/v2/country/CHN/indicator/{sid}"
       "?format=json&per_page=200&date=1960:2026")
SERIES = {
    "total": "SP.POP.TOTL",
    "share65": "SP.POP.65UP.TO.ZS",
    "birth_rate": "SP.DYN.CBRT.IN",
    "growth": "SP.POP.GROW",
    # 总和生育率：一名妇女一生生育的子女数。比出生率（每千人）更能剥离年龄结构，
    # 是 0-14 岁人口十五年后的领先指标。
    "tfr": "SP.DYN.TFRT.IN",
}
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}

# 5 岁一组的年龄结构：WDI 每个 (年龄组, 性别) 一个指标，34 次请求。
# 顺序就是从幼到老，画图时直接按这个顺序排，不用再排序。
AGE_GROUPS = [
    ("0–4", "0004"), ("5–9", "0509"), ("10–14", "1014"), ("15–19", "1519"),
    ("20–24", "2024"), ("25–29", "2529"), ("30–34", "3034"), ("35–39", "3539"),
    ("40–44", "4044"), ("45–49", "4549"), ("50–54", "5054"), ("55–59", "5559"),
    ("60–64", "6064"), ("65–69", "6569"), ("70–74", "7074"), ("75–79", "7579"),
    ("80+", "80UP"),
]
AGE_SEX = {"male": "MA", "female": "FE"}
# 三段人数：绝对人口（不是占比），用来画「劳动年龄见顶」那条线
BAND_SERIES = {
    "0-14": "SP.POP.0014.TO",
    "15-64": "SP.POP.1564.TO",
    "65+": "SP.POP.65UP.TO",
}
# 年龄结构种子：CI 每次全新 checkout 没有 .cache，而 WDI 这 34 个接口任一失败、
# 或各年龄组最新年份对不齐，都会让 pyramid 变成空 dict，页面上「性别结构」整段
# （男女年龄金字塔）随之消失。把一次抓全的快照纳入版本控制作为种子：缓存缺失时
# 先用它初始化，缓存抓取失败时回退到它，图就不会因外部接口抖动而丢。CI 抓到新鲜
# 数据后会回写这个种子（见 .github/workflows/deploy.yml）。
SEED = Path(__file__).resolve().parent.parent.parent / "data" / "population-age-seed.json"


# WDI 突发限流：短时间连打多个接口，从第 2~3 个起就返回 0 字节、挂到超时，
# 停一会儿又立刻恢复（实测单请求 1.6s、连打 8 个挂 6 个、间隔 5s 则 8/8 成功）。
# 所以这里做两层防护：全局节流（两次请求至少隔 MIN_INTERVAL 秒）+ 失败退避重试。
MIN_INTERVAL = 5.0          # 相邻请求最小间隔（秒），实测 5s 可稳定绕开限流
MAX_ATTEMPTS = 2            # 单次请求最多尝试次数（失败就回退种子，不长时间死磕）
_last_request_at = 0.0      # 模块级：上次发起请求的时间点


def _throttle() -> None:
    global _last_request_at
    wait = MIN_INTERVAL - (time.monotonic() - _last_request_at)
    if wait > 0:
        time.sleep(wait)
    _last_request_at = time.monotonic()


def _download(url: str, timeout: int = 15) -> str:
    """curl 优先、requests 兜底——这台机器上 requests 走系统代理会卡满超时。

    带节流与退避重试：WDI 对突发请求限流（0 字节挂到超时），连打 34 个年龄组
    接口时几乎必挂。每次请求前节流到 MIN_INTERVAL，失败后按 1s/2s 退避重试。
    """
    last_error = ""
    for attempt in range(MAX_ATTEMPTS):
        _throttle()
        try:
            out = subprocess.run(["curl", "-sS", "--max-time", str(timeout), url],
                                 capture_output=True, text=True, encoding="utf-8",
                                 errors="replace")
            if out.returncode == 0 and len(out.stdout) > 200:
                return out.stdout
            last_error = f"curl rc={out.returncode} size={len(out.stdout)}"
        except FileNotFoundError:
            try:
                r = requests.get(url, headers=_UA, timeout=timeout)
                r.raise_for_status()
                if len(r.text) > 200:
                    return r.text
                last_error = f"requests empty ({len(r.text)} bytes)"
            except Exception as exc:  # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"
        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(2 ** attempt)  # 1s, 2s 退避
    raise RuntimeError(f"WDI 请求失败（{MAX_ATTEMPTS} 次）：{url} · {last_error}")


def _rows(payload: str) -> list[dict]:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list) or len(data) < 2 or not data[1]:
        return []
    return data[1]


def _age_days(payload: dict) -> int:
    try:
        return (date.today() - date.fromisoformat(payload["updated"])).days
    except Exception:
        return 10**6


def _load_seed() -> Optional[dict]:
    """读取版本库内的年龄结构种子快照；损坏或缺失返回 None。"""
    if not SEED.exists():
        return None
    try:
        return json.loads(SEED.read_text(encoding="utf-8"))
    except Exception:
        return None


def fetch(cache_dir: Path, use_cache: bool = True, offline: bool = False,
          max_age_days: int = 180) -> dict:
    """返回 {"updated": ..., "series": {key: {year: value}}}，并登记缓存/降级状态。"""
    cache = Path(cache_dir)
    path = cache / "china_population.json"
    payload: Optional[dict] = None
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            payload = None

    if offline:
        out = payload or {"series": {}}
        meta = ({"source": "世界银行 WDI（离线本地缓存）", "cache": True}
                if payload else {"source": "none", "cache": False})
        return tag_meta("人口", "wdi", out, meta)[0]

    if payload and use_cache and _age_days(payload) <= max_age_days:
        return tag_meta("人口", "wdi", payload,
                        {"source": "世界银行 WDI（本地缓存）", "cache": True})[0]

    series: dict[str, dict[int, float]] = {}
    failures: list[str] = []
    for key, sid in SERIES.items():
        try:
            rows = _rows(_download(API.format(sid=sid)))
            if not rows:
                raise ValueError("接口无有效行")
            series[key] = {
                int(r["date"]): round(float(r["value"]), 3)
                for r in rows if r.get("value") is not None
            }
        except Exception as exc:
            failures.append(f"{key}: {type(exc).__name__}: {exc}")
    if not series:
        if payload:
            return tag_meta("人口", "wdi", payload, {
                "source": "世界银行 WDI（旧缓存）", "cache": True, "stale": True,
                "warning": "；".join(failures[:2]),
            })[0]
        raise RuntimeError("世界银行人口接口无有效返回，且无本地缓存")

    payload = {"updated": date.today().isoformat(),
               "source": "世界银行 WDI", "series": series}
    cache.mkdir(parents=True, exist_ok=True)
    write_json(path, payload)
    meta = {"source": "世界银行 WDI（实时）", "cache": False}
    if failures:
        meta.update({"stale": True, "warning": "部分序列失败；" + "；".join(failures[:2])})
    return tag_meta("人口", "wdi", payload, meta)[0]


def _series(sid: str, start: int = 2000) -> dict[int, float]:
    """单个指标 → {年份: 值}。API 模板里写死了 1960:2026，这里换掉起始年。"""
    url = API.format(sid=sid).replace("date=1960:2026", f"date={start}:2026")
    rows = _rows(_download(url))
    if not rows:
        raise ValueError("接口无有效行")
    return {int(r["date"]): float(r["value"]) for r in rows if r.get("value") is not None}


def fetch_age(cache_dir: Path, use_cache: bool = True, offline: bool = False,
              max_age_days: int = 180) -> dict:
    """年龄结构：分性别的 5 岁组人口（金字塔）+ 0-14 / 15-64 / 65+ 三段人数。

    34 个年龄组序列 + 3 个分段序列，请求多但每个都很小；结果单独缓存在
    china_population_age.json，跟主口径的 china_population.json 各存各的，
    主口径接口挂了也不影响结构图用旧缓存。
    """
    cache = Path(cache_dir)
    path = cache / "china_population_age.json"
    payload: Optional[dict] = None
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            payload = None
    # CI 全新 checkout 没有 .cache：用版本库内的种子兜底，避免 34 个接口全靠实时抓。
    # 种子只在缓存缺失时顶上，不会覆盖已有的新缓存。
    if payload is None:
        payload = _load_seed()

    if offline:
        out = payload or {"pyramid": {}, "bands": {}}
        meta = ({"source": "世界银行 WDI（离线本地缓存）", "cache": True}
                if payload else {"source": "none", "cache": False})
        return tag_meta("人口结构", "wdi", out, meta)[0]

    if payload and use_cache and _age_days(payload) <= max_age_days:
        return tag_meta("人口结构", "wdi", payload,
                        {"source": "世界银行 WDI（本地缓存）", "cache": True})[0]

    failures: list[str] = []
    age_map: dict[tuple[str, str], dict[int, float]] = {}
    for label, code in AGE_GROUPS:
        for sex, sex_code in AGE_SEX.items():
            try:
                age_map[(label, sex)] = _series(f"SP.POP.{code}.{sex_code}")
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{label}/{sex}: {type(exc).__name__}")
    bands: dict[str, dict[int, float]] = {}
    for band, sid in BAND_SERIES.items():
        try:
            bands[band] = _series(sid)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{band}: {type(exc).__name__}")

    # 只留最新一年 + 十年前：图上画最新年，正文里那句「和十年前比」用另一年
    ok_years = [y for y in (max(v) for v in age_map.values() if v)
                if all((label, sex) in age_map and y in age_map[(label, sex)]
                       for label, _ in AGE_GROUPS for sex in AGE_SEX)]
    pyramid: dict[str, list] = {}
    for y in ([max(ok_years), max(ok_years) - 10] if ok_years else []):
        pyramid[str(y)] = [
            {"age": label,
             "male": int(age_map[(label, "male")][y]),
             "female": int(age_map[(label, "female")][y])}
            for label, _ in AGE_GROUPS
        ]

    # pyramid 为空是硬失败：各年龄组最新年份对不齐时 ok_years 会空，但 bands 可能
    # 照样抓到——旧代码只在 pyramid 和 bands 都空时才回退，于是空 pyramid 被写进
    # 产物，年龄金字塔图整段消失。现在只要 pyramid 空就回退种子/旧缓存，绝不写空。
    if not pyramid:
        fallback = payload if payload and payload.get("pyramid") else None
        if fallback is None:
            fallback = _load_seed()
        if fallback and fallback.get("pyramid"):
            return tag_meta("人口结构", "wdi", fallback, {
                "source": "世界银行 WDI（旧缓存/种子）", "cache": True, "stale": True,
                "warning": "年龄结构抓取不全；" + "；".join(failures[:2]),
            })[0]
        raise RuntimeError("世界银行年龄结构接口无有效返回，且无本地缓存/种子")

    payload = {"updated": date.today().isoformat(),
               "source": "世界银行 WDI",
               "pyramid": pyramid,
               "bands": {k: {str(y): int(v) for y, v in s.items()} for k, s in bands.items()}}
    cache.mkdir(parents=True, exist_ok=True)
    write_json(path, payload)
    meta = {"source": "世界银行 WDI（实时）", "cache": False}
    if failures:
        meta.update({"stale": True, "warning": "部分序列失败；" + "；".join(failures[:3])})
    return tag_meta("人口结构", "wdi", payload, meta)[0]
