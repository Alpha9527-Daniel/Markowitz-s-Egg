"""
信用与货币数据采集（月度）。

原计划用社融（macro_china_social_financing），但该接口指向 data.mofcom.gov.cn，
SSL 握手已失败，不能再依赖。改用两个同样月度、来源稳定的口径：

  1. 新增人民币贷款    —— 信用脉冲的原料（12 个月滚动和）
  2. M1 / M2 同比      —— 剪刀差读资金活化程度

两者都是央行口径，经由 AKShare 的东财通道，能稳定取到上月数据。
"""
from __future__ import annotations

import re
from pathlib import Path

import akshare as ak
import pandas as pd

try:
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta


def _parse_cn_month(s) -> pd.Timestamp:
    m = re.search(r"(\d{4})年(\d{1,2})月", str(s))
    return pd.Timestamp(f"{m.group(1)}-{m.group(2)}-01") if m else pd.NaT


def _load_cache(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    try:
        return pd.read_csv(path, parse_dates=["date"])
    except Exception:
        return None


def _save_cache(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")


def _done(name: str, df: pd.DataFrame, meta: dict) -> tuple[pd.DataFrame, dict]:
    return tag_meta("信用货币", name, df, meta)


def fetch_new_loans(
    cache_dir: Path, use_cache: bool = True, offline: bool = False
) -> tuple[pd.DataFrame, dict]:
    """新增人民币贷款（亿元，月度）。返回 (date, value) 升序表。"""
    path = Path(cache_dir) / "new_loans.csv"
    if use_cache or offline:
        cached = _load_cache(path)
        if cached is not None and len(cached):
            meta = {"source": "PBOC 新增人民币贷款（东财，本地缓存）", "cache": True}
            return _done("new_loans", cached, meta)

    if offline:
        empty = pd.DataFrame(columns=["date", "value"])
        return _done("new_loans", empty, {"source": "none", "cache": False})

    try:
        df = ak.macro_china_new_financial_credit()
        out = pd.DataFrame({
            "date": df["月份"].apply(_parse_cn_month),
            "value": pd.to_numeric(df["当月"], errors="coerce"),
        }).dropna().sort_values("date").reset_index(drop=True)
        if out.empty:
            raise ValueError("新增贷款接口返回空表")
        _save_cache(path, out)
        return _done("new_loans", out,
                     {"source": "PBOC 新增人民币贷款（东财）", "cache": False})
    except Exception as exc:
        cached = _load_cache(path)
        if cached is not None and len(cached):
            return _done("new_loans", cached, {
                "source": "PBOC 新增人民币贷款（旧缓存）", "cache": True,
                "stale": True, "warning": str(exc),
            })
        raise


def fetch_money_supply(
    cache_dir: Path, use_cache: bool = True, offline: bool = False
) -> tuple[pd.DataFrame, dict]:
    """M1 / M2 同比（%），月度。返回 (date, m1_yoy, m2_yoy) 升序表。"""
    path = Path(cache_dir) / "money_supply.csv"
    if use_cache or offline:
        cached = _load_cache(path)
        if cached is not None and len(cached):
            meta = {"source": "PBOC M1/M2（东财，本地缓存）", "cache": True}
            return _done("money_supply", cached, meta)

    if offline:
        empty = pd.DataFrame(columns=["date", "m1_yoy", "m2_yoy"])
        return _done("money_supply", empty, {"source": "none", "cache": False})

    try:
        df = ak.macro_china_money_supply_em()
        out = pd.DataFrame({
            "date": df["月份"].apply(_parse_cn_month),
            "m1_yoy": pd.to_numeric(df["货币(M1)-同比增长"], errors="coerce"),
            "m2_yoy": pd.to_numeric(df["货币和准货币(M2)-同比增长"], errors="coerce"),
        }).dropna().sort_values("date").reset_index(drop=True)
        if out.empty:
            raise ValueError("M1/M2 接口返回空表")
        _save_cache(path, out)
        return _done("money_supply", out,
                     {"source": "PBOC M1/M2（东财）", "cache": False})
    except Exception as exc:
        cached = _load_cache(path)
        if cached is not None and len(cached):
            return _done("money_supply", cached, {
                "source": "PBOC M1/M2（旧缓存）", "cache": True,
                "stale": True, "warning": str(exc),
            })
        raise
