"""进出口：海关总署月度数据（AKShare 东财通道）。

口径与单位：
  · 「当月出口额-金额」单位是千美元（2008-06 的 121,179,554 = 1211.8 亿美元），
    页面上的顺差统一换成亿美元，别把千美元当美元印出去；
  · 同比是海关自己公布的当月同比，不再自己算（海关调过基期，自算会差 0.1–0.3pt）；
  · 1、2 月合并发布是常态，序列里会出现单月缺口，画图时按有数据的月份连。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import akshare as ak
import pandas as pd

COLUMNS = ["月份", "当月出口额-金额", "当月出口额-同比增长", "当月进口额-金额",
           "当月进口额-同比增长", "累计出口额-同比增长", "累计进口额-同比增长"]


def _parse_month(s) -> pd.Timestamp:
    m = re.search(r"(\d{4})年(\d{1,2})月", str(s))
    return pd.Timestamp(f"{m.group(1)}-{m.group(2)}-01") if m else pd.NaT


def _load(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, parse_dates=["date"])
        return df if len(df) else None
    except Exception:
        return None


def fetch(cache_dir: Path, use_cache: bool = True, offline: bool = False,
          max_age_days: int = 20) -> tuple[pd.DataFrame, dict]:
    """返回 (date, export_usd, import_usd, export_yoy, import_yoy, cum_export_yoy, cum_import_yoy) 升序表。

    金额单位统一换成亿美元。
    """
    cache = Path(cache_dir)
    path = cache / "customs.csv"
    empty = pd.DataFrame(columns=["date", "export", "import", "export_yoy",
                                  "import_yoy", "cum_export_yoy", "cum_import_yoy"])

    cached = _load(path) if (use_cache or offline) else None
    if cached is not None:
        age = (pd.Timestamp.today().normalize() - cached["date"].max()).days
        if offline or age <= max_age_days:
            return cached, {"source": "海关总署进出口（本地缓存）", "cache": True}
    if offline:
        return (cached if cached is not None else empty), {"source": "none", "cache": False}

    try:
        raw = ak.macro_china_customs_trade()
    except Exception as exc:  # noqa: BLE001
        if cached is not None:
            print(f"  ⚠️ 进出口抓取失败，沿用本地缓存：{exc}")
            return cached, {"source": "海关总署进出口（本地缓存）", "cache": True}
        raise

    df = pd.DataFrame({
        "date": raw["月份"].apply(_parse_month),
        # 千美元 → 亿美元
        "export": pd.to_numeric(raw["当月出口额-金额"], errors="coerce") / 1e5,
        "import": pd.to_numeric(raw["当月进口额-金额"], errors="coerce") / 1e5,
        "export_yoy": pd.to_numeric(raw["当月出口额-同比增长"], errors="coerce"),
        "import_yoy": pd.to_numeric(raw["当月进口额-同比增长"], errors="coerce"),
        "cum_export_yoy": pd.to_numeric(raw["累计出口额-同比增长"], errors="coerce"),
        "cum_import_yoy": pd.to_numeric(raw["累计进口额-同比增长"], errors="coerce"),
    }).dropna(subset=["date"]).sort_values("date").reset_index(drop=True)

    cache.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")
    return df, {"source": "海关总署进出口（东财）", "cache": False}
