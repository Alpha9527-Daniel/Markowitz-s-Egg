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
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}


def _download(url: str, timeout: int = 30) -> str:
    """优先用 curl 抓。

    这台机器上 requests 走同一个系统代理会稳定 ReadTimeout（连试三次都卡满 20 秒），
    而 curl 走同一条隧道 1 秒就回来了——是 TLS/连接复用层面的事，不是网络不通。
    所以主路径用子进程 curl，requests 只作兜底。
    """
    try:
        # 不要加 -A：这台机器上带自定义 UA 的 curl 会卡满超时后 0 字节返回（rc=28），
        # 不带 UA 反而 1 秒就下来。FRED 对浏览器 UA 有限流。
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
    return r.text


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


def fetch_fred(sid: str, cache_dir: Path, use_cache: bool = True,
               offline: bool = False) -> pd.Series:
    """取一个 FRED 序列，返回 index=date 的 Series（单位 %）"""
    path = Path(cache_dir) / f"fred_{sid}.csv"
    if use_cache and _fresh(path, 7):
        cached = _read(path)
        if cached is not None and len(cached):
            return cached.set_index("date")["value"].dropna()

    if offline:
        cached = _read(path)
        return cached.set_index("date")["value"].dropna() if cached is not None else pd.Series(dtype=float)

    try:
        df = pd.read_csv(io.StringIO(_download(FRED_CSV.format(sid=sid))))
        df.columns = ["date", "value"]
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        # FRED 用 "." 表示当日无数据（节假日）
        df["value"] = pd.to_numeric(df["value"].replace(".", pd.NA), errors="coerce")
        df = df.dropna(subset=["date"]).sort_values("date")
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False, encoding="utf-8")
        return df.dropna(subset=["value"]).set_index("date")["value"]
    except Exception as exc:
        print(f"  [警告] FRED {sid} 抓取失败：{exc}")
        cached = _read(path)
        if cached is not None and len(cached):
            print(f"  [警告] 回退到本地缓存（{cached['date'].max():%Y-%m-%d}）")
            return cached.set_index("date")["value"].dropna()
        return pd.Series(dtype=float)


def fetch_cn_us_10y(cache_dir: Path, use_cache: bool = True,
                    offline: bool = False) -> pd.DataFrame:
    """中美 10Y 国债收益率，来自同一张配对表（同源同日）"""
    path = Path(cache_dir) / "cn_us_10y.csv"
    if use_cache and _fresh(path, 5):
        cached = _read(path)
        if cached is not None and len(cached):
            return cached

    if offline:
        cached = _read(path)
        return cached if cached is not None else pd.DataFrame()

    try:
        import akshare as ak

        df = ak.bond_zh_us_yield_em()
        out = pd.DataFrame({
            "date": pd.to_datetime(df["日期"], errors="coerce"),
            "cn10y": pd.to_numeric(df["中国国债收益率10年"], errors="coerce"),
            "us10y": pd.to_numeric(df["美国国债收益率10年"], errors="coerce"),
        }).dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path, index=False, encoding="utf-8")
        return out
    except Exception as exc:
        print(f"  [警告] 中美国债收益率抓取失败：{exc}")
        cached = _read(path)
        if cached is not None and len(cached):
            print(f"  [警告] 回退到本地缓存（{cached['date'].max():%Y-%m-%d}）")
            return cached
        return pd.DataFrame()


def fetch_cn_cpi(cache_dir: Path, use_cache: bool = True,
                 offline: bool = False) -> pd.Series:
    """中国 CPI 同比（月频），index 为月初日期"""
    path = Path(cache_dir) / "cn_cpi.csv"
    if use_cache and _fresh(path, 45):
        cached = _read(path)
        if cached is not None and len(cached):
            return cached.set_index("date")["cpi_yoy"].dropna()

    if offline:
        cached = _read(path)
        return cached.set_index("date")["cpi_yoy"].dropna() if cached is not None else pd.Series(dtype=float)

    try:
        import akshare as ak

        df = ak.macro_china_cpi()
        out = pd.DataFrame({
            "date": pd.to_datetime(df["月份"].str.replace("年", "-").str.replace("月份", ""),
                                   format="%Y-%m", errors="coerce"),
            "cpi_yoy": pd.to_numeric(df["全国-同比增长"], errors="coerce"),
        }).dropna(subset=["date"]).sort_values("date")
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path, index=False, encoding="utf-8")
        return out.set_index("date")["cpi_yoy"]
    except Exception as exc:
        print(f"  [警告] CPI 抓取失败：{exc}")
        cached = _read(path)
        return cached.set_index("date")["cpi_yoy"].dropna() if cached is not None else pd.Series(dtype=float)
