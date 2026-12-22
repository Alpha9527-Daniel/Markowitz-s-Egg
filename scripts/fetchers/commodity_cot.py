"""商品 CFTC COT（Commitments of Traders）持仓数据：黄金 / 白银 / 铜 / WTI 原油 / 天然气。

数据源：CFTC 官网历史年度压缩包
  https://www.cftc.gov/files/dea/history/deacot{年份}.zip
（Socrata 公共 API 在境内常被 403/超时；官网静态压缩包可稳定下载。）

口径：Legacy Futures Only，按合约名筛选五个品种：
  gold   GOLD - COMMODITY EXCHANGE INC.                          COMEX 黄金
  silver SILVER - COMMODITY EXCHANGE INC.                        COMEX 白银
  copper COPPER- #1 - COMMODITY EXCHANGE INC.                    COMEX 铜
  oil    WTI FINANCIAL CRUDE OIL - NEW YORK MERCANTILE EXCHANGE   NYMEX WTI
  ng     NAT GAS NYME - NEW YORK MERCANTILE EXCHANGE              NYMEX 天然气
每周二持仓、周五公布。
  - 非商业（Noncommercial）：对冲基金等大机构，净头寸 = 多 − 空
  - 商业（Commercial）：产业套保盘，净头寸通常与投机盘反向
  - 非报告（Nonreportable）：未达披露门槛的散户/小单，净头寸 = 多 − 空
三者净头寸之和应为 0（数据校验用），总持仓 = Open Interest (All)。

缓存：处理后的 CSV 存 `.cache/data/commodity_cache/commodity_cot.csv`，72 小时有效。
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
URL_TMPL = "https://www.cftc.gov/files/dea/history/deacot{year}.zip"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 品种顺序即页面顺序；venue 与 price_unit 供模板/图表标注
MARKETS: dict[str, dict[str, str]] = {
    "gold": {"name": "黄金", "contract": "GOLD - COMMODITY EXCHANGE INC.",
             "venue": "COMEX 黄金", "price_unit": "美元/盎司"},
    "silver": {"name": "白银", "contract": "SILVER - COMMODITY EXCHANGE INC.",
               "venue": "COMEX 白银", "price_unit": "美元/盎司"},
    "copper": {"name": "铜", "contract": "COPPER- #1 - COMMODITY EXCHANGE INC.",
               "venue": "COMEX 铜", "price_unit": "美分/磅"},
    "oil": {"name": "WTI 原油",
            "contract": "WTI FINANCIAL CRUDE OIL - NEW YORK MERCANTILE EXCHANGE",
            "venue": "NYMEX WTI", "price_unit": "美元/桶"},
    "ng": {"name": "天然气",
           "contract": "NAT GAS NYME - NEW YORK MERCANTILE EXCHANGE",
           "venue": "NYMEX 天然气", "price_unit": "美元/百万英热"},
}
_CONTRACT_TO_KEY = {v["contract"].upper(): k for k, v in MARKETS.items()}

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
COLUMNS = ["key", "date"] + NUM_COLS + ["noncomm_net", "comm_net", "nonrep_net"]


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
    """解析年度压缩包 → 保留五个品种，返回带 key 列的标准表。"""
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
    df["key"] = df["market"].map(_CONTRACT_TO_KEY)
    df = df[df["key"].notna()].copy()
    if df.empty:
        return pd.DataFrame(columns=COLUMNS)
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
    return df[COLUMNS].sort_values(["key", "date"])


def _fresh(path: Path, hours: float = CACHE_HOURS) -> bool:
    if not path.exists():
        return False
    return (datetime.now().timestamp() - path.stat().st_mtime) < hours * 3600


def _read_csv(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, dtype={"date": str, "key": str})
        if len(df) and set(COLUMNS) <= set(df.columns):
            return df[COLUMNS]
        return df if len(df) else None
    except Exception:
        return None


def fetch(cache_dir: Path, use_cache: bool = True, offline: bool = False,
          years: int = YEARS) -> tuple[pd.DataFrame, dict[str, Any]]:
    """抓取近 N 年五个品种的 COT → DataFrame + meta。"""
    path = Path(cache_dir) / "commodity_cot.csv"
    cached = _read_csv(path)
    if cached is not None and len(cached) and (offline or (use_cache and _fresh(path))):
        return cached, {"source": "CFTC COT（缓存）", "cache": True}
    if offline:
        if cached is not None:
            return cached, {"source": "CFTC COT（旧缓存）", "cache": True, "stale": True}
        return pd.DataFrame(columns=COLUMNS), {"source": "none", "cache": True, "stale": True}

    current_year = datetime.now().year
    frames, errors = [], []
    for year in range(current_year, current_year - years, -1):
        try:
            part = _parse_zip(_download(URL_TMPL.format(year=year)))
            if part.empty:
                errors.append(f"{year}: 无目标品种记录")
            else:
                frames.append(part)
                print(f"  [商品COT] {year}: {len(part)} 条 "
                      f"({part['date'].min()} ~ {part['date'].max()})")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{year}: {str(exc)[:80]}")

    if not frames:
        if cached is not None:
            return cached, {"source": "CFTC COT（旧缓存）", "cache": True, "stale": True,
                            "warning": "；".join(errors[:2])}
        return pd.DataFrame(columns=COLUMNS), {"source": "none", "cache": False,
                                               "warning": "；".join(errors[:2])}

    out = (pd.concat(frames, ignore_index=True)
             .drop_duplicates(["key", "date"], keep="last")
             .sort_values(["key", "date"])
             .reset_index(drop=True))
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False, encoding="utf-8")
    meta: dict[str, Any] = {"source": "CFTC Commitments of Traders · Legacy Futures Only",
                            "cache": False}
    if errors:
        meta["warning"] = "；".join(errors[:2])
        meta["stale"] = True
    return out, meta
