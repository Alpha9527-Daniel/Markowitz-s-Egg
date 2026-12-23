"""个股诊断：单只 A 股的十年行情 + 估值 + 财报排雷科目。

数据源各管一段，别混：

1. 日线 OHLC（新浪 `stock_zh_a_hist_sina`，前复权）——蜡烛图主序列。
   东财 push2（stock_zh_a_hist_em）对高频请求限流凶，本站统一走新浪。
2. PE_TTM（百度股市通 `stock_zh_valuation_baidu`，近十年）——蜡烛图右轴。
3. 股息率（自建）——东方财富/乐咕的个股股息率历史接口已下线，
   用「分红明细的每股派息（不复权）÷ 当日不复权收盘价」滚动 12 个月构造，
   与同花顺/理杏仁的「静态股息率」口径一致。
4. 财报三表与关键指标（新浪 `stock_financial_report_sina` /
   `stock_financial_abstract`）——健康度指标的全部科目。
5. 质押比例（东财 `stock_gpzy_pledge_ratio_em`，按最近交易日快照）——实控人质押。

坑：
- 新浪日线的 symbol 必须带市场前缀：sh 6 开头、sz 0/3 开头；百度/财报用纯 6 位。
- 财务摘要的季度数据是「年初至今累计」，算同比/占收比必须同年同期比较，
  直接拿 Q3 跟 Q4 比会得到假信号。
- 东财质押快照按交易日给，取最近有数据的日期，周末/节假日往前找。
- 「股息率」百分号口径：派息是每 10 股派 X 元，除以 10 才是每股股息。

CI 固化约定（GitHub Actions 每天全量跑，无本地缓存、网络更易抖动）：
- 所有 AKShare 调用统一走 _call_with_retry，失败指数退避重试，避免单次抖动
  让整次诊断降级；接口清单/参数固定在 SOURCES 契约里，便于核对版本升级影响。
- 行业用申万一级成分反查，固化成 data/stock-industry.json 随仓库提交；CI 直接
  读表，不再每次抓 31 张成分表（更不依赖会被限流的东财 push2）。
- 缓存命中优先：在线时也接受 12h 内的缓存，减少打接口；完全失败时保留旧缓存。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import akshare as ak
import pandas as pd

try:
    from utils.pipeline import tag_meta
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import tag_meta

CACHE_HOURS = 12
YAERS = 10

# 接口契约：升级 akshare 后按这张表逐个回归即可，参数与口径都固定在这里。
SOURCES: dict[str, dict[str, str]] = {
    "price": {"api": "stock_zh_a_hist_sina", "params": "adjust=qfq, 近十年", "use": "蜡烛图 OHLC"},
    "pe": {"api": "stock_zh_valuation_baidu", "params": "市盈率(TTM), 近十年", "use": "K 线右轴"},
    "dividend": {"api": "stock_history_dividend_detail + stock_zh_a_hist_sina",
                 "params": "派息每10股/10, 不复权价, 滚动12M", "use": "股息率序列"},
    "financials": {"api": "stock_financial_abstract + stock_financial_report_sina",
                   "params": "摘要 + 资产负债表/利润表/现金流量表", "use": "健康度科目"},
    "pledge": {"api": "stock_gpzy_pledge_ratio_em", "params": "最近交易日全市场快照",
               "use": "实控人质押率"},
    "industry": {"api": "index_first_info_sw + index_stock_cons",
                 "params": "申万一级 31 行业成分反查", "use": "个股行业标注"},
    "stock_list": {"api": "stock_info_a_code_name", "params": "全量代码名称表", "use": "搜索联想"},
}


def _call_with_retry(fn: Callable[..., Any], *args: Any,
                     tries: int = 3, wait: float = 1.0, **kwargs: Any) -> Any:
    """统一的网络调用重试：指数退避，最后一次异常原样抛出交由调用方降级。

    AKShare 各接口对抖动/限流的表现不一，散落在函数里的 try 无法统一调参。
    这里把重试集中，CI 里网络瞬时失败可在 1+2 秒内自愈，不触发整次降级。
    """
    last: Exception | None = None
    for i in range(max(1, tries)):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if i < tries - 1:
                time.sleep(wait * (2 ** i))
    raise last  # type: ignore[misc]


def norm_code(raw: str) -> tuple[str, str]:
    """把用户输入的代码规范化成 (纯6位, 新浪带前缀)。

    支持 000001 / 000001.SH / 000001.SS / sh000001 / sz000001 / 600519 等。
    返回 (pure, sina_symbol)；无法识别时 pure 为大写原串、sina 为空。
    """
    s = str(raw or "").strip().upper().replace(" ", "")
    s = s.replace(".SH", "").replace(".SS", "").replace(".SZ", "").replace(".BJ", "")
    s = s.replace("SH", "").replace("SZ", "").replace("BJ", "")
    if not s.isdigit():
        return s, ""
    pure = s.zfill(6)
    if pure.startswith(("6", "9")):
        market = "sh"
    elif pure.startswith(("0", "3", "2")):
        market = "sz"
    elif pure.startswith(("8", "4")):
        market = "bj"
    else:
        market = "sh"
    return pure, f"{market}{pure}"


def _fresh(path: Path, hours: float = CACHE_HOURS) -> bool:
    if not path.exists():
        return False
    return (datetime.now().timestamp() - path.stat().st_mtime) < hours * 3600


def _done(name: str, df, meta: dict):
    return tag_meta("个股诊断", name, df, meta)


def _read_csv(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    try:
        return pd.read_csv(path)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 1. 日线 OHLC（新浪，前复权）
# ---------------------------------------------------------------------------
def fetch_price(pure: str, sina: str, cache_dir: Path,
                use_cache: bool = True, offline: bool = False,
                years: int = YAERS):
    """近 N 年前复权日线 → date/open/close/low/high（ECharts 蜡烛图顺序）。"""
    path = Path(cache_dir) / f"{pure}_price.csv"
    end = datetime.now().strftime("%Y%m%d")
    start = (datetime.now() - timedelta(days=365 * years + 10)).strftime("%Y%m%d")
    cached = _read_csv(path)
    if cached is not None and len(cached) and (offline or (use_cache and _fresh(path))):
        return _done("price", cached, {"source": "新浪日线（缓存）", "cache": True})
    if offline:
        return _done("price", cached if cached is not None else pd.DataFrame(),
                     {"source": "none", "cache": True, "stale": cached is None})
    try:
        raw = _call_with_retry(ak.stock_zh_a_hist_sina, symbol=sina,
                               start_date=start, end_date=end, adjust="qfq")
        out = pd.DataFrame({
            "date": pd.to_datetime(raw["date"]).dt.strftime("%Y-%m-%d"),
            "open": pd.to_numeric(raw["open"], errors="coerce"),
            "close": pd.to_numeric(raw["close"], errors="coerce"),
            "low": pd.to_numeric(raw["low"], errors="coerce"),
            "high": pd.to_numeric(raw["high"], errors="coerce"),
        }).dropna().sort_values("date").reset_index(drop=True)
        if out.empty:
            raise ValueError("日线返回空表")
        out.to_csv(path, index=False, encoding="utf-8")
        return _done("price", out, {"source": "新浪日线（前复权）", "cache": False})
    except Exception as exc:  # noqa: BLE001
        if cached is not None and len(cached):
            return _done("price", cached, {
                "source": "新浪日线（旧缓存）", "cache": True, "stale": True,
                "warning": str(exc)[:120]})
        return _done("price", pd.DataFrame(), {"source": "none", "cache": False,
                                               "warning": str(exc)[:120]})


# ---------------------------------------------------------------------------
# 2. PE_TTM（百度股市通）
# ---------------------------------------------------------------------------
def fetch_pe(pure: str, cache_dir: Path,
             use_cache: bool = True, offline: bool = False):
    """PE_TTM 历史 → date/value。"""
    path = Path(cache_dir) / f"{pure}_pe.csv"
    cached = _read_csv(path)
    if cached is not None and len(cached) and (offline or (use_cache and _fresh(path))):
        return _done("pe", cached, {"source": "百度估值（缓存）", "cache": True})
    if offline:
        return _done("pe", cached if cached is not None else pd.DataFrame(),
                     {"source": "none", "cache": True, "stale": cached is None})
    try:
        raw = _call_with_retry(ak.stock_zh_valuation_baidu, symbol=pure,
                               indicator="市盈率(TTM)", period="近十年")
        out = pd.DataFrame({
            "date": pd.to_datetime(raw["date"]).dt.strftime("%Y-%m-%d"),
            "value": pd.to_numeric(raw["value"], errors="coerce"),
        }).dropna().sort_values("date").reset_index(drop=True)
        if out.empty:
            raise ValueError("PE 返回空表")
        out.to_csv(path, index=False, encoding="utf-8")
        return _done("pe", out, {"source": "百度股市通 PE_TTM", "cache": False})
    except Exception as exc:  # noqa: BLE001
        if cached is not None and len(cached):
            return _done("pe", cached, {"source": "百度估值（旧缓存）", "cache": True,
                                        "stale": True, "warning": str(exc)[:120]})
        return _done("pe", pd.DataFrame(), {"source": "none", "cache": False,
                                            "warning": str(exc)[:120]})


# ---------------------------------------------------------------------------
# 3. 股息率（分红明细 + 不复权价，滚动 12 个月）
# ---------------------------------------------------------------------------
def fetch_dividend(pure: str, sina: str, cache_dir: Path,
                   use_cache: bool = True, offline: bool = False,
                   years: int = YAERS):
    """构造股息率时间序列 → date/value（%）。

    每股股息 = 每 10 股派息 / 10；对每一天，取过去 365 天内除权的每股派息之和，
    除以当日不复权收盘价 × 100。没有派息记录的日期继承最近一次结果（阶梯状）。
    """
    path = Path(cache_dir) / f"{pure}_div.csv"
    cached = _read_csv(path)
    if cached is not None and len(cached) and (offline or (use_cache and _fresh(path))):
        return _done("dividend", cached, {"source": "分红构造（缓存）", "cache": True})
    if offline:
        return _done("dividend", cached if cached is not None else pd.DataFrame(),
                     {"source": "none", "cache": True, "stale": cached is None})
    try:
        # 不复权价：新浪 stock_zh_a_hist_sina 的 adjust="" 返回原始价
        end = datetime.now().strftime("%Y%m%d")
        start = (datetime.now() - timedelta(days=365 * years + 10)).strftime("%Y%m%d")
        px = _call_with_retry(ak.stock_zh_a_hist_sina, symbol=sina,
                              start_date=start, end_date=end, adjust="")
        px = pd.DataFrame({
            "date": pd.to_datetime(px["date"]),
            "close": pd.to_numeric(px["close"], errors="coerce"),
        }).dropna().sort_values("date")

        div = _call_with_retry(ak.stock_history_dividend_detail, symbol=pure, indicator="分红")
        events = []
        for _, r in div.iterrows():
            ex = pd.to_datetime(r.get("除权除息日"), errors="coerce")
            cash = pd.to_numeric(r.get("派息"), errors="coerce")
            if pd.isna(ex) or pd.isna(cash) or cash <= 0:
                continue
            events.append((ex, cash / 10.0))  # 每 10 股 → 每股
        events.sort()

        rows = []
        for dt, close in zip(px["date"], px["close"]):
            ttm = sum(v for d, v in events if d <= dt < d + timedelta(days=365))
            rows.append({"date": dt.strftime("%Y-%m-%d"),
                         "value": round(ttm / close * 100, 3) if close > 0 else None})
        out = pd.DataFrame(rows).dropna().sort_values("date").reset_index(drop=True)
        if out.empty:
            raise ValueError("股息率构造为空")
        out.to_csv(path, index=False, encoding="utf-8")
        return _done("dividend", out, {"source": "分红明细×不复权价（滚动12M）", "cache": False})
    except Exception as exc:  # noqa: BLE001
        if cached is not None and len(cached):
            return _done("dividend", cached, {"source": "分红构造（旧缓存）", "cache": True,
                                              "stale": True, "warning": str(exc)[:120]})
        return _done("dividend", pd.DataFrame(), {"source": "none", "cache": False,
                                                  "warning": str(exc)[:120]})


# ---------------------------------------------------------------------------
# 4. 财报：关键指标摘要 + 三大原始报表
# ---------------------------------------------------------------------------
def fetch_financials(pure: str, sina: str, cache_dir: Path,
                     use_cache: bool = True, offline: bool = False):
    """返回 {abstract, balance, income, cash} 四个 DataFrame。"""
    paths = {k: Path(cache_dir) / f"{pure}_fin_{k}.csv"
             for k in ("abstract", "balance", "income", "cash")}
    cached = {k: _read_csv(v) for k, v in paths.items()}
    if offline or (use_cache and all(c is not None and len(c) for c in cached.values())
                   and all(_fresh(v) for v in paths.values())):
        return cached, {"source": "新浪财报（缓存）", "cache": True}

    if offline:
        return cached, {"source": "none", "cache": True, "stale": True}

    out = dict(cached)
    errors = []
    try:
        abs_df = _call_with_retry(ak.stock_financial_abstract, symbol=pure)
        abs_df.to_csv(paths["abstract"], index=False, encoding="utf-8")
        out["abstract"] = abs_df
    except Exception as exc:  # noqa: BLE001
        errors.append(f"摘要:{exc}"[:80])

    for key, indicator in (("balance", "资产负债表"), ("income", "利润表"),
                           ("cash", "现金流量表")):
        try:
            df = _call_with_retry(ak.stock_financial_report_sina, symbol=sina, indicator=indicator)
            df.to_csv(paths[key], index=False, encoding="utf-8")
            out[key] = df
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{indicator}:{exc}"[:80])

    meta = {"source": "新浪财报三表 + 摘要", "cache": False}
    if errors:
        meta["warning"] = "；".join(errors[:2])
    return out, meta


# ---------------------------------------------------------------------------
# 5. 质押比例（东财快照，按最近交易日）
# ---------------------------------------------------------------------------
def _pledge_snapshot(cache_dir: Path) -> pd.DataFrame | None:
    """全市场质押快照按天共享：多只股票批量诊断不再各拉一次全市场。

    批处理 30 只时若每只都请求一次 `stock_gpzy_pledge_ratio_em`，既慢又容易
    触发限流；把最近一次成功快照存成 `pledge_snapshot_YYYYMMDD.csv`，当天内
    复用，接口失败时回退最近一份历史快照（质押是低频月度数据，不追求当日）。
    """
    cache_dir = Path(cache_dir)
    today = datetime.now().strftime("%Y%m%d")
    files = sorted(cache_dir.glob("pledge_snapshot_*.csv"), reverse=True)
    # 当日快照 12 小时内直接复用
    for f in files[:1]:
        if f.stem.endswith(today) and _fresh(f, CACHE_HOURS):
            try:
                return pd.read_csv(f, dtype={"股票代码": str})
            except Exception:  # noqa: BLE001
                pass
    snap = None
    used_day = ""
    if not files or not files[0].stem.endswith(today):
        for back in range(0, 8):
            day = (datetime.now() - timedelta(days=back)).strftime("%Y%m%d")
            try:
                candidate = _call_with_retry(
                    ak.stock_gpzy_pledge_ratio_em, date=day, tries=2, wait=0.6)
            except Exception:  # noqa: BLE001
                continue
            if candidate is None or candidate.empty or "股票代码" not in candidate.columns:
                continue
            snap, used_day = candidate, day
            break
        if snap is not None:
            try:
                snap.to_csv(cache_dir / f"pledge_snapshot_{used_day}.csv", index=False,
                            encoding="utf-8-sig")
            except Exception:  # noqa: BLE001
                pass
    if snap is None and files:
        try:
            snap = pd.read_csv(files[0], dtype={"股票代码": str})
        except Exception:  # noqa: BLE001
            snap = None
    return snap


def fetch_pledge(pure: str, cache_dir: Path,
                 use_cache: bool = True, offline: bool = False):
    """从质押比例全市场快照里取该股 → {ratio, date}。"""
    path = Path(cache_dir) / f"{pure}_pledge.json"
    import json
    cached = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            cached = None
    if cached is not None and (offline or (use_cache and _fresh(path, 72))):
        return cached, {"source": "东财质押快照（缓存）", "cache": True}
    if offline:
        return cached or {}, {"source": "none", "cache": True, "stale": cached is None}
    try:
        snap = _pledge_snapshot(cache_dir)
        df = None
        used_day = ""
        if snap is not None and len(snap) and "股票代码" in snap.columns:
            hit = snap[snap["股票代码"].astype(str).str.zfill(6) == pure]
            if len(hit):
                df = hit.iloc[0]
                used_day = str(df.get("交易日期", "")).replace("-", "") or ""
        if df is None:
            out = {"ratio": None, "date": "", "note": "无质押记录或接口暂缺"}
        else:
            out = {"ratio": float(df.get("质押比例", 0) or 0),
                   "date": str(df.get("交易日期", used_day)),
                   "shares": float(df.get("质押股数", 0) or 0),
                   "mv": float(df.get("质押市值", 0) or 0)}
        path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out, {"source": "东方财富质押比例快照", "cache": False}
    except Exception as exc:  # noqa: BLE001
        if cached is not None:
            return cached, {"source": "东财质押（旧缓存）", "cache": True,
                            "stale": True, "warning": str(exc)[:120]}
        return {}, {"source": "none", "cache": False, "warning": str(exc)[:120]}


# ---------------------------------------------------------------------------
# 6. 行业（申万一级；固化表优先，在线仅用于重建固化表）
# ---------------------------------------------------------------------------
def load_industry_map(snapshot_dir: Path) -> dict[str, str]:
    """读随仓库提交的固化映射 {6位代码: 申万一级行业名}。"""
    path = Path(snapshot_dir) / "stock-industry.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("map", {}) if isinstance(data, dict) else {}
    except Exception:
        return {}


def rebuild_industry_map(snapshot_dir: Path) -> dict[str, str]:
    """在线重建固化表：申万一级 31 行业 → 成分股反查（不依赖东财 push2）。

    只在人工维护/季度更新时手动跑；CI 每天只读固化表，避免 31 次网络请求。
    """
    inds = _call_with_retry(ak.index_first_info_sw)
    m: dict[str, str] = {}
    failed = []
    for _, r in inds.iterrows():
        code = str(r["行业代码"]).split(".")[0]
        name = str(r["行业名称"])
        try:
            cons = _call_with_retry(ak.index_stock_cons, symbol=code, tries=2, wait=0.8)
            for c in cons["品种代码"].astype(str).str.zfill(6):
                m[c] = name
        except Exception:  # noqa: BLE001
            failed.append(name)
    path = Path(snapshot_dir) / "stock-industry.json"
    path.write_text(json.dumps({"map": m, "source": "申万一级行业成分反查",
                                "updated": datetime.now().strftime("%Y-%m-%d"),
                                "failed": failed}, ensure_ascii=False, indent=1), encoding="utf-8")
    return m


def fetch_industry(pure: str, snapshot_dir: Path) -> tuple[str | None, dict]:
    """取个股行业：固化表命中即返回，meta 标记为缓存。"""
    m = load_industry_map(snapshot_dir)
    if pure in m:
        return m[pure], {"source": "申万一级行业（固化表）", "cache": True}
    return None, {"source": "none", "cache": True, "stale": True}


# ---------------------------------------------------------------------------
# 7. 股票名称（搜索框联想用，A 股全量名单）
# ---------------------------------------------------------------------------
def fetch_stock_list(cache_dir: Path, use_cache: bool = True,
                     offline: bool = False):
    """A 股实时名单 → [{code, name}]，缓存 7 天。"""
    path = Path(cache_dir) / "stock_list.json"
    import json
    cached = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            cached = None
    if cached and (offline or (use_cache and _fresh(path, 24 * 7))):
        return cached, {"source": "A 股名单（缓存）", "cache": True}
    if offline:
        return cached or [], {"source": "none", "cache": True, "stale": not cached}
    try:
        # 优先用「代码-名称」静态映射接口：不依赖 push2 行情，东财限流时仍可用
        df = _call_with_retry(ak.stock_info_a_code_name, tries=3, wait=1.0)
        out = [{"code": str(r["code"]).zfill(6), "name": str(r["name"]).strip()}
               for _, r in df.iterrows()]
        path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out, {"source": "A 股代码名称表", "cache": False}
    except Exception as exc:  # noqa: BLE001
        if cached:
            return cached, {"source": "A 股名单（旧缓存）", "cache": True,
                            "stale": True, "warning": str(exc)[:120]}
        return [], {"source": "none", "cache": False, "warning": str(exc)[:120]}
