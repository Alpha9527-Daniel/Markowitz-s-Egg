"""
流动性层数据采集（日频）。

两个口径，都不是"最标准"的那个，原因写在下面，别当没看见：

1. FDR007（银银间回购定盘利率 7 天）
   标准做法是 DR007（存款类机构质押式回购 7 天加权平均），但央行/交易中心
   没有公开免费接口能批量取历史。FDR007 是同一个市场的定盘利率，参与者同为
   存款类机构，和 DR007 日间差异通常 0-5bp，方向和拐点一致。
   来源：中国外汇交易中心（AKShare 经 chinamoney 取），只返回最近约一年。

2. 3Y / 5Y AA 中票 − 同期限国债 = 信用利差
   为什么用 AA 而不是 AAA：AAA 主体几乎不违约，利差主要反映流动性溢价，
   对"信用收缩"这个信号不敏感。AA 才是真正会走阔的那一档。
   为什么不用国开债做基准：中债曲线接口这里只给国债/中票/商金债三条，
   国开不在其中。国债做无风险基准是教科书口径，可接受。

   硬限制：chinamoney 的收盘曲线接口**只开放最近 3 个月**（不是一年），
   单次查询上限一个月。所以信用利差没有长历史，分位只能做近 3 个月口径，
   不能当"历史极值"用。替代方案 bond_china_yield 能给一年，但会被限流
   （连续拉几次就返回空表），不能作为主源。这一点写在 limitations 里。
"""
from __future__ import annotations

import time
from pathlib import Path

import akshare as ak
import pandas as pd

# 分位与展示窗口
CREDIT_WINDOW_MONTHS = 4  # 接口实际只给近 3 个月，多要一个月防缺口
_THROTTLE = 0.6  # 秒，避免把 chinamoney 打急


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


def fetch_repo_fixing(
    cache_dir: Path, use_cache: bool = True, offline: bool = False
) -> tuple[pd.DataFrame, dict]:
    """银银间回购定盘利率（%），日频。返回 (date, fdr001, fdr007) 升序表。

    一次请求同时给 001 / 007 / 014 三个期限，只取前两个：
    隔夜是资金面最灵敏的一端，7 天是政策传导的中枢，14 天及以上噪声大。
    """
    path = Path(cache_dir) / "repo_fixing.csv"
    cached = _load_cache(path)

    if offline:
        if cached is not None and len(cached):
            return cached, {"source": "银银间回购定盘利率（本地缓存）", "cache": True}
        return pd.DataFrame(columns=["date", "fdr001", "fdr007"]), {"source": "none", "cache": False}

    if use_cache and cached is not None and len(cached) > 100:
        # 接口一次就给全量，命中缓存就不再打网络
        return cached, {"source": "银银间回购定盘利率（本地缓存）", "cache": True}

    df = ak.interest_rate_repo_query_cm(symbol="银银间回购定盘利率")
    out = pd.DataFrame({
        "date": pd.to_datetime(df["date"]),
        "fdr001": pd.to_numeric(df["FDR001"], errors="coerce"),
        "fdr007": pd.to_numeric(df["FDR007"], errors="coerce"),
    }).dropna(subset=["fdr007"]).sort_values("date").reset_index(drop=True)
    _save_cache(path, out)
    return out, {"source": "中国外汇交易中心 FDR001 / FDR007（银银间回购定盘利率）", "cache": False}


def _month_ranges(months: int) -> list[tuple[str, str]]:
    """从今天往回数 months 个月，切成 [(start, end)]，每段不超过一个月。"""
    today = pd.Timestamp.today().normalize()
    ranges = []
    # 收到 1 而不是 0：i=1 那段的 end 已经等于今天，i=0 只会多出一次
    # start==end 的空请求（每次要 20–30 秒），纯浪费。
    for i in range(months, 0, -1):
        end = (today - pd.DateOffset(months=max(i - 1, 0))).normalize()
        start = (today - pd.DateOffset(months=i)).normalize()
        if start > end:
            start, end = end, start
        ranges.append((start.strftime("%Y%m%d"), end.strftime("%Y%m%d")))
    # 补齐今天：最后一段的 end 是今天，但若落在周末不会有数据，不影响
    # 去重（i=0 和 i=1 可能落在同一天）
    seen, uniq = set(), []
    for r in ranges:
        if r not in seen:
            seen.add(r)
            uniq.append(r)
    return uniq


def _pull_curve(symbol: str, start: str, end: str, tenor: float) -> pd.Series:
    """拉一条曲线指定期限的到期收益率，返回按日期索引的 Series。"""
    df = ak.bond_zh_close_yield_cm(
        symbol=symbol, period="1", start_date=start, end_date=end
    )
    if df is None or not len(df):
        return pd.Series(dtype=float)
    df = df.copy()
    df["日期"] = pd.to_datetime(df["日期"])
    df["期限"] = pd.to_numeric(df["期限"], errors="coerce")
    d = df[df["期限"] == tenor].sort_values("日期")
    if not len(d):
        return pd.Series(dtype=float)
    return pd.Series(
        pd.to_numeric(d["到期收益率"], errors="coerce").values, index=d["日期"].values
    )


def fetch_credit_spread(
    cache_dir: Path,
    tenor: float = 5.0,
    months: int = CREDIT_WINDOW_MONTHS,
    use_cache: bool = True,
    offline: bool = False,
    refresh_months: int = 3,
) -> tuple[pd.DataFrame, dict]:
    """AA 中票 − 国债（同期限，bp）。返回 (date, aa, gb, spread)。"""
    path = Path(cache_dir) / f"credit_curve_{tenor:g}y.csv"
    cached = _load_cache(path)
    label = f"中债 AA 中票 {tenor:g}Y − 国债 {tenor:g}Y"

    if offline:
        if cached is not None and len(cached):
            return cached, {"source": f"{label}（本地缓存）", "cache": True}
        return pd.DataFrame(columns=["date", "aa", "gb", "spread"]), {"source": "none", "cache": False}

    # 缓存够新就直接用：这个接口一个月要 30–60 秒，没必要每次重拉。
    # 五个交易日内都算新，超过就增量补最近三个月。
    if use_cache and cached is not None and len(cached) > 60:
        last = pd.to_datetime(cached["date"]).max()
        if last >= pd.Timestamp.today().normalize() - pd.Timedelta(days=5):
            return cached, {"source": f"{label}（本地缓存）", "cache": True}

    # 首次要补满窗口；有缓存就只补最近几个月（覆盖修订与新增）
    need_months = months if (cached is None or not len(cached)) else max(refresh_months, 2)
    frames = []
    for start, end in _month_ranges(need_months):
        try:
            aa = _pull_curve("中短期票据(AA)", start, end, tenor)
            time.sleep(_THROTTLE)
            aaa = _pull_curve("中短期票据(AAA)", start, end, tenor)
            time.sleep(_THROTTLE)
            gb = _pull_curve("国债", start, end, tenor)
            time.sleep(_THROTTLE)
        except Exception as exc:  # 单月失败不拖垮整体
            print(f"    [warn] {start}-{end} 拉取失败：{type(exc).__name__}")
            continue
        if not len(aa) or not len(gb):
            continue
        frames.append(pd.DataFrame({"aa": aa, "aaa": aaa, "gb": gb}))

    if not frames:
        if cached is not None and len(cached):
            return cached, {"source": f"{label}（拉取失败，用本地缓存）", "cache": True}
        return pd.DataFrame(columns=["date", "aa", "aaa", "gb", "spread"]), {"source": "none", "cache": False}

    fresh = pd.concat(frames)
    fresh.index = pd.to_datetime(fresh.index)
    fresh = fresh[~fresh.index.duplicated(keep="last")]

    if cached is not None and len(cached):
        keep = [c for c in ["aa", "aaa", "gb"] if c in cached.columns]
        old = cached.set_index("date")[keep]
        fresh = pd.concat([old, fresh])
        fresh = fresh[~fresh.index.duplicated(keep="last")]

    out = fresh.sort_index().dropna()
    out["spread"] = (out["aa"] - out["gb"]) * 100  # 转 bp
    out["premium"] = (out["aa"] - out["aaa"]) * 100  # AA 相对 AAA 的等级溢价
    cutoff = pd.Timestamp.today().normalize() - pd.DateOffset(months=months + 1)
    out = out[out.index >= cutoff]
    out = out.reset_index().rename(columns={"index": "date"})

    _save_cache(path, out)
    return out, {"source": label, "cache": False}
