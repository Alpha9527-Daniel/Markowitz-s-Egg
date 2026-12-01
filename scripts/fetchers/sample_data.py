"""首页样本组合的行情面板：上证综指全收益 + 十年国债 ETF + 黄金 ETF。

和「组合配置」页（沪深300ETF / 5 年国债ETF）刻意分开：
首页比的是「拿指数当基准」的口径，债券腿用 511260（十年国债ETF）
才对得上「国债 10Y」这个名字。

2026-12 起权益腿改用 **000888 上证综合全收益指数**（新浪代码 sh000888）：
它和上证综指同一成分池，但把样本分红计入收益，与 ETF 前复权净值同为全收益口径。
旧版用 000001 价格指数，年化收益约低估股息率，和另两条腿不完全可比；
该指数 2020-07-22 才发布，仍能完整覆盖首页的近 5 年窗口。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import akshare as ak
import pandas as pd

from utils.json_io import write_json

try:
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

from fetchers.allocation_data import fetch_one

ASSETS = [
    {
        "key": "equity",
        "name": "上证综指全收益",
        "symbol": "sh000888",
        "kind": "index",
        "tag": "100% 权益",
        "source": "中证 000888 上证综合全收益指数（新浪日线，含股息）",
    },
    {
        "key": "bond",
        "name": "十年国债ETF",
        "symbol": "511260",
        "kind": "etf",
        "tag": "100% 债券",
        "source": "东方财富 ETF 历史行情（AKShare，前复权）",
    },
    {
        "key": "gold",
        "name": "黄金ETF",
        "symbol": "518880",
        "kind": "etf",
        "tag": "100% 商品",
        "source": "东方财富 ETF 历史行情（AKShare，前复权）",
    },
]

INDEX_CACHE_HOURS = 12


def _read_index_cache(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    out = pd.DataFrame({
        "date": pd.to_datetime(df["date"], errors="coerce"),
        "close": pd.to_numeric(df["close"], errors="coerce"),
    }).dropna().sort_values("date").reset_index(drop=True)
    return out


def _write_index_cache(path: Path, df: pd.DataFrame, source: str) -> None:
    df.to_csv(path, index=False, encoding="utf-8-sig")
    meta = {
        "source": source,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "last_date": df["date"].max().strftime("%Y-%m-%d"),
    }
    write_json(path.with_suffix(".meta.json"), meta)


def _cache_meta(path: Path) -> dict:
    meta_path = path.with_suffix(".meta.json")
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _done(symbol: str, df: pd.DataFrame, meta: dict) -> tuple[pd.DataFrame, dict]:
    return tag_meta("样本行情", symbol, df, meta)


def _fetch_index(
    symbol: str,
    cache_dir: Path,
    start: pd.Timestamp,
    end: pd.Timestamp,
    use_cache: bool = True,
    offline: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """新浪指数日线一次给全历史，不用按年切片（它没有 500 行上限）。"""
    cache_path = cache_dir / f"{symbol}.csv"
    if cache_path.exists() and (offline or use_cache):
        cached = _read_index_cache(cache_path)
        fresh_enough = cached["date"].max() >= end - pd.Timedelta(days=7)
        if offline or fresh_enough:
            meta = _cache_meta(cache_path)
            return _done(symbol, cached, {
                "source": meta.get("source", "本地缓存（原始来源未记录）"),
                "cache": True,
                "stale": not fresh_enough,
                **({} if fresh_enough else {"warning": "离线缓存落后于目标日期 7 天以上"}),
            })

    if not offline:
        try:
            raw = ak.index_zh_daily_sina(symbol=symbol)
            out = pd.DataFrame({
                "date": pd.to_datetime(raw["date"], errors="coerce"),
                "close": pd.to_numeric(raw["close"], errors="coerce"),
            }).dropna().query("close > 0")
            out = out.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
            if len(out) < 300:
                raise RuntimeError(f"有效历史仅 {len(out)} 条，不足以回测")
            source = "中证 000888 上证综合全收益指数（新浪日线）"
            _write_index_cache(cache_path, out, source)
            return _done(symbol, out, {"source": source, "cache": False, "stale": False})
        except Exception as exc:  # noqa: BLE001
            if cache_path.exists():
                cached = _read_index_cache(cache_path)
                meta = _cache_meta(cache_path)
                return _done(symbol, cached, {
                    "source": meta.get("source", "本地缓存（原始来源未记录）"),
                    "cache": True,
                    "stale": True,
                    "warning": str(exc),
                })
            raise RuntimeError(f"{symbol} 无可用行情：{exc}") from exc

    if cache_path.exists():
        cached = _read_index_cache(cache_path)
        meta = _cache_meta(cache_path)
        return _done(symbol, cached, {
            "source": meta.get("source", "本地缓存（原始来源未记录）"),
            "cache": True,
            "stale": True,
            "warning": "离线读取旧缓存",
        })
    return _done(symbol, pd.DataFrame(columns=["date", "close"]),
                 {"source": "none", "cache": False})


def fetch_panel(
    cache_dir: str,
    years: int = 6,
    use_cache: bool = True,
    offline: bool = False,
) -> tuple[pd.DataFrame, list[dict]]:
    """返回共同交易日价格矩阵（equity / bond / gold）与逐项来源元数据。"""
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp.now().normalize()
    start = end - pd.DateOffset(years=years)

    series = []
    sources = []
    for cfg in ASSETS:
        if cfg["kind"] == "index":
            df, meta = _fetch_index(cfg["symbol"], cache, start, end, use_cache, offline)
        else:
            df, meta = fetch_one(cfg["symbol"], cache, start, end, use_cache, offline)

        if df.empty:
            raise RuntimeError(
                f"{cfg['name']}({cfg['symbol']}) 无可用行情：离线缺少该标的缓存，"
                "请联网运行一次 --portfolios 补齐后再用 --skip-network"
            )
        window = df[(df["date"] >= start) & (df["date"] <= end)]
        series.append(window.rename(columns={"close": cfg["key"]}).set_index("date")[cfg["key"]])
        sources.append({
            "key": cfg["key"],
            "name": cfg["name"],
            "symbol": cfg["symbol"],
            "tag": cfg["tag"],
            **meta,
            "last_date": df["date"].max().strftime("%Y-%m-%d") if len(df) else None,
            "rows": len(window),
        })
        print(f"  [样本] {cfg['name']}({cfg['symbol']}): {len(window)} 条，{meta['source']}")

    prices = pd.concat(series, axis=1, join="inner").dropna().sort_index()
    if len(prices) < 300:
        raise RuntimeError(f"共同交易日仅 {len(prices)} 天，无法执行回测")
    return prices, sources
