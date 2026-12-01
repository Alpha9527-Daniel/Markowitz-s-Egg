"""
商品数据采集（供博客数据管线调用）

数据源：AKShare 新浪外盘期货（不受东方财富限流影响）
覆盖：黄金 XAU、原油 CL、铜 HG、白银 SI、天然气 NG

输出标准化 DataFrame，由 chart_gen.py 转成 ECharts option JSON。
"""
import warnings

import akshare as ak
import pandas as pd

try:
    from utils.pipeline import cached_frames
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import cached_frames

warnings.filterwarnings("ignore")

# 商品代码 → 中文名 + 单位
COMMODITIES = {
    "gold": {"symbol": "XAU", "name": "COMEX黄金", "unit": "美元/盎司"},
    "oil": {"symbol": "CL", "name": "WTI原油", "unit": "美元/桶"},
    "copper": {"symbol": "HG", "name": "COMEX铜", "unit": "美分/磅"},
    "silver": {"symbol": "SI", "name": "COMEX白银", "unit": "美元/盎司"},
    "ng": {"symbol": "NG", "name": "天然气", "unit": "美元/百万英热"},
}


def fetch_commodity(key: str) -> pd.DataFrame:
    """采集单个商品的历史数据（新浪源）"""
    cfg = COMMODITIES[key]
    df = ak.futures_foreign_hist_sina(symbol=cfg["symbol"])
    df = df.rename(columns={"date": "日期", "close": "收盘"})
    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_all(cache_dir: str = ".cache/data/commodity_cache",
              use_cache: bool = True, offline: bool = False) -> dict:
    """采集全部商品，统一走缓存 / 离线 / 失败回退策略。"""
    fetchers = {key: (lambda k=key: fetch_commodity(k)) for key in COMMODITIES}
    result = cached_frames(
        "商品", fetchers, cache_dir,
        use_cache=use_cache, offline=offline, max_age_hours=12,
        date_cols={key: ("日期",) for key in COMMODITIES},
        validator=lambda df: len(df) > 0 and "收盘" in df.columns,
    )
    for key, df in result.items():
        print(f"  [商品] {COMMODITIES[key]['name']}: {len(df)} 条")
    return result


if __name__ == "__main__":
    data = fetch_all()
    for k, df in data.items():
        print(k, len(df), df["收盘"].iloc[-1])
