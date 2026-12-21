"""美债实际利率与中国 10Y 利率

FRED 的 CSV 直出（免 key、免注册）给两个关键序列：
  DFII10  10 年期 TIPS 实际利率——全球资产定价的实际锚
  T10YIE  10 年期盈亏平衡通胀（= 名义 − 实际），用来拆开「利率上行是通胀还是真实利率」

中国 10Y 用 akshare 的中美国债收益率**配对**数据：同一张表、同一天、同一个收盘时点。
不拿 FRED 的 DGS10 去对 akshare 的中国 10Y——两个市场收盘差了十几个小时，
硬对齐会让利差出现十几 bp 的假跳空。

中国 CPI 用来近似中国实际利率（中国没有 TIPS，只能拿 10Y 减当期 CPI，粗但方向对）。
"""
from __future__ import annotations

import io
import subprocess
import time
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

try:
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}


def _download(url: str, timeout: int = 15, attempts: int = 2) -> str:
    """优先用 curl 抓；requests 只作兜底；失败短暂退避再试一次。

    FRED 偶发连接超时（CI 上更常见），一次失败就放弃会在冷缓存时直接记「缺失」。
    每轮 curl + requests 各自 timeout，总耗时上限与原来单轮 30s×2 大致持平。
    """
    last_exc: Optional[Exception] = None
    for i in range(attempts):
        try:
            try:
                out = subprocess.run(
                    ["curl", "-sS", "--max-time", str(timeout), url],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                )
                if out.returncode == 0 and len(out.stdout) > 1000:
                    return out.stdout
            except FileNotFoundError:
                pass

            r = requests.get(url, headers=_UA, timeout=timeout)
            r.raise_for_status()
            if len(r.text) > 1000:
                return r.text
            last_exc = ValueError(f"FRED 返回过短（{len(r.text)} 字节）")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
        if i < attempts - 1:
            time.sleep(2)
    raise last_exc or RuntimeError("FRED 下载失败")


def _fresh(path: Path, max_age_days: int) -> bool:
    if not path.exists():
        return False
    try:
        df = pd.read_csv(path)
        last = pd.to_datetime(df["date"]).max()
        return bool((pd.Timestamp.today().normalize() - last).days <= max_age_days)
    except Exception:
        return False


def _read(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        return pd.read_csv(path, parse_dates=["date"])
    except Exception:
        return None


def _series_meta(name: str, cached: bool, stale: bool = False,
                 warning: str = "", source: str = "") -> dict:
    meta = {"source": source, "cache": cached}
    if stale:
        meta.update({"stale": True, "warning": warning})
    return meta


def fetch_fred(sid: str, cache_dir: Path, use_cache: bool = True,
               offline: bool = False) -> pd.Series:
    """取一个 FRED 序列，返回 index=date 的 Series（单位 %）"""
    path = Path(cache_dir) / f"fred_{sid}.csv"
    cached = _read(path)

    if offline:
        if cached is not None and len(cached):
            series = cached.set_index("date")["value"].dropna()
            tag_meta("全球利率", sid, series,
                     _series_meta(sid, True, source=f"FRED {sid}（离线本地缓存）"))
            return series
        empty = pd.Series(dtype=float)
        tag_meta("全球利率", sid, empty, {"source": "none", "cache": False})
        return empty

    if use_cache and _fresh(path, 7) and cached is not None and len(cached):
        series = cached.set_index("date")["value"].dropna()
        tag_meta("全球利率", sid, series,
                 _series_meta(sid, True, source=f"FRED {sid}（本地缓存）"))
        return series

    try:
        df = pd.read_csv(io.StringIO(_download(FRED_CSV.format(sid=sid))))
        df.columns = ["date", "value"]
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df["value"] = pd.to_numeric(df["value"].replace(".", pd.NA), errors="coerce")
        df = df.dropna(subset=["date"]).sort_values("date")
        if df.empty:
            raise ValueError(f"FRED {sid} 返回空表")
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False, encoding="utf-8")
        series = df.dropna(subset=["value"]).set_index("date")["value"]
        tag_meta("全球利率", sid, series,
                 _series_meta(sid, False, source=f"FRED {sid}（实时）"))
        return series
    except Exception as exc:
        if cached is not None and len(cached):
            series = cached.set_index("date")["value"].dropna()
            tag_meta("全球利率", sid, series,
                     _series_meta(sid, True, True, str(exc), f"FRED {sid}（旧缓存）"))
            return series
        empty = pd.Series(dtype=float)
        tag_meta("全球利率", sid, empty,
                 _series_meta(sid, True, True, f"{type(exc).__name__}: {exc}", "旧缓存回退失败"))
        return empty


def fetch_cn_us_10y(cache_dir: Path, use_cache: bool = True,
                    offline: bool = False) -> pd.DataFrame:
    """中美 10Y 国债收益率，来自同一张配对表（同源同日）"""
    path = Path(cache_dir) / "cn_us_10y.csv"
    cached = _read(path)
    name = "cn_us_10y"

    if offline:
        out = cached if cached is not None else pd.DataFrame()
        tag_meta("全球利率", name, out,
                 _series_meta(name, out is cached and cached is not None,
                              source="中美国债收益率（离线本地缓存）" if cached is not None else "none"))
        return out

    if use_cache and _fresh(path, 5) and cached is not None and len(cached):
        tag_meta("全球利率", name, cached,
                 _series_meta(name, True, source="中美国债收益率（本地缓存）"))
        return cached

    try:
        import akshare as ak

        df = ak.bond_zh_us_yield_em()
        out = pd.DataFrame({
            "date": pd.to_datetime(df["日期"], errors="coerce"),
            "cn10y": pd.to_numeric(df["中国国债收益率10年"], errors="coerce"),
            "us10y": pd.to_numeric(df["美国国债收益率10年"], errors="coerce"),
        }).dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
        if out.empty:
            raise ValueError("中美国债收益率接口返回空表")
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path, index=False, encoding="utf-8")
        tag_meta("全球利率", name, out,
                 _series_meta(name, False, source="中美国债收益率（实时）"))
        return out
    except Exception as exc:
        if cached is not None and len(cached):
            tag_meta("全球利率", name, cached,
                     _series_meta(name, True, True, str(exc), "中美国债收益率（旧缓存）"))
            return cached
        empty = pd.DataFrame()
        tag_meta("全球利率", name, empty,
                 _series_meta(name, True, True, f"{type(exc).__name__}: {exc}", "旧缓存回退失败"))
        return empty


def fetch_cn_cpi(cache_dir: Path, use_cache: bool = True,
                 offline: bool = False) -> pd.Series:
    """中国 CPI 同比（月频），index 为月初日期"""
    path = Path(cache_dir) / "cn_cpi.csv"
    cached = _read(path)
    name = "cn_cpi"

    if offline:
        series = (cached.set_index("date")["cpi_yoy"].dropna()
                  if cached is not None and "cpi_yoy" in cached else pd.Series(dtype=float))
        tag_meta("全球利率", name, series,
                 _series_meta(name, True, source="中国 CPI（离线本地缓存）" if cached is not None else "none"))
        return series

    if use_cache and _fresh(path, 45) and cached is not None and len(cached):
        series = cached.set_index("date")["cpi_yoy"].dropna()
        tag_meta("全球利率", name, series,
                 _series_meta(name, True, source="中国 CPI（本地缓存）"))
        return series

    try:
        import akshare as ak

        df = ak.macro_china_cpi()
        out = pd.DataFrame({
            "date": pd.to_datetime(df["月份"].str.replace("年", "-").str.replace("月份", ""),
                                   format="%Y-%m", errors="coerce"),
            "cpi_yoy": pd.to_numeric(df["全国-同比增长"], errors="coerce"),
        }).dropna(subset=["date"]).sort_values("date")
        if out.empty:
            raise ValueError("CPI 接口返回空表")
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path, index=False, encoding="utf-8")
        series = out.set_index("date")["cpi_yoy"].dropna()
        tag_meta("全球利率", name, series,
                 _series_meta(name, False, source="中国 CPI（实时）"))
        return series
    except Exception as exc:
        if cached is not None and "cpi_yoy" in cached:
            series = cached.set_index("date")["cpi_yoy"].dropna()
            tag_meta("全球利率", name, series,
                     _series_meta(name, True, True, str(exc), "中国 CPI（旧缓存）"))
            return series
        empty = pd.Series(dtype=float)
        tag_meta("全球利率", name, empty,
                 _series_meta(name, True, True, f"{type(exc).__name__}: {exc}", "旧缓存回退失败"))
        return empty
