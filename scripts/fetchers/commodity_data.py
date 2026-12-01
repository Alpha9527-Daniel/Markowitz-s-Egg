"""
商品数据采集（供博客数据管线调用）

数据源：AKShare 新浪外盘期货（不受东方财富限流影响）
覆盖：黄金 XAU、原油 CL、铜 HG、白银 SI、天然气 NG

输出标准化 DataFrame，由 chart_gen.py 转成 ECharts option JSON。
"""
import warnings

import akshare as ak
import pandas as pd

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


def fetch_all(cache_dir: str = ".cache/data/commodity_cache") -> dict:
    """采集全部商品，返回 {key: DataFrame}，并缓存 CSV"""
    from pathlib import Path

    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)

    result = {}
    for key in COMMODITIES:
        try:
            df = fetch_commodity(key)
            df.to_csv(cache / f"{key}.csv", index=False, encoding="utf-8-sig")
            result[key] = df
            print(f"  [商品] {COMMODITIES[key]['name']}: {len(df)} 条")
        except Exception as e:
            print(f"  [商品] {key} 获取失败: {e}")
    return result


if __name__ == "__main__":
    data = fetch_all()
    for k, df in data.items():
        print(k, len(df), df["收盘"].iloc[-1])
