"""资产配置回测的 ETF 前复权行情采集。

主源：东方财富（经 AKShare）。
备用源：腾讯前复权 K 线；接口选择参考 a-stock-data（Apache-2.0）：
https://github.com/simonlin1212/a-stock-data

所有输出均保留数据源、实际截止日和缓存状态，不用示例数据填充缺口。
"""
from __future__ import annotations

from utils.json_io import write_json

import json
from datetime import datetime
from pathlib import Path

import akshare as ak
import pandas as pd
import requests

try:
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

ASSETS = {
    "equity": {
        "symbol": "510300",
        "name": "沪深300ETF",
        "asset_class": "权益",
        "color": "#c2181f",
    },
    "bond": {
        "symbol": "511010",
        "name": "5年期国债ETF",
        "asset_class": "固收",
        "color": "#a8801f",
    },
    "gold": {
        "symbol": "518880",
        "name": "黄金ETF",
        "asset_class": "黄金",
        "color": "#e7c96a",
    },
    "global": {
        "symbol": "513500",
        "name": "标普500ETF",
        "asset_class": "海外权益",
        "color": "#6f86d6",
    },
}


def _standardize(df: pd.DataFrame) -> pd.DataFrame:
    """统一为 date/close 两列并剔除无效价格。"""
    out = df.rename(columns={"日期": "date", "收盘": "close"})[["date", "close"]].copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out["close"] = pd.to_numeric(out["close"], errors="coerce")
    out = out.dropna().query("close > 0")
    return out.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)


def _fetch_eastmoney(symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    df = ak.fund_etf_hist_em(
        symbol=symbol,
        period="daily",
        start_date=start.strftime("%Y%m%d"),
        end_date=end.strftime("%Y%m%d"),
        adjust="qfq",
    )
    if df.empty:
        raise RuntimeError(f"东方财富未返回 {symbol} 行情")
    return _standardize(df)


def _tencent_symbol(symbol: str) -> str:
    if symbol.startswith(("5", "6", "9")):
        return f"sh{symbol}"
    if symbol.startswith(("0", "1", "2", "3")):
        return f"sz{symbol}"
    raise ValueError(f"无法识别 ETF 市场：{symbol}")


def _fetch_tencent(symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """按自然年分段，规避腾讯单次 K 线数量上限。"""
    secid = _tencent_symbol(symbol)
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    session = requests.Session()
    frames = []
    for year in range(start.year, end.year + 1):
        chunk_start = max(start, pd.Timestamp(year=year, month=1, day=1))
        chunk_end = min(end, pd.Timestamp(year=year, month=12, day=31))
        param = f"{secid},day,{chunk_start:%Y-%m-%d},{chunk_end:%Y-%m-%d},640,qfq"
        response = session.get(url, params={"param": param}, timeout=(5, 20))
        response.raise_for_status()
        payload = response.json()
        node = payload.get("data", {}).get(secid, {})
        rows = node.get("qfqday") or node.get("day") or []
        if rows:
            frames.append(pd.DataFrame(rows).iloc[:, :6])
    if not frames:
        raise RuntimeError(f"腾讯未返回 {symbol} 行情")
    raw = pd.concat(frames, ignore_index=True)
    raw.columns = ["date", "open", "close", "high", "low", "volume"]
    return _standardize(raw)


def _read_cache(path: Path) -> pd.DataFrame:
    return _standardize(pd.read_csv(path))


def _cache_meta(path: Path) -> dict:
    meta_path = path.with_suffix(".meta.json")
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_cache(path: Path, df: pd.DataFrame, source: str) -> None:
    df.to_csv(path, index=False, encoding="utf-8-sig")
    meta = {
        "source": source,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "last_date": df["date"].max().strftime("%Y-%m-%d"),
    }
    write_json(path.with_suffix(".meta.json"), meta)


def _done(symbol: str, df: pd.DataFrame, meta: dict) -> tuple[pd.DataFrame, dict]:
    return tag_meta("配置行情", symbol, df, meta)


def fetch_one(
    symbol: str,
    cache_dir: Path,
    start: pd.Timestamp,
    end: pd.Timestamp,
    use_cache: bool = True,
    offline: bool = False,
) -> tuple[pd.DataFrame, dict]:
    cache_path = cache_dir / f"{symbol}.csv"
    cache_exists = cache_path.exists()

    if cache_exists and (offline or use_cache):
        cached = _read_cache(cache_path)
        fresh_enough = cached["date"].max() >= end - pd.Timedelta(days=7)
        if offline or fresh_enough:
            meta = _cache_meta(cache_path)
            return _done(symbol, cached, {
                "source": meta.get("source", "本地缓存（原始来源未记录）"),
                "cache": True,
                "stale": not fresh_enough,
                **({} if fresh_enough else {"warning": "离线缓存落后于目标日期 7 天以上"}),
            })

    errors = []
    if not offline:
        for label, fetcher, source in (
            ("东方财富", _fetch_eastmoney, "东方财富 ETF 历史行情（AKShare，前复权）"),
            ("腾讯", _fetch_tencent, "腾讯 ETF 前复权 K 线（备用源）"),
        ):
            try:
                df = fetcher(symbol, start, end)
                if len(df) < 300:
                    raise RuntimeError(f"有效历史仅 {len(df)} 条，不足以回测")
                _write_cache(cache_path, df, source)
                return _done(symbol, df, {"source": source, "cache": False, "stale": False})
            except Exception as exc:  # 单源失败时允许降级，最终仍无数据则报错
                errors.append(f"{label}: {exc}")

    if cache_exists:
        cached = _read_cache(cache_path)
        meta = _cache_meta(cache_path)
        return _done(symbol, cached, {
            "source": meta.get("source", "本地缓存（原始来源未记录）"),
            "cache": True,
            "stale": True,
            "warning": "；".join(errors) or "离线读取旧缓存",
        })
    raise RuntimeError(f"{symbol} 无可用行情：" + "；".join(errors))


def fetch_price_panel(
    cache_dir: str,
    years: int = 7,
    use_cache: bool = True,
    offline: bool = False,
) -> tuple[pd.DataFrame, list[dict]]:
    """返回共同交易日价格矩阵及逐项来源元数据。"""
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp.now().normalize()
    start = end - pd.DateOffset(years=years)

    series = []
    sources = []
    for key, cfg in ASSETS.items():
        df, meta = fetch_one(cfg["symbol"], cache, start, end, use_cache, offline)
        series.append(df.rename(columns={"close": key}).set_index("date")[key])
        sources.append({
            "key": key,
            **cfg,
            **meta,
            "last_date": df["date"].max().strftime("%Y-%m-%d"),
            "rows": len(df),
        })
        print(f"  [配置] {cfg['name']}({cfg['symbol']}): {len(df)} 条，{meta['source']}")

    prices = pd.concat(series, axis=1, join="inner").dropna().sort_index()
    if len(prices) < 300:
        raise RuntimeError(f"共同交易日仅 {len(prices)} 天，无法执行回测")
    return prices, sources


# ---------------------------------------------------------------------------
# BL 配置器的四资产面板
# 与回测的三资产（300/债/金）不同：BL 要在权益内部再做「沪深300 vs 科创50」
# 的相对观点，所以权益拆成两只 ETF，先验也随之变成 4 资产风险平价。
# ---------------------------------------------------------------------------
BL_ASSETS = {
    "equity": {
        "symbol": "510300",
        "name": "沪深300ETF",
        "asset_class": "权益",
        "color": "#c2181f",
    },
    "growth": {
        "symbol": "588000",
        "name": "科创50ETF",
        "asset_class": "权益",
        "color": "#6f86d6",
    },
    "bond": {
        "symbol": "511010",
        "name": "5年期国债ETF",
        "asset_class": "固收",
        "color": "#a8801f",
    },
    "gold": {
        "symbol": "518880",
        "name": "黄金ETF",
        "asset_class": "商品",
        "color": "#e7c96a",
    },
}


def fetch_bl_panel(
    cache_dir: str,
    years: int = 3,
    use_cache: bool = True,
    offline: bool = False,
) -> tuple[pd.DataFrame, list[dict]]:
    """BL 配置器用的四资产共同交易日价格矩阵。

    与回测面板共用同一套缓存目录与降级逻辑（东财 → 腾讯 → 旧缓存），
    只是资产集合不同、窗口短一些：BL 的协方差用近 500 日，3 年数据足够。
    """
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp.now().normalize()
    start = end - pd.DateOffset(years=years)

    series = []
    sources = []
    for key, cfg in BL_ASSETS.items():
        df, meta = fetch_one(cfg["symbol"], cache, start, end, use_cache, offline)
        series.append(df.rename(columns={"close": key}).set_index("date")[key])
        sources.append({
            "key": key,
            **cfg,
            **meta,
            "last_date": df["date"].max().strftime("%Y-%m-%d"),
            "rows": len(df),
        })
        print(f"  [BL] {cfg['name']}({cfg['symbol']}): {len(df)} 条，{meta['source']}")

    prices = pd.concat(series, axis=1, join="inner").dropna().sort_index()
    if len(prices) < 250:
        raise RuntimeError(f"共同交易日仅 {len(prices)} 天，不足以估计协方差")
    return prices, sources
