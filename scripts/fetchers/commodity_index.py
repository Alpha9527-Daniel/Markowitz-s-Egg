"""
商品指数采集：给普林格模型补上「商品轴」

两条序列，各有各的用处，不混用、不拼接：

  中证商品期货指数（100001.CCI）
    期货口径、可投资、点位可交易，但只有 2022-11 以来不到四年的历史。
    用来判断当下商品的方向与位置。

  大宗商品价格指数（东方财富 / 生意社口径）
    现货价格口径，2011-12 起日频，是本模型里唯一能覆盖完整周期（含
    2015-2016 与 2020 两轮商品底）的商品序列。普林格原口径用的 CRB
    也是价格指数，所以长历史判断走这一条。

两条序列的绝对点位不可比，只比方向：6 个月动量的符号。
"""
from __future__ import annotations

import warnings
from pathlib import Path

import pandas as pd

warnings.filterwarnings("ignore")

CACHE_NAME = "commodity_index"


def _cache_dir(cache_dir: str | Path) -> Path:
    p = Path(cache_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def fetch_ccidx(use_cache: bool = True, cache_dir: str = ".cache/data/commodity_index_cache") -> pd.DataFrame:
    """中证商品期货指数（日频，2022-11 起）"""
    cache = _cache_dir(cache_dir) / "ccidx.csv"
    if use_cache and cache.exists():
        df = pd.read_csv(cache, parse_dates=["日期"])
        if not df.empty:
            return df

    import akshare as ak

    raw = ak.futures_index_ccidx(symbol="中证商品期货指数")
    df = raw[["日期", "收盘点位"]].rename(columns={"收盘点位": "收盘"})
    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.dropna(subset=["日期"]).sort_values("日期").reset_index(drop=True)
    df.to_csv(cache, index=False, encoding="utf-8-sig")
    return df


def fetch_spot_price_index(use_cache: bool = True, cache_dir: str = ".cache/data/commodity_index_cache") -> pd.DataFrame:
    """大宗商品价格指数（日频，2011-12 起）"""
    cache = _cache_dir(cache_dir) / "spot_price.csv"
    if use_cache and cache.exists():
        df = pd.read_csv(cache, parse_dates=["日期"])
        if not df.empty:
            return df

    import akshare as ak

    raw = ak.macro_china_commodity_price_index()
    df = raw[["日期", "最新值"]].rename(columns={"最新值": "收盘"})
    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.dropna(subset=["日期", "收盘"]).sort_values("日期").reset_index(drop=True)
    df.to_csv(cache, index=False, encoding="utf-8-sig")
    return df


def to_monthly(df: pd.DataFrame) -> pd.Series:
    """日频取月末值，得到月度序列"""
    if df.empty:
        return pd.Series(dtype="float64")
    s = df.set_index("日期")["收盘"].astype(float)
    return s.resample("MS").last().dropna()


def fetch_all(use_cache: bool = True) -> dict:
    """返回 {'ccidx': 日频DF, 'spot': 日频DF}"""
    result = {}
    for key, fn in (("ccidx", fetch_ccidx), ("spot", fetch_spot_price_index)):
        try:
            df = fn(use_cache=use_cache)
            result[key] = df
            print(f"  [商品指数] {key}: {len(df)} 条，截至 {df['日期'].iloc[-1]:%Y-%m-%d}")
        except Exception as e:  # 单条失败不影响另一条
            print(f"  [商品指数] {key} 获取失败: {type(e).__name__} {e}")
            result[key] = pd.DataFrame(columns=["日期", "收盘"])
    return result


if __name__ == "__main__":
    data = fetch_all(use_cache=False)
    for k, df in data.items():
        s = to_monthly(df)
        if s.empty:
            continue
        print(k, "月度", len(s), "最新", round(float(s.iloc[-1]), 2),
              "6M动量", round(float(s.iloc[-1] / s.iloc[-7] - 1) * 100, 1), "%")
