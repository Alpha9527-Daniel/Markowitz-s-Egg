"""
限售股解禁数据。

三个来源，各管一段，别混：

1. 按日汇总（东财 datacenter `stock_restricted_release_summary_em`）
   字段：当日解禁家数、解禁数量、实际解禁市值、沪深300 指数与当日涨跌幅。
   这是月度趋势图的主数据。

2. 逐只明细（同一个库的 `stock_restricted_release_detail_em`）
   字段：股票、限售股类型、解禁数量、实际解禁市值、占解禁前流通市值比例、
   解禁前 20 日 / 解禁后 20 日涨跌幅。这是页面下方那张个股表。

3. 指数日线（新浪 `index_zh_daily_sina`）
   为什么不用东财行情：push2 那台机器对高频请求限流很凶，触发了要等 5–40 分钟，
   一次要 4 个指数很容易踩到。新浪日线稳定、不要 token，只是字段少（只有 OHLCV）。

坑：汇总接口单次最多返回 500 行，6 年一把抓只会给前 500 行（约两年），
所以按年切片再拼接——每年约 250 行，不会截断。
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path

import akshare as ak
import pandas as pd

# 汇总从哪一年开始攒：5 年月度图 + 12 个月对照，2019 起足够
START_YEAR = 2019
# 缓存有效期（小时）。解禁日历是提前公告的，一天刷一次就够
CACHE_HOURS = 6
# 指数缓存久一点：月末收盘价不会变
INDEX_CACHE_HOURS = 12

SUMMARY_COLS = ["date", "count", "shares", "actual_shares", "market_value", "hs300", "hs300_chg"]

INDEXES = {
    "hs300": "sh000300",
    "sse": "sh000001",
    "cyb": "sz399006",
    "csi500": "sh000905",
}

INDEX_NAMES = {
    "hs300": "沪深300",
    "sse": "上证综指",
    "cyb": "创业板指",
    "csi500": "中证500",
}


def _load_cache(path: Path, parse: str = "date") -> pd.DataFrame | None:
    if not path.exists():
        return None
    try:
        return pd.read_csv(path, parse_dates=[parse])
    except Exception:
        return None


def _save_cache(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")


def _fresh(path: Path, hours: float) -> bool:
    if not path.exists():
        return False
    age = datetime.now().timestamp() - path.stat().st_mtime
    return age < hours * 3600


def _num(series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _norm_summary(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({
        "date": pd.to_datetime(df["解禁时间"], errors="coerce"),
        "count": _num(df["当日解禁股票家数"]),
        "shares": _num(df["解禁数量"]),
        "actual_shares": _num(df["实际解禁数量"]),
        "market_value": _num(df["实际解禁市值"]),
        "hs300": _num(df["沪深300指数"]),
        "hs300_chg": _num(df["沪深300指数涨跌幅"]),
    })
    return out.dropna(subset=["date"]).sort_values("date")


def fetch_unlock_summary(
    cache_dir: Path, use_cache: bool = True, offline: bool = False
) -> tuple[pd.DataFrame, dict]:
    """按日解禁汇总，返回 date / count / shares / market_value / hs300_chg。"""
    path = Path(cache_dir) / "summary.csv"
    cached = _load_cache(path)

    if offline:
        if cached is not None and len(cached):
            return cached, {"source": "解禁汇总（本地缓存）", "cache": True}
        return pd.DataFrame(columns=SUMMARY_COLS), {"source": "none", "cache": False}

    if use_cache and cached is not None and len(cached) > 100 and _fresh(path, CACHE_HOURS):
        return cached, {"source": "东财解禁汇总（本地缓存）", "cache": True}

    frames: list[pd.DataFrame] = []
    this_year = datetime.now().year
    for year in range(START_YEAR, this_year + 1):
        df = None
        for attempt in range(2):
            try:
                df = ak.stock_restricted_release_summary_em(
                    symbol="全部股票",
                    start_date=f"{year}0101",
                    end_date=f"{year}1231",
                )
                break
            except Exception as exc:  # 单年失败不该毁掉整条管线
                if attempt == 0:
                    time.sleep(0.8)
                else:
                    print(f"  [warn] 解禁汇总 {year} 年抓取失败：{type(exc).__name__} {exc}")
        if df is not None and len(df):
            frames.append(_norm_summary(df))
        time.sleep(0.25)

    if not frames:
        if cached is not None and len(cached):
            return cached, {"source": "东财解禁汇总（旧缓存兜底）", "cache": True}
        return pd.DataFrame(columns=SUMMARY_COLS), {"source": "none", "cache": False}

    out = (pd.concat(frames, ignore_index=True)
             .drop_duplicates(subset=["date"])
             .sort_values("date")
             .reset_index(drop=True))
    _save_cache(path, out)
    return out, {"source": "东财限售解禁统计（按年分片）", "cache": False}


def fetch_unlock_detail(
    cache_dir: Path,
    start: str,
    end: str,
    use_cache: bool = True,
    offline: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """逐只解禁明细。缓存需完全覆盖 [start, end] 才复用，否则重抓。"""
    path = Path(cache_dir) / "detail.csv"
    cached = _load_cache(path)
    s, e = pd.to_datetime(start), pd.to_datetime(end)

    if cached is not None and len(cached):
        covered = cached["date"].min() <= s and cached["date"].max() >= e
        if (offline or (use_cache and covered and _fresh(path, CACHE_HOURS))):
            return cached, {"source": "解禁明细（本地缓存）", "cache": True}
        if offline:
            return cached, {"source": "解禁明细（旧缓存兜底）", "cache": True}

    raw = ak.stock_restricted_release_detail_em(
        start_date=s.strftime("%Y%m%d"), end_date=e.strftime("%Y%m%d")
    )
    out = pd.DataFrame({
        "date": pd.to_datetime(raw["解禁时间"], errors="coerce"),
        "code": raw["股票代码"].astype(str).str.zfill(6),
        "name": raw["股票简称"].astype(str),
        "type": raw["限售股类型"].astype(str),
        "shares": _num(raw["实际解禁数量"]),
        "market_value": _num(raw["实际解禁市值"]),
        "ratio": _num(raw["占解禁前流通市值比例"]),
        "pre20": _num(raw["解禁前20日涨跌幅"]),
        "post20": _num(raw["解禁后20日涨跌幅"]),
    }).dropna(subset=["date"]).sort_values(["date", "market_value"], ascending=[True, False])

    if len(out):
        _save_cache(path, out.reset_index(drop=True))
        return out.reset_index(drop=True), {"source": "东财限售解禁明细", "cache": False}

    if cached is not None and len(cached):
        return cached, {"source": "解禁明细（旧缓存兜底）", "cache": True}
    return out, {"source": "none", "cache": False}


def fetch_index_close(
    cache_dir: Path,
    key: str,
    use_cache: bool = True,
    offline: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """指数日线收盘（新浪）。返回 date / close。"""
    symbol = INDEXES[key]
    path = Path(cache_dir) / f"index_{key}.csv"
    cached = _load_cache(path)

    if offline and cached is not None:
        return cached, {"source": "新浪指数（本地缓存）", "cache": True}

    stale = False
    if cached is not None and len(cached):
        last = cached["date"].max()
        stale = (pd.Timestamp.now().normalize() - last).days > 4
    if use_cache and cached is not None and len(cached) and not stale and _fresh(path, INDEX_CACHE_HOURS):
        return cached, {"source": "新浪指数（本地缓存）", "cache": True}

    df = ak.index_zh_daily_sina(symbol=symbol)
    out = pd.DataFrame({
        "date": pd.to_datetime(df["date"], errors="coerce"),
        "close": pd.to_numeric(df["close"], errors="coerce"),
    }).dropna().sort_values("date").reset_index(drop=True)

    if len(out):
        _save_cache(path, out)
        return out, {"source": f"新浪 {INDEX_NAMES[key]} 日线", "cache": False}

    if cached is not None and len(cached):
        return cached, {"source": "新浪指数（旧缓存兜底）", "cache": True}
    return out, {"source": "none", "cache": False}


def fetch_indexes(
    cache_dir: Path, use_cache: bool = True, offline: bool = False
) -> tuple[dict[str, pd.DataFrame], dict]:
    """四个指数的日线收盘。"""
    out: dict[str, pd.DataFrame] = {}
    meta: dict[str, str] = {}
    for key in INDEXES:
        try:
            df, m = fetch_index_close(cache_dir, key, use_cache=use_cache, offline=offline)
            out[key] = df
            meta[key] = m.get("source", "")
        except Exception as exc:
            print(f"  [warn] 指数 {key} 抓取失败：{type(exc).__name__} {exc}")
            time.sleep(0.5)
    return out, meta


def detail_window(horizon_days: int = 120, past_days: int = 30) -> tuple[str, str]:
    """明细要覆盖的日期区间。

    抓 120 天而不是页面展示的 30 天：统计里要算「未来 90 天」的解禁规模，
    只抓 45 天会让 90 天口径被窗口截断（实际变成 45 天），数字对不上。
    """
    today = datetime.now()
    return ((today - timedelta(days=past_days)).strftime("%Y%m%d"),
            (today + timedelta(days=horizon_days)).strftime("%Y%m%d"))
