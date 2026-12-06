"""汇率补充数据：中间价全历史（外管局）+ 离岸与交叉盘日线（新浪）。

为什么不用东财 `fx_hist_em`：它走 push2 行情接口，本机 IP 常被限流
（`Push2RateLimitError`，一限就是几分钟到四十分钟），不适合放在自动更新里。
新浪的外汇日线接口稳定、无需 token，覆盖也够：离岸 2014-11 起，
美元兑日元 1982 年起、欧元兑美元 1986 年起。

字段顺序按新浪 `getDayKLine` 的原始定义：日期, 开, 低, 高, 收。
第 5 个才是收盘价 —— 曾经想当然取第 2 个，那其实是开盘。
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict

import pandas as pd
import requests

from utils.pipeline import cached_table

KLINE_URL = (
    "https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/var%20_{key}=/"
    "NewForexService.getDayKLine?symbol={symbol}&_={stamp}"
)
# 键名 → 新浪品种代码
KLINE_SYMBOLS: Dict[str, str] = {
    "cnh": "fx_susdcnh",     # 美元兑离岸人民币
    "usdjpy": "fx_susdjpy",  # 美元兑日元
    "eurusd": "fx_seurusd",  # 欧元兑美元
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0",
    "Referer": "https://finance.sina.com.cn/",
}


def fetch_kline(symbol: str) -> pd.DataFrame:
    """抓单只品种的日线收盘，返回 `日期 / 收盘`。"""
    url = KLINE_URL.format(key="fx", symbol=symbol, stamp="2026_12_06")
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    text = resp.text
    start, end = text.find("("), text.rfind(")")
    if start < 0 or end <= start:
        raise ValueError(f"新浪返回不是 JSONP：{text[:80]}")
    body = text[start + 1:end].strip().strip('"')

    rows = []
    for chunk in body.split("|"):
        parts = chunk.split(",")
        if len(parts) < 5:
            continue
        try:
            close = float(parts[4])
        except ValueError:
            continue
        rows.append({"日期": pd.Timestamp(parts[0]), "收盘": close})
    if not rows:
        raise ValueError("新浪日线为空")

    df = pd.DataFrame(rows).dropna().drop_duplicates(subset=["日期"])
    return df.sort_values("日期").reset_index(drop=True)


def fetch_parity() -> pd.DataFrame:
    """外管局人民币汇率中间价全历史，只留本页要用的三种。"""
    import akshare as ak

    raw = ak.fx_central_parity_safe()
    df = raw[["日期", "美元", "欧元", "日元"]].copy()
    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    for col in ("美元", "欧元", "日元"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["日期"]).sort_values("日期").reset_index(drop=True)


def load_fx(cache_dir, use_cache: bool = True, offline: bool = False) -> Dict[str, pd.DataFrame]:
    """四个序列各自缓存、各自容错：单个源挂了不影响其他三张图。"""
    cache = Path(cache_dir)
    out: Dict[str, pd.DataFrame] = {}
    out["parity"] = cached_table(
        "汇率", "中间价", fetch_parity, cache / "parity.csv",
        use_cache=use_cache, offline=offline,
        validate=lambda d: len(d) > 2000,
    )
    for name, symbol in KLINE_SYMBOLS.items():
        out[name] = cached_table(
            "汇率", name, lambda s=symbol: fetch_kline(s), cache / f"{name}.csv",
            use_cache=use_cache, offline=offline,
            validate=lambda d: len(d) > 300,
        )
    return out
