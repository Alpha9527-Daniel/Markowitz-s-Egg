"""货币供应、社融滚动与存款余额（月度）。

数据源与口径，三件事必须写清楚，否则读数会被误读：

1. 社融是「增量」不是「存量」。两个来源按「新优先、旧补历史」合并：
   - 商务部社融增量（POST shrzgmQuery），2015-01 起，**2026-04 后停更**；
   - 央行年度「社会融资规模存量统计表」附件——名字写存量，下下来其实是增量表，
     只有当年 1-12 月，空月份是 NaN。两源同月偏差 <0.1%（2026-04：6238 vs 6245 亿），
     合并时央行优先。
   存量的官方 Excel（真·存量表）在本机拿不到：116225 与 116319 下的附件都指向增量表。
   所以页面画「12 个月滚动新增」，不是「存量同比」，别把两者混着读。

2. 存款余额取 `macro_china_deposit()` 的「累计」列（月末余额，亿元，2008-01 起）。
   同比是自算的 12 个月变化，接口给的「同比增长」是**当月增量**的同比，不是余额同比。

3. 三个序列都是月末值，日期统一落在月初（与 `money_supply.csv` 一致），
   画图时按时间轴读，不按类目轴。
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import akshare as ak
import pandas as pd

try:  # update.py 以 scripts/ 为导入根；unittest 也可能按 scripts.* 导入
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

PBC = "https://www.pbc.gov.cn"
YEAR_INDEX = "/diaochatongjisi/116219/116319/index.html"

MOFCOM_URL = "https://data.mofcom.gov.cn/datamofcom/front/gnmy/shrzgmQuery"
_CACHE_TTL_DAYS = 45  # 月度数据：上次抓到的是上个月就够了


def _curl(url: str, post: bool = False, timeout: int = 30) -> bytes | None:
    """curl 子进程抓取。requests 在这台机器上走系统代理会卡满超时，见 rates_data。"""
    cmd = ["curl", "-sSL", "--max-time", str(timeout)]
    if post:
        cmd += ["-X", "POST"]
    cmd.append(url)
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
        if out.returncode != 0 or not out.stdout:
            return None
        return out.stdout
    except Exception:  # noqa: BLE001
        return None


def _load(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, parse_dates=["date"])
        return df if len(df) else None
    except Exception:  # noqa: BLE001
        return None


def _save(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")


def _fresh(df: pd.DataFrame | None) -> bool:
    if df is None or not len(df):
        return False
    last = pd.to_datetime(df["date"]).max()
    return (pd.Timestamp.today().normalize() - last).days <= _CACHE_TTL_DAYS


# ---------------- 社融 ----------------

def _social_from_mofcom() -> pd.DataFrame:
    """商务部社融增量（亿元）。字段 tiosfs = 社会融资规模增量，date = YYYYMM。"""
    raw = _curl(MOFCOM_URL, post=True)
    if not raw:
        return pd.DataFrame(columns=["date", "flow"])
    try:
        rows = json.loads(raw.decode("utf-8", errors="ignore"))
    except Exception:  # noqa: BLE001
        return pd.DataFrame(columns=["date", "flow"])
    recs = []
    for r in rows:
        d, v = str(r.get("date", "")), r.get("tiosfs")
        if len(d) != 6 or v is None:
            continue
        recs.append({"date": pd.Timestamp(f"{d[:4]}-{d[4:]}-01"), "flow": float(v)})
    return pd.DataFrame(recs)


def _social_from_pbc() -> pd.DataFrame:
    """央行当年「社会融资规模」附件（实为增量表）。找不到新模板目录就返回空表。"""
    idx = _curl(PBC + YEAR_INDEX)
    if not idx:
        return pd.DataFrame(columns=["date", "flow"])
    import re

    years = sorted(set(re.findall(r"/116319/(\d{4})ntjsj/", idx.decode("utf-8", errors="ignore"))))
    if not years:
        return pd.DataFrame(columns=["date", "flow"])
    year = years[-1]
    dir_page = _curl(PBC + f"/diaochatongjisi/116219/116319/{year}ntjsj/shrzgm/index.html")
    if not dir_page:
        return pd.DataFrame(columns=["date", "flow"])
    html = dir_page.decode("utf-8", errors="ignore")
    xlsx = re.findall(r'href="(/diaochatongjisi/attachDir/[^"]+\.xlsx)"', html)
    if not xlsx:
        return pd.DataFrame(columns=["date", "flow"])

    blob = _curl(PBC + xlsx[0])
    if not blob:
        return pd.DataFrame(columns=["date", "flow"])
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as fh:
        fh.write(blob)
        tmp = Path(fh.name)
    try:
        sheet = pd.read_excel(tmp, header=None)
    except Exception:  # noqa: BLE001
        return pd.DataFrame(columns=["date", "flow"])
    finally:
        tmp.unlink(missing_ok=True)

    # 表里第 0 列是 "2026.01" 这样的月份，第 1 列是社融增量（亿元），11/12 月常为 NaN
    recs = []
    for i in range(len(sheet)):
        cell = str(sheet.iat[i, 0]).strip()
        if len(cell) == 7 and cell[4] == "." and cell[:4].isdigit() and cell[5:].isdigit():
            value = sheet.iat[i, 1]
            if pd.isna(value):
                continue
            recs.append({"date": pd.Timestamp(f"{cell[:4]}-{cell[5:]}-01"), "flow": float(value)})
    return pd.DataFrame(recs)


def fetch_social_financing_flow(
    cache_dir: Path, use_cache: bool = True, offline: bool = False
) -> tuple[pd.DataFrame, dict]:
    """社融当月增量（亿元），返回 (date, flow) 升序。央行当年表优先，商务部补历史。"""
    path = Path(cache_dir) / "social_financing.csv"
    cached = _load(path)

    if offline:
        if cached is not None:
            return tag_meta("社融", "social_financing", cached,
                            {"source": "社会融资规模增量（离线本地缓存）", "cache": True})
        return tag_meta("社融", "social_financing", pd.DataFrame(columns=["date", "flow"]),
                        {"source": "none", "cache": False})

    if use_cache and _fresh(cached):
        return tag_meta("社融", "social_financing", cached,
                        {"source": "社会融资规模增量（本地缓存）", "cache": True})

    pbc = _social_from_pbc()
    mof = _social_from_mofcom()
    parts = [d for d in (mof, pbc) if len(d)]
    if not parts:
        if cached is not None:
            return tag_meta("社融", "social_financing", cached,
                            {"source": "社会融资规模增量（旧缓存）", "cache": True, "warning": "两源均失败"})
        return tag_meta("社融", "social_financing", pd.DataFrame(columns=["date", "flow"]),
                        {"source": "none", "cache": False, "warning": "两源均失败"})

    merged = pd.concat(parts, ignore_index=True)
    # 同月两条时保留后出现的（央行），所以先去重保留 last
    merged = (merged.sort_values("date")
                    .drop_duplicates(subset=["date"], keep="last")
                    .reset_index(drop=True))
    _save(path, merged)
    first, last = merged["date"].min().strftime("%Y-%m"), merged["date"].max().strftime("%Y-%m")
    return tag_meta("社融", "social_financing", merged,
                    {"source": "社会融资规模增量（央行年度表 + 商务部）",
                     "range": f"{first} ~ {last}", "cache": False})


# ---------------- 存款 ----------------

def fetch_rmb_deposit(
    cache_dir: Path, use_cache: bool = True, offline: bool = False
) -> tuple[pd.DataFrame, dict]:
    """人民币存款月末余额（亿元）与余额同比（自算 12 个月）。返回 (date, balance, yoy)。"""
    path = Path(cache_dir) / "rmb_deposit.csv"
    cached = _load(path)

    if offline:
        if cached is not None:
            return tag_meta("存款", "rmb_deposit", cached,
                            {"source": "人民币存款余额（离线本地缓存）", "cache": True})
        return tag_meta("存款", "rmb_deposit", pd.DataFrame(columns=["date", "balance", "yoy"]),
                        {"source": "none", "cache": False})

    if use_cache and _fresh(cached):
        return tag_meta("存款", "rmb_deposit", cached,
                        {"source": "人民币存款余额（本地缓存）", "cache": True})

    try:
        raw = ak.macro_china_deposit()
    except Exception as exc:  # noqa: BLE001
        if cached is not None:
            return tag_meta("存款", "rmb_deposit", cached,
                            {"source": "人民币存款余额（旧缓存）", "cache": True,
                             "warning": f"{type(exc).__name__}"})
        return tag_meta("存款", "rmb_deposit", pd.DataFrame(columns=["date", "balance", "yoy"]),
                        {"source": "none", "cache": False, "warning": f"{type(exc).__name__}"})

    import re

    rows = []
    for _, r in raw.iterrows():
        m = re.search(r"(\d{4})年(\d{1,2})月", str(r.get("月份", "")))
        if not m:
            continue
        balance = pd.to_numeric(r.get("累计"), errors="coerce")
        if pd.isna(balance):
            continue
        rows.append({"date": pd.Timestamp(f"{m.group(1)}-{int(m.group(2)):02d}-01"),
                     "balance": float(balance)})
    df = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    if not len(df):
        return tag_meta("存款", "rmb_deposit", pd.DataFrame(columns=["date", "balance", "yoy"]),
                        {"source": "none", "cache": False, "warning": "解析为空"})

    # 余额同比要 12 个月前的自己，接口给的「同比增长」是当月增量的同比，别混用
    df["yoy"] = (df["balance"] / df["balance"].shift(12) - 1.0) * 100.0
    _save(path, df)
    first, last = df["date"].min().strftime("%Y-%m"), df["date"].max().strftime("%Y-%m")
    return tag_meta("存款", "rmb_deposit", df,
                    {"source": "人民币存款月末余额（央行/akshare）",
                     "range": f"{first} ~ {last}", "cache": False})
