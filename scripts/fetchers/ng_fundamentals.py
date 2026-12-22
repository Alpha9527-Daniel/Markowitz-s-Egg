"""商品 · 天然气基本面：美国周度库存（EIA）+ 美国度日天气（NOAA CPC）。

两个都是免费公开源，都不需要商业数据终端：

1. EIA Weekly Natural Gas Storage Report（API v2）
   https://api.eia.gov/v2/natural-gas/stor/wkly/data/
   - 指标：地下储气库工作气量（Working Gas in Underground Storage），单位 BCF
   - 序列：R48 全美合计 + 五大区域（R31 东部 / R32 中西部 / R33 南中部 /
     R34 山地 / R35 太平洋）
   - 频率：周度（周五为截止日，下周四发布）
   - DEMO_KEY 可直接取数（约 10 次/小时）；如配置环境变量 EIA_API_KEY 则优先使用
     （在 EIA 官网免费注册即可），避免 GitHub Actions 共享出口 IP 时的限流。

2. NOAA CPC Degree Days（气候预测中心度日）
   https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/
   - HDD：UtilityGas.Heating.txt，按「公用燃气客户」加权的全美采暖度日
     （天然气取暖需求的最直接天气代理）
   - CDD：Population.Cooling.txt，按人口加权的全美制冷度日
     （夏季气电调峰需求的天气代理）
   - daily_data/{year}/ 给实际值；daily_forecasts_7day/{year}/{mm}/{dd}/ 给
     0000UTC 发布的未来 7 天预测。
   - 口径：CONUS（美国本土 48 州）行；度日 = Σ max(0, 65°F − 日均温)（HDD）
     或 Σ max(0, 日均温 − 65°F)（CDD）。

缓存：`ng_storage.csv`（宽表：date,total,east,...）与 `ng_weather.csv` /
`ng_weather_forecast.csv`（date,hdd,cdd），12 小时内复用；离线或失败回退旧缓存。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

import pandas as pd

CACHE_HOURS = 12
TIMEOUT = 30
ATTEMPTS = 2

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

EIA_URL = "https://api.eia.gov/v2/natural-gas/stor/wkly/data/"
NOAA_BASE = "https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted"

# 内部短名 → EIA series id；顺序即页面区域顺序
SERIES: dict[str, str] = {
    "total": "NW2_EPG0_SWO_R48_BCF",
    "east": "NW2_EPG0_SWO_R31_BCF",
    "midwest": "NW2_EPG0_SWO_R32_BCF",
    "south_central": "NW2_EPG0_SWO_R33_BCF",
    "mountain": "NW2_EPG0_SWO_R34_BCF",
    "pacific": "NW2_EPG0_SWO_R35_BCF",
}
STORAGE_COLS = ["date"] + list(SERIES)
WEATHER_COLS = ["date", "hdd", "cdd"]
FORECAST_COLS = ["date", "hdd", "cdd", "issue"]


def _download(url: str, timeout: int = TIMEOUT, attempts: int = ATTEMPTS) -> bytes:
    """curl 优先、requests 兜底；失败短暂等待后重试。"""
    last: Optional[Exception] = None
    for i in range(attempts):
        try:
            out = subprocess.run(
                ["curl", "-sS", "-L", "--max-time", str(timeout), "-A", UA, url],
                capture_output=True,
            )
            if out.returncode == 0 and len(out.stdout) > 20:
                return out.stdout
            last = RuntimeError(f"curl rc={out.returncode}")
        except FileNotFoundError:
            pass
        try:
            import requests

            r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
            r.raise_for_status()
            return r.content
        except Exception as exc:  # noqa: BLE001
            last = exc
        if i + 1 < attempts:
            time.sleep(1.5)
    raise RuntimeError(f"下载失败：{str(last)[:100]}")


def _fresh(path: Path, hours: float = CACHE_HOURS) -> bool:
    if not path.exists():
        return False
    return (datetime.now().timestamp() - path.stat().st_mtime) < hours * 3600


def _read_csv(path: Path, cols: list[str]) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, dtype={"date": str})
        if not len(df):
            return None
        return df if set(cols) <= set(df.columns) else None
    except Exception:  # noqa: BLE001
        return None


def fetch_storage(cache_dir: Path, use_cache: bool = True, offline: bool = False,
                  years: int = 5) -> tuple[pd.DataFrame, dict[str, Any]]:
    """抓取 EIA 周度库存（合计 + 五大区域）→ 宽表 DataFrame + meta。"""
    path = Path(cache_dir) / "ng_storage.csv"
    cached = _read_csv(path, STORAGE_COLS)
    if cached is not None and (offline or (use_cache and _fresh(path))):
        return cached, {"source": "EIA 周度库存（缓存）", "cache": True}
    if offline:
        if cached is not None:
            return cached, {"source": "EIA 周度库存（旧缓存）", "cache": True, "stale": True}
        return pd.DataFrame(columns=STORAGE_COLS), {"source": "none", "cache": True,
                                                    "stale": True}

    api_key = (os.getenv("EIA_API_KEY") or "").strip() or "DEMO_KEY"
    start = f"{datetime.now().year - years}-01-01"
    params: list[tuple[str, str]] = [
        ("api_key", api_key),
        ("frequency", "weekly"),
        ("data[0]", "value"),
    ]
    params += [("facets[series][]", code) for code in SERIES.values()]
    params += [
        ("start", start),
        ("sort[0][column]", "period"),
        ("sort[0][direction]", "asc"),
        ("length", "2000"),
    ]
    try:
        raw = _download(EIA_URL + "?" + urlencode(params), timeout=TIMEOUT)
        if raw.lstrip().startswith(b"<"):
            raise ValueError("EIA 返回 HTML（可能被限流或参数被拒）")
        js = json.loads(raw.decode("utf-8"))
        rows = (js.get("response") or {}).get("data") or []
        if not rows:
            raise ValueError("EIA 返回空数据")
        df = pd.DataFrame(rows)
        rev = {v: k for k, v in SERIES.items()}
        df["key"] = df["series"].map(rev)
        df = df[df["key"].notna()].copy()
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        df["date"] = pd.to_datetime(df["period"], errors="coerce")
        df = df.dropna(subset=["date", "value"])
        wide = (
            df.pivot_table(index="date", columns="key", values="value", aggfunc="last")
            .reindex(columns=list(SERIES))
            .sort_index()
            .reset_index()
        )
        wide["date"] = wide["date"].dt.strftime("%Y-%m-%d")
        wide = wide.dropna(subset=["total"]).reset_index(drop=True)
        if len(wide) < 100:
            raise ValueError(f"库存历史过短（{len(wide)} 周）")
        path.parent.mkdir(parents=True, exist_ok=True)
        wide[STORAGE_COLS].to_csv(path, index=False, encoding="utf-8")
        print(f"  [天然气库存] {len(wide)} 周，截至 {wide['date'].iloc[-1]}"
              f"（{wide['total'].iloc[-1]:.0f} BCF）")
        return wide[STORAGE_COLS], {"source": "EIA Weekly Natural Gas Storage · API v2",
                                    "cache": False}
    except Exception as exc:  # noqa: BLE001
        if cached is not None:
            return cached, {"source": "EIA 周度库存（旧缓存）", "cache": True,
                            "stale": True, "warning": str(exc)[:100]}
        return pd.DataFrame(columns=STORAGE_COLS), {"source": "none", "cache": False,
                                                    "warning": str(exc)[:100]}


def _parse_noaa(text: str) -> pd.DataFrame:
    """解析 NOAA CPC 度日文本：表头 Region|YYYYMMDD|...，取 CONUS 行。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    head_idx = next((i for i, ln in enumerate(lines) if ln.startswith("Region|")), None)
    if head_idx is None:
        raise ValueError("NOAA 文件缺少 Region 表头")
    header = lines[head_idx].split("|")
    dates = []
    for h in header[1:]:
        h = h.strip()
        if len(h) == 8 and h.isdigit():
            dates.append(pd.Timestamp(datetime.strptime(h, "%Y%m%d")))
    if not dates:
        raise ValueError("NOAA 表头没有日期")
    row = None
    for ln in lines[head_idx + 1:]:
        parts = [p.strip() for p in ln.split("|")]
        if parts and parts[0].upper() == "CONUS":
            row = parts
            break
    if row is None:
        raise ValueError("NOAA 文件缺少 CONUS 行")
    vals = pd.to_numeric(pd.Series(row[1:1 + len(dates)]), errors="coerce")
    out = pd.DataFrame({"date": dates, "value": vals.values}).dropna()
    return out


def _fetch_noaa_series(year: int, kind: str) -> pd.DataFrame:
    fname = "UtilityGas.Heating.txt" if kind == "hdd" else "Population.Cooling.txt"
    url = f"{NOAA_BASE}/daily_data/{year}/{fname}"
    return _parse_noaa(_download(url).decode("utf-8", "replace")).rename(
        columns={"value": kind})


def _fetch_noaa_forecast(day: date) -> pd.DataFrame:
    base = f"{NOAA_BASE}/daily_forecasts_7day/{day.year}/{day.month:02d}/{day.day:02d}"
    hdd = _parse_noaa(_download(base + "/UtilityGas.Heating.txt").decode(
        "utf-8", "replace")).rename(columns={"value": "hdd"})
    cdd = _parse_noaa(_download(base + "/Population.Cooling.txt").decode(
        "utf-8", "replace")).rename(columns={"value": "cdd"})
    out = hdd.merge(cdd, on="date", how="outer").sort_values("date").reset_index(drop=True)
    out["issue"] = day.strftime("%Y-%m-%d")
    return out


def fetch_weather(cache_dir: Path, use_cache: bool = True, offline: bool = False,
                  years: int = 5, today: Optional[date] = None
                  ) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """抓取 NOAA 度日（近 N 年 + 今年）与最新 7 天预测 → 两张表 + meta。"""
    cache_dir = Path(cache_dir)
    hist_path = cache_dir / "ng_weather.csv"
    fc_path = cache_dir / "ng_weather_forecast.csv"
    cached_h = _read_csv(hist_path, WEATHER_COLS)
    cached_f = _read_csv(fc_path, FORECAST_COLS)
    if cached_h is not None and (offline or (use_cache and _fresh(hist_path))):
        fc = cached_f if cached_f is not None else pd.DataFrame(columns=FORECAST_COLS)
        return cached_h, fc, {"source": "NOAA CPC 度日（缓存）", "cache": True}
    if offline:
        if cached_h is not None:
            fc = cached_f if cached_f is not None else pd.DataFrame(columns=FORECAST_COLS)
            return cached_h, fc, {"source": "NOAA CPC 度日（旧缓存）", "cache": True,
                                  "stale": True}
        return (pd.DataFrame(columns=WEATHER_COLS), pd.DataFrame(columns=FORECAST_COLS),
                {"source": "none", "cache": True, "stale": True})

    today = today or date.today()
    errors: list[str] = []
    parts: list[pd.DataFrame] = []
    for yr in range(today.year - years, today.year + 1):
        try:
            h = _fetch_noaa_series(yr, "hdd")
            c = _fetch_noaa_series(yr, "cdd")
            merged = h.merge(c, on="date", how="outer").sort_values("date")
            if not merged.empty:
                parts.append(merged)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{yr}: {str(exc)[:60]}")

    if not parts:
        if cached_h is not None:
            fc = cached_f if cached_f is not None else pd.DataFrame(columns=FORECAST_COLS)
            return cached_h, fc, {"source": "NOAA CPC 度日（旧缓存）", "cache": True,
                                  "stale": True, "warning": "；".join(errors[:2])}
        return (pd.DataFrame(columns=WEATHER_COLS), pd.DataFrame(columns=FORECAST_COLS),
                {"source": "none", "cache": False, "warning": "；".join(errors[:2])})

    daily = (pd.concat(parts, ignore_index=True)
               .drop_duplicates("date", keep="last")
               .sort_values("date")
               .reset_index(drop=True))
    daily["date"] = pd.to_datetime(daily["date"]).dt.strftime("%Y-%m-%d")
    daily = daily[WEATHER_COLS]
    if len(daily) < 300:
        errors.append(f"历史仅 {len(daily)} 天")

    forecast = None
    for back in range(0, 7):
        day = today - timedelta(days=back)
        try:
            forecast = _fetch_noaa_forecast(day)
            break
        except Exception as exc:  # noqa: BLE001
            errors.append(f"预测 {day:%m-%d}: {str(exc)[:50]}")
    if forecast is None or forecast.empty:
        forecast = (cached_f if cached_f is not None
                    else pd.DataFrame(columns=FORECAST_COLS))
        if not forecast.empty:
            errors.append("预测沿用旧缓存")
    else:
        forecast["date"] = pd.to_datetime(forecast["date"]).dt.strftime("%Y-%m-%d")
        forecast = forecast[FORECAST_COLS]

    cache_dir.mkdir(parents=True, exist_ok=True)
    daily.to_csv(hist_path, index=False, encoding="utf-8")
    if not forecast.empty:
        forecast.to_csv(fc_path, index=False, encoding="utf-8")
    print(f"  [天然气天气] 度日 {len(daily)} 天，截至 {daily['date'].iloc[-1]}；"
          f"预测 {forecast['date'].iloc[0] if len(forecast) else '-'} ~ "
          f"{forecast['date'].iloc[-1] if len(forecast) else '-'}")
    meta: dict[str, Any] = {"source": "NOAA CPC Degree Days（燃气加权 HDD / 人口加权 CDD）",
                            "cache": False}
    if errors:
        meta["warning"] = "；".join(errors[:2])
        meta["stale"] = True
    return daily, forecast, meta
