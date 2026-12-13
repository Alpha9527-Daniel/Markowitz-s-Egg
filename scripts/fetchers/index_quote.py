"""指数行情：四个宽基指数的当日 1 分钟分时 + 近 90 日日线。

用途是权益概览顶部的「指数速览」卡片与各自的分时详情页，口径要能一眼对上
行情软件，所以只在两个量上做取舍：分时取 1 分钟收盘（不做 5 分钟聚合），
日线取不复权原始值（指数无复权概念）。

数据源选新浪，不碰东财 push2：
- 指数分时：`stock_zh_a_hist_min_sina`（1 分钟，返回最近约 8 个交易日，取最后一天）
- 指数日线：`index_zh_daily_sina`（全历史，这里只留近 90 个交易日）
东财 push2 在我们这台机器上极容易触发限流（个股诊断已踩过），指数分钟线更是
高频接口，统一用新浪可以避免「卡片有数据、详情图空着」的半失败状态。

坑：
- 新浪分时的 symbol 必须带市场前缀（sh000001 / sz399006），且 000688 在沪市。
- 分时最后一根是 15:00 收盘集合竞价，成交量异常大，属正常，不要当脏数据剔除。
- 昨收不能取「分时前一天最后一根」，要看日线里严格早于分时交易日的最后一根；
  节假日/周末跑批时两者会差好几天。
- 盘中运行时最后一天就是今天，收盘后才稳定；卡片标注「数据截至」以免误读。
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import akshare as ak
import pandas as pd

try:
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

CACHE_HOURS = 6
DAILY_KEEP = 90

# 固定四个宽基，顺序即卡片顺序：上证 → 沪深300 → 创业板 → 科创50。
INDEXES: list[dict[str, str]] = [
    {"key": "sh000001", "symbol": "sh000001", "code": "000001",
     "name": "上证指数", "short": "上证"},
    {"key": "sh000300", "symbol": "sh000300", "code": "000300",
     "name": "沪深300", "short": "沪深300"},
    {"key": "sz399006", "symbol": "sz399006", "code": "399006",
     "name": "创业板指", "short": "创业板"},
    {"key": "sh000688", "symbol": "sh000688", "code": "000688",
     "name": "科创50", "short": "科创50"},
]

SOURCES: dict[str, dict[str, str]] = {
    "intraday": {"api": "stock_zh_a_hist_min_sina", "params": "period=1, adjust=''",
                 "use": "卡片迷你图 + 当日分时大图"},
    "daily": {"api": "index_zh_daily_sina", "params": "symbol=sh000001",
              "use": "昨收 / 近 60 日走势"},
}


def _call_with_retry(fn: Callable[..., Any], *args: Any,
                     tries: int = 3, wait: float = 1.0, **kwargs: Any) -> Any:
    """与个股诊断同款重试：指数卡片在首屏，网络抖动不该让四个格子同时空掉。"""
    last: Exception | None = None
    for i in range(max(1, tries)):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if i < tries - 1:
                time.sleep(wait * (2 ** i))
    raise last  # type: ignore[misc]


def _fresh(path: Path, hours: float = CACHE_HOURS) -> bool:
    if not path.exists():
        return False
    return (datetime.now().timestamp() - path.stat().st_mtime) < hours * 3600


def _read_csv(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    try:
        return pd.read_csv(path)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# 1. 当日 1 分钟分时
# ---------------------------------------------------------------------------
def fetch_intraday(item: dict[str, str], cache_dir: Path,
                   use_cache: bool = True, offline: bool = False):
    """返回当日（最后交易日）1 分钟表：time/open/high/low/close/volume/amount。"""
    key, symbol = item["key"], item["symbol"]
    path = Path(cache_dir) / f"{key}_min.csv"
    cached = _read_csv(path)

    def _cached(reason: str, stale: bool = False):
        return tag_meta("指数行情", f"{item['name']}·分时",
                        cached if cached is not None else pd.DataFrame(),
                        {"source": "新浪指数分时（缓存）" if not stale else "新浪指数分时（旧缓存）",
                         "cache": True, "stale": stale, **({"warning": reason} if reason else {})})

    if cached is not None and len(cached) and (offline or (use_cache and _fresh(path))):
        return _cached("")
    if offline:
        return _cached("离线模式", stale=True)

    try:
        raw = _call_with_retry(ak.stock_zh_a_hist_min_sina,
                               symbol=symbol, period="1", adjust="")
        if raw is None or raw.empty:
            raise ValueError("分时返回空表")
        cols = {str(c).lower(): c for c in raw.columns}
        day_col = cols.get("day") or cols.get("时间") or cols.get("time")
        if day_col is None:
            raise ValueError(f"分时缺少时间列：{list(raw.columns)}")
        out = pd.DataFrame({
            "time": raw[day_col].astype(str).str.slice(0, 19),
            "open": pd.to_numeric(raw[cols.get("open", "开盘")], errors="coerce"),
            "high": pd.to_numeric(raw[cols.get("high", "最高")], errors="coerce"),
            "low": pd.to_numeric(raw[cols.get("low", "最低")], errors="coerce"),
            "close": pd.to_numeric(raw[cols.get("close", "收盘")], errors="coerce"),
            "volume": pd.to_numeric(raw[cols.get("volume", "成交量")], errors="coerce"),
            "amount": pd.to_numeric(raw[cols.get("amount", "成交额")], errors="coerce"),
        })
        out = out.dropna(subset=["close"]).sort_values("time").reset_index(drop=True)
        last_day = out["time"].str.slice(0, 10).max()
        out = out[out["time"].str.slice(0, 10) == last_day].reset_index(drop=True)
        if out.empty:
            raise ValueError("分时最后交易日为空")
        out.to_csv(path, index=False, encoding="utf-8")
        return tag_meta("指数行情", f"{item['name']}·分时", out,
                        {"source": "新浪指数分时 1 分钟", "cache": False})
    except Exception as exc:  # noqa: BLE001
        if cached is not None and len(cached):
            return _cached(str(exc)[:120], stale=True)
        return tag_meta("指数行情", f"{item['name']}·分时", pd.DataFrame(),
                        {"source": "none", "cache": False, "warning": str(exc)[:120]})


# ---------------------------------------------------------------------------
# 2. 近 90 日日线
# ---------------------------------------------------------------------------
def fetch_daily(item: dict[str, str], cache_dir: Path,
                use_cache: bool = True, offline: bool = False):
    """返回近 90 个交易日：date/open/high/low/close/volume。"""
    key, symbol = item["key"], item["symbol"]
    path = Path(cache_dir) / f"{key}_daily.csv"
    cached = _read_csv(path)

    def _cached(reason: str, stale: bool = False):
        return tag_meta("指数行情", f"{item['name']}·日线",
                        cached if cached is not None else pd.DataFrame(),
                        {"source": "新浪指数日线（缓存）" if not stale else "新浪指数日线（旧缓存）",
                         "cache": True, "stale": stale, **({"warning": reason} if reason else {})})

    if cached is not None and len(cached) and (offline or (use_cache and _fresh(path))):
        return _cached("")
    if offline:
        return _cached("离线模式", stale=True)

    try:
        raw = _call_with_retry(ak.index_zh_daily_sina, symbol=symbol)
        if raw is None or raw.empty:
            raise ValueError("日线返回空表")
        cols = {str(c).lower(): c for c in raw.columns}
        out = pd.DataFrame({
            "date": pd.to_datetime(raw[cols.get("date", "日期")]).dt.strftime("%Y-%m-%d"),
            "open": pd.to_numeric(raw[cols.get("open", "开盘")], errors="coerce"),
            "high": pd.to_numeric(raw[cols.get("high", "最高")], errors="coerce"),
            "low": pd.to_numeric(raw[cols.get("low", "最低")], errors="coerce"),
            "close": pd.to_numeric(raw[cols.get("close", "收盘")], errors="coerce"),
            "volume": pd.to_numeric(raw.get(cols.get("volume", "成交量")), errors="coerce"),
        }).dropna(subset=["close"]).sort_values("date").tail(DAILY_KEEP).reset_index(drop=True)
        if out.empty:
            raise ValueError("日线截断后为空")
        out.to_csv(path, index=False, encoding="utf-8")
        return tag_meta("指数行情", f"{item['name']}·日线", out,
                        {"source": "新浪指数日线", "cache": False})
    except Exception as exc:  # noqa: BLE001
        if cached is not None and len(cached):
            return _cached(str(exc)[:120], stale=True)
        return tag_meta("指数行情", f"{item['name']}·日线", pd.DataFrame(),
                        {"source": "none", "cache": False, "warning": str(exc)[:120]})


def fetch_all(cache_dir: Path, use_cache: bool = True, offline: bool = False):
    """四个指数一起抓，逐个独立降级：某一只失败不影响其余三只的卡片。"""
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    rows = []
    for item in INDEXES:
        minute, m1 = fetch_intraday(item, cache_dir, use_cache=use_cache, offline=offline)
        daily, m2 = fetch_daily(item, cache_dir, use_cache=use_cache, offline=offline)
        rows.append({"meta": item, "minute": minute, "daily": daily,
                     "minute_meta": m1, "daily_meta": m2})
    return rows
