"""美国科技公司 5 年期 CDS 利差（真实成交数据）。

数据源：MacroFinance 免费历史接口
  https://macrofinance.ai/wp-admin/admin-ajax.php?action=mf_history&symbol=CDS.{代码}&format=csv&years=5
其 CDS 序列由 DTCC 掉期数据仓库（swap data repository）的成交回报聚合，
给出 5 年期单名 CDS 的收盘利差（单位 bp）；页面标题口径为「5Y CDS spread」。
部分公司（如 AAPL / MSFT）历史从 2026-06 起，ORCL / IBM / AMD 有约 5 年。
数据点只在有成交报告的交易日出现，日期不连续（没有成交日就没有记录），不做插值。

缓存：合并后的 CSV 存 `.cache/data/tech_credit_cache/tech_credit.csv`，24 小时内有效。
离线或抓取失败时回退旧缓存（某家失败则沿用该家旧数据）；无缓存返回空表，
由 update.py 保留上次发布的 JSON。
"""
from __future__ import annotations

import io
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

CACHE_HOURS = 24
YEARS = 5
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
URL_TMPL = ("https://macrofinance.ai/wp-admin/admin-ajax.php"
            "?action=mf_history&symbol=CDS.{code}&format=csv&years={years}")

# 覆盖的美国科技巨头（代码, 名称, 分组）；均为实测接口有 5Y CDS 序列的公司。
# TSLA / QCOM / ADBE / NFLX 等在 DTCC SDR 口径下无稳定 5Y 单名序列，未纳入。
COMPANIES = [
    ("AAPL", "Apple", "平台与云"),
    ("MSFT", "Microsoft", "平台与云"),
    ("GOOGL", "Alphabet", "平台与云"),
    ("AMZN", "Amazon", "平台与云"),
    ("META", "Meta", "平台与云"),
    ("NVDA", "NVIDIA", "半导体"),
    ("AVGO", "Broadcom", "半导体"),
    ("AMD", "AMD", "半导体"),
    ("INTC", "Intel", "半导体"),
    ("ORCL", "Oracle", "软件与企业 IT"),
    ("IBM", "IBM", "软件与企业 IT"),
]
CODES = [c[0] for c in COMPANIES]
COLUMNS = ["code", "date", "spread"]


def _download(code: str, timeout: int = 25, years: int = YEARS) -> str:
    url = URL_TMPL.format(code=code, years=years)
    try:
        out = subprocess.run(
            ["curl", "-sS", "--max-time", str(timeout), "-A", UA, url],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if out.returncode == 0 and "date,close" in out.stdout:
            return out.stdout
    except FileNotFoundError:
        pass
    import requests

    r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
    r.raise_for_status()
    if "date,close" not in r.text:
        raise ValueError("返回不是 CDS 历史 CSV")
    return r.text


def _parse(text: str, code: str) -> pd.DataFrame:
    """把单家公司的 date,close CSV 解析成 (code, date, spread)。"""
    df = pd.read_csv(io.StringIO(text))
    if "date" not in df.columns or "close" not in df.columns:
        raise ValueError("缺少 date/close 列")
    df = df[["date", "close"]].copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    df["spread"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["date", "spread"])
    # 剔除异常 0 值（接口偶有 0.0 占位，CDS 利差不可能为 0）
    df = df[df["spread"] > 0]
    if df.empty:
        return pd.DataFrame(columns=COLUMNS)
    df["code"] = code
    df = df[COLUMNS].drop_duplicates(["code", "date"], keep="last")
    return df.sort_values("date").reset_index(drop=True)


def _fresh(path: Path, hours: float = CACHE_HOURS) -> bool:
    if not path.exists():
        return False
    return (datetime.now().timestamp() - path.stat().st_mtime) < hours * 3600


def _read_csv(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, dtype={"code": str, "date": str})
        if len(df) and {"code", "date", "spread"} <= set(df.columns):
            return df[COLUMNS]
    except Exception:
        pass
    return None


def fetch(cache_dir: Path, use_cache: bool = True, offline: bool = False,
          years: int = YEARS) -> tuple[pd.DataFrame, dict[str, Any]]:
    """抓取科技公司 5Y CDS → (code, date, spread) + meta。"""
    path = Path(cache_dir) / "tech_credit.csv"
    cached = _read_csv(path)
    if offline:
        if cached is not None and len(cached):
            return cached, {"source": "DTCC SDR · 5Y CDS（旧缓存）", "cache": True, "stale": True}
        return pd.DataFrame(columns=COLUMNS), {"source": "none", "cache": True, "stale": True}

    fresh = cached is not None and len(cached) and use_cache and _fresh(path)
    have = set(cached["code"]) if cached is not None and len(cached) else set()
    need = [c for c in CODES if not fresh or c not in have]
    if fresh and not need:
        return cached, {"source": "DTCC SDR · 5Y CDS（缓存）", "cache": True}

    frames, errors = [], []
    if cached is not None and len(cached):
        frames.append(cached[cached["code"].isin(CODES)])
    for code in need:
        got = None
        try:
            got = _parse(_download(code, years=years), code)
        except Exception:
            got = None
        if got is not None and len(got):
            frames.append(got)
            print(f"  [科技信用] {code}: {len(got)} 个观测日 "
                  f"({got['date'].iloc[0]} ~ {got['date'].iloc[-1]})")
            continue
        errors.append(code)
        old = cached[cached["code"] == code] if cached is not None and len(cached) else None
        if old is not None and len(old):
            frames.append(old)
            print(f"  [科技信用] {code}: 抓取失败，沿用缓存 {len(old)} 条")

    if not frames:
        if cached is not None and len(cached):
            return cached, {"source": "DTCC SDR · 5Y CDS（旧缓存）", "cache": True, "stale": True,
                            "warning": f"抓取失败：{','.join(errors[:3])}"}
        return pd.DataFrame(columns=COLUMNS), {
            "source": "none", "cache": False,
            "warning": f"抓取失败：{','.join(errors[:3])}"}

    out = (pd.concat(frames, ignore_index=True)
             .drop_duplicates(["code", "date"], keep="last")
             .sort_values(["code", "date"]).reset_index(drop=True))
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False, encoding="utf-8")
    meta: dict[str, Any] = {"source": "DTCC SDR 成交回报 · 5Y 单名 CDS（MacroFinance 免费接口）",
                            "cache": fresh and not errors}
    if errors:
        meta["warning"] = f"部分公司抓取失败：{','.join(errors[:3])}"
        meta["stale"] = True
    return out, meta
