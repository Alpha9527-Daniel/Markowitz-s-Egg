"""
工业与库存数据采集

两个指标：
  1. 工业增加值同比 —— 美林时钟的「增长」轴
  2. 工业企业产成品存货、营业收入同比 —— 库存（基钦）周期的「库存」与「需求」轴

数据源：国家统计局
- 工业增加值：AKShare `macro_china_industrial_value_added`（同比 / 累计同比）
- 工业企业主要经济指标：统计局新站 esData 接口

为什么不用 akshare 的 `macro_china_nbs_nation`：
本机 curl_cffi 会话加载证书链失败（SSL error 77），该函数无法运行；
旧版 easyquery 接口对本机 IP 返回 403。因此这里直接用 requests 访问新站
外部接口（queryIndexTreeAsync / queryIndicatorsByCid / stream/esData），
三个接口都是统计局官网前端实际使用的公开接口。
"""
from __future__ import annotations

import re
import warnings
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import akshare as ak
import pandas as pd
import requests

warnings.filterwarnings("ignore")

NBS_BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external"
NBS_REFERER = "https://data.stats.gov.cn/dg/website/page.html"
# 月度数据根节点；接口会返回，这里只作兜底
NBS_ROOT_FALLBACK = "fc982599aa684be7969d7b90b1bd0e84"
# 工业 > 工业企业主要经济指标
NBS_PATH = ("工业", "工业企业主要经济指标")

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


def _parse_cn_month(s) -> pd.Timestamp:
    """"2026年09月份" → Timestamp(2026-09-01)"""
    m = re.search(r"(\d{4})年(\d{1,2})月", str(s))
    if m:
        return pd.Timestamp(year=int(m.group(1)), month=int(m.group(2)), day=1)
    return pd.NaT


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": _UA,
        "Referer": NBS_REFERER,
        "Accept": "application/json, text/plain, */*",
    })
    return s


# ------------------------------------------------------------------
# 统计局新站接口
# ------------------------------------------------------------------

def _tree(session: requests.Session, pid: str) -> List[dict]:
    r = session.get(f"{NBS_BASE}/new/queryIndexTreeAsync",
                    params={"pid": pid, "code": 1}, timeout=25)
    r.raise_for_status()
    return r.json().get("data", [])


def _resolve_catalog(session: requests.Session, names: Sequence[str]) -> tuple[str, str]:
    """按目录名逐级下钻，返回 (叶子 cid, 根节点 id)"""
    root_nodes = _tree(session, "")
    if not root_nodes:
        raise RuntimeError("统计局目录树为空")
    root_id = root_nodes[0]["_id"]

    pid = root_id
    for name in names:
        children = _tree(session, pid)
        matched = [n for n in children if n.get("name") == name]
        if not matched:
            available = "、".join(n.get("name", "") for n in children[:15])
            raise RuntimeError(f"统计局目录中找不到「{name}」，同级目录有：{available}")
        pid = matched[0]["_id"]
    return pid, root_id


def _indicators(session: requests.Session, cid: str) -> List[dict]:
    r = session.get(f"{NBS_BASE}/new/queryIndicatorsByCid",
                    params={"cid": cid, "dt": "", "name": ""}, timeout=25)
    r.raise_for_status()
    return r.json().get("data", {}).get("list", [])


def _es_data(session: requests.Session, cid: str, root_id: str,
             indicator_ids: List[str], start: str, end: str) -> List[dict]:
    """拉取时间序列，start/end 形如 201601 / 202609"""
    payload = {
        "cid": cid,
        "indicatorIds": indicator_ids,
        "daCatalogId": "",
        "das": [{"text": "全国", "value": "000000000000"}],
        "showType": "1",
        "rootId": root_id,
        "dts": [f"{start}MM-{end}MM"],
    }
    r = session.post(f"{NBS_BASE}/stream/esData", json=payload, timeout=40)
    r.raise_for_status()
    return r.json().get("data", [])


def _pick(indicator_list: List[dict], prefix: str) -> Optional[dict]:
    for item in indicator_list:
        if item.get("i_showname", "").strip().startswith(prefix):
            return item
    return None


# ------------------------------------------------------------------
# 采集函数
# ------------------------------------------------------------------

def fetch_value_added() -> pd.DataFrame:
    """规模以上工业增加值同比（当月 / 累计）"""
    df = ak.macro_china_industrial_value_added()
    df["日期"] = df["月份"].apply(_parse_cn_month)
    df = df.rename(columns={"同比增长": "当月同比", "累计增长": "累计同比"})
    keep = ["日期", "当月同比", "累计同比"]
    df = df[[c for c in keep if c in df.columns]]
    df = df.dropna(subset=["日期"]).sort_values("日期").reset_index(drop=True)
    for col in ("当月同比", "累计同比"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _monthly_yoy(cum: pd.Series, prev_cum: pd.Series) -> pd.Series:
    """由「本年累计」与「上年同期累计」推算单月同比（%）

    统计局 1—2 月合并发布，故 2 月值即 1—2 月合计，1 月无单月数据。
    """
    out: Dict[pd.Timestamp, float] = {}
    for ts in cum.index:
        month = ts.month
        if month == 1:
            continue
        if month == 2:
            cur = cum.loc[ts]
            prev = prev_cum.loc[ts]
        else:
            prev_ts = pd.Timestamp(year=ts.year, month=month - 1, day=1)
            if prev_ts not in cum.index:
                continue
            cur = cum.loc[ts] - cum.loc[prev_ts]
            prev = prev_cum.loc[ts] - prev_cum.loc[prev_ts]
        if pd.notna(cur) and pd.notna(prev) and prev > 0:
            out[ts] = (float(cur) / float(prev) - 1.0) * 100.0
    return pd.Series(out).sort_index()


def fetch_enterprise_metrics(start: str = "201601") -> pd.DataFrame:
    """工业企业产成品存货、营业收入（月度）

    返回列：
      日期 / 产成品存货 / 产成品存货_上年同期 / 产成品存货同比
      / 营业收入累计 / 营业收入_上年累计 / 营业收入累计同比 / 营业收入当月同比
    """
    session = _session()
    cid, root_id = _resolve_catalog(session, NBS_PATH)
    indicators = _indicators(session, cid)

    wanted = {
        "产成品存货": "产成品存货本月末",
        "产成品存货_上年同期": "产成品存货上年同期",
        "产成品存货同比": "产成品存货增减",
        "营业收入累计": "营业收入累计值",
        "营业收入_上年累计": "营业收入上年同期累计值",
        "营业收入累计同比": "营业收入累计增长",
    }
    id_map: Dict[str, str] = {}
    for key, prefix in wanted.items():
        hit = _pick(indicators, prefix)
        if hit is None:
            raise RuntimeError(f"统计局指标中找不到「{prefix}」")
        id_map[key] = hit["_id"]

    end = pd.Timestamp.today().strftime("%Y%m")
    raw = _es_data(session, cid, root_id, list(id_map.values()), start, end)
    if not raw:
        raise RuntimeError("统计局 esData 返回空数据")

    id_to_key = {v: k for k, v in id_map.items()}
    rows = []
    for period in raw:
        period_name = period.get("name", "")
        ts = _parse_cn_month(period_name)
        if pd.isna(ts):
            continue
        row = {"日期": ts}
        for value in period.get("values", []):
            key = id_to_key.get(value.get("_id"))
            if not key:
                continue
            v = value.get("value")
            row[key] = pd.to_numeric(v, errors="coerce") if v not in (None, "") else None
        rows.append(row)

    df = pd.DataFrame(rows).sort_values("日期").reset_index(drop=True)
    for col in wanted:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # 单月同比：需要完整的上年同期累计值
    if {"营业收入累计", "营业收入_上年累计"}.issubset(df.columns):
        cum = df.set_index("日期")["营业收入累计"].dropna()
        prev = df.set_index("日期")["营业收入_上年累计"].dropna()
        common = cum.index.intersection(prev.index)
        yoy = _monthly_yoy(cum.loc[common], prev.loc[common])
        df = df.merge(
            yoy.rename("营业收入当月同比").reset_index().rename(columns={"index": "日期"}),
            on="日期", how="left",
        )
    return df


def fetch_all(cache_dir: Optional[str] = None, use_cache: bool = True) -> Dict[str, pd.DataFrame]:
    """采集工业增加值与工业企业经济效益，带本地缓存"""
    cache_path = Path(cache_dir) / "industrial.csv" if cache_dir else None
    if use_cache and cache_path and cache_path.exists():
        cached = pd.read_csv(cache_path, parse_dates=["日期"])
        if len(cached) > 24:
            print(f"  工业数据：使用缓存 {cache_path.name}（{cached['日期'].max():%Y-%m}）")
            enterprise = cached
        else:
            enterprise = pd.DataFrame()
    else:
        enterprise = pd.DataFrame()

    if enterprise.empty:
        try:
            enterprise = fetch_enterprise_metrics()
            if cache_path:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                enterprise.to_csv(cache_path, index=False, encoding="utf-8-sig")
        except Exception as exc:  # 网络或接口变更时不让整条管线挂掉
            print(f"  [警告] 工业企业效益抓取失败：{exc}")
            if cache_path and cache_path.exists():
                enterprise = pd.read_csv(cache_path, parse_dates=["日期"])
                print("  [警告] 已回退到旧缓存")

    try:
        value_added = fetch_value_added()
    except Exception as exc:
        print(f"  [警告] 工业增加值抓取失败：{exc}")
        value_added = pd.DataFrame()

    return {"value_added": value_added, "enterprise": enterprise}
