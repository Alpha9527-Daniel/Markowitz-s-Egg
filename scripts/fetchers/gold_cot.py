"""黄金 CFTC COT（Commitments of Traders）持仓数据。

数据源：CFTC 官网历史年度压缩包
  https://www.cftc.gov/files/dea/history/deacot{年份}.zip
（Socrata 公共 API 在境内常被 403/超时；官网静态压缩包可稳定下载。）

口径：Legacy Futures Only，合约「GOLD - COMMODITY EXCHANGE INC.」（COMEX 黄金，
CFTC 代码 088691）。每周二持仓、周五公布。
  - 非商业（Noncommercial）：对冲基金等大机构，净头寸 = 多 − 空
  - 商业（Commercial）：金矿/精炼/贸易商套保，净头寸通常与投机盘反向
  - 非报告（Nonreportable）：未达披露门槛的散户/小单，净头寸 = 多 − 空
三者净头寸之和应为 0（数据校验用），总持仓 = Open Interest (All)。

缓存：处理后的 CSV 存 `.cache/data/commodity_cache/gold_cot.csv`，72 小时有效。
离线或失败时回退旧缓存；无缓存返回空表，由 update.py 保留上次发布的 JSON。
"""
from __future__ import annotations

import io
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

CACHE_HOURS = 72
YEARS = 5
MARKET_NAME = "GOLD - COMMODITY EXCHANGE INC."
URL_TMPL = "https://www.cftc.gov/files/dea/history/deacot{year}.zip"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 原始列名 → 内部短名
COLUMN_MAP = {
    "Market and Exchange Names": "market",
    "As of Date in Form YYYY-MM-DD": "date",
    "Open Interest (All)": "open_interest",
    "Noncommercial Positions-Long (All)": "noncomm_long",
    "Noncommercial Positions-Short (All)": "noncomm_short",
    "Noncommercial Positions-Spreading (All)": "noncomm_spread",
    "Commercial Positions-Long (All)": "comm_long",
    "Commercial Positions-Short (All)": "comm_short",
    "Nonreportable Positions-Long (All)": "nonrep_long",
    "Nonreportable Positions-Short (All)": "nonrep_short",
}
NUM_COLS = ["open_interest", "noncomm_long", "noncomm_short", "noncomm_spread",
            "comm_long", "comm_short", "nonrep_long", "nonrep_short"]


def _download(url: str, timeout: int = 45) -> bytes:
    """下载压缩包（curl 优先；返回二进制，不能 text=True）。"""
    try:
        out = subprocess.run(
            ["curl", "-sS", "-L", "--max-time", str(timeout), "-A", UA, url],
            capture_output=True,
        )
        if out.returncode == 0 and len(out.stdout) > 500:
            return out.stdout
    except FileNotFoundError:
        pass
    import requests

    r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
    r.raise_for_status()
    return r.content


def _parse_zip(raw: bytes) -> pd.DataFrame:
    """解析年度压缩包 → 仅保留 COMEX 黄金，返回标准化列。"""
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = [n for n in z.namelist() if n.lower().endswith((".txt", ".csv"))]
    if not names:
        raise ValueError("压缩包内没有文本数据文件")
    with z.open(names[0]) as f:
        df = pd.read_csv(f, low_memory=False)
    missing = [c for c in COLUMN_MAP if c not in df.columns]
    if missing:
        raise ValueError(f"缺少列：{missing[0]}")
    df = df[list(COLUMN_MAP)].rename(columns=COLUMN_MAP)
    df["market"] = df["market"].astype(str).str.strip().str.upper()
    df = df[df["market"] == MARKET_NAME].copy()
    if df.empty:
        return pd.DataFrame()
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    for c in NUM_COLS:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["date"] + NUM_COLS)
    df["noncomm_net"] = df["noncomm_long"] - df["noncomm_short"]
    df["comm_net"] = df["comm_long"] - df["comm_short"]
    df["nonrep_net"] = df["nonrep_long"] - df["nonrep_short"]
    # 三方净头寸相加应为 0；留一点舍入容差
    balance = (df["noncomm_net"] + df["comm_net"] + df["nonrep_net"]).abs()
    df = df[balance <= (df["open_interest"] * 0.01).clip(lower=100)]
    cols = ["date", "open_interest", "noncomm_long", "noncomm_short", "noncomm_spread",
            "comm_long", "comm_short", "nonrep_long", "nonrep_short",
            "noncomm_net", "comm_net", "nonrep_net"]
    return df[cols].sort_values("date")


def _fresh(path: Path, hours: float = CACHE_HOURS) -> bool:
    if not path.exists():
        return False
    return (datetime.now().timestamp() - path.stat().st_mtime) < hours * 3600


def _read_csv(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, dtype={"date": str})
        return df if len(df) else None
    except Exception:
        return None


def fetch(cache_dir: Path, use_cache: bool = True, offline: bool = False,
          years: int = YEARS) -> tuple[pd.DataFrame, dict[str, Any]]:
    """抓取近 N 年黄金 COT → DataFrame + meta。"""
    path = Path(cache_dir) / "gold_cot.csv"
    cached = _read_csv(path)
    if cached is not None and len(cached) and (offline or (use_cache and _fresh(path))):
        return cached, {"source": "CFTC COT（缓存）", "cache": True}
    if offline:
        if cached is not None:
            return cached, {"source": "CFTC COT（旧缓存）", "cache": True, "stale": True}
        return pd.DataFrame(), {"source": "none", "cache": True, "stale": True}

    current_year = datetime.now().year
    frames, errors = [], []
    for year in range(current_year, current_year - years, -1):
        try:
            part = _parse_zip(_download(URL_TMPL.format(year=year)))
            if part.empty:
                errors.append(f"{year}: 无黄金记录")
            else:
                frames.append(part)
                print(f"  [黄金COT] {year}: {len(part)} 周 "
                      f"({part['date'].iloc[0]} ~ {part['date'].iloc[-1]})")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{year}: {str(exc)[:80]}")

    if not frames:
        if cached is not None:
            return cached, {"source": "CFTC COT（旧缓存）", "cache": True, "stale": True,
                            "warning": "；".join(errors[:2])}
        return pd.DataFrame(), {"source": "none", "cache": False,
                                "warning": "；".join(errors[:2])}

    out = (pd.concat(frames, ignore_index=True)
             .drop_duplicates("date", keep="last")
             .sort_values("date")
             .reset_index(drop=True))
    out.to_csv(path, index=False, encoding="utf-8")
    meta: dict[str, Any] = {"source": "CFTC Commitments of Traders · Legacy Futures Only",
                            "cache": False}
    if errors:
        meta["warning"] = "；".join(errors[:2])
        meta["stale"] = True
    return out, meta
