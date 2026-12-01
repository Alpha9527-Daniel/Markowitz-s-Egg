"""
宏观数据采集（供博客数据管线调用）

将原先散落的 matplotlib 脚本（CPI/PPI/PMI/杠杆率/CGPI）
重构为统一的数据采集函数，返回标准化 DataFrame，
由 chart_gen.py 转成 ECharts option JSON。

数据源：AKShare（公开数据）
"""
import re
import warnings

import akshare as ak
import pandas as pd

try:  # update.py 以 scripts/ 为导入根；unittest 也可能按 scripts.* 导入
    from utils.pipeline import cached_frames
except ImportError:  # pragma: no cover
    from scripts.utils.pipeline import cached_frames

warnings.filterwarnings("ignore")


def _parse_cn_month(s):
    """把 "2024年01月份" / "2024年01月" 转成 Timestamp"""
    s = str(s)
    m = re.search(r"(\d{4})年(\d{1,2})月", s)
    if m:
        return pd.Timestamp(f"{m.group(1)}-{m.group(2)}-01")
    return pd.NaT


def fetch_cpi() -> pd.DataFrame:
    """中国 CPI（同比/环比，全国/城市/农村/食品/非食品）"""
    df = ak.macro_china_cpi()
    df["日期"] = df["月份"].apply(_parse_cn_month)
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_ppi() -> pd.DataFrame:
    """中国 PPI（当月同比/环比）"""
    df = ak.macro_china_ppi()
    # 兼容不同版本的列名
    if "月份" in df.columns:
        df["日期"] = df["月份"].apply(_parse_cn_month)
        df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_pmi() -> pd.DataFrame:
    """中国制造业 PMI"""
    df = ak.macro_china_pmi()
    if "日期" not in df.columns:
        # 部分版本用"月份"列
        if "月份" in df.columns:
            df["日期"] = df["月份"].apply(_parse_cn_month)
        elif "date" in df.columns:
            df["日期"] = pd.to_datetime(df["date"])
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_m2() -> pd.DataFrame:
    """中国 M2 货币供应量（同比）"""
    try:
        df = ak.macro_china_money_supply_em()
    except Exception:
        # 回退到新浪源
        df = ak.macro_china_money_supply_sina()
    if "日期" not in df.columns:
        for col in ["月份", "统计时间", "date"]:
            if col in df.columns:
                df["日期"] = pd.to_datetime(df[col], errors="coerce")
                break
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_cgpi() -> pd.DataFrame:
    """中国企业商品价格指数（CGPI）"""
    df = ak.macro_china_cgpi()
    df["日期"] = df["月份"].apply(_parse_cn_month)
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_leverage() -> pd.DataFrame:
    """中国宏观杠杆率（NIFD）"""
    df = ak.macro_china_leverage_nifd()
    df["日期"] = pd.to_datetime(df["年份"])
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_gdp() -> pd.DataFrame:
    """中国 GDP（季度绝对值与同比）"""
    df = ak.macro_china_gdp()
    # 日期列兼容
    if "日期" not in df.columns:
        for col in ["季度", "时间"]:
            if col in df.columns:
                df["日期"] = df[col].astype(str)
                break
    return df


def fetch_lpr() -> pd.DataFrame:
    """中国 LPR 贷款市场报价利率（1Y/5Y）"""
    df = ak.interest_rate_lpr_em()
    # 强制转换日期列（该接口日期列是 object 类型）
    if "日期" in df.columns:
        df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_reserve_ratio() -> pd.DataFrame:
    """中国存款准备金率（大型/中小型）"""
    df = ak.macro_china_reserve_requirement_ratio()
    return df


def fetch_money_supply() -> pd.DataFrame:
    """中国货币供应量（M0/M1/M2，东方财富源，含同比）"""
    df = ak.macro_china_money_supply_em()
    if "日期" not in df.columns:
        for col in ["月份", "统计时间", "date"]:
            if col in df.columns:
                df["日期"] = pd.to_datetime(df[col], errors="coerce")
                break
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_social_finance() -> pd.DataFrame:
    """中国新增信贷（社融 SSL 接口不可用，用新增信贷近似）"""
    df = ak.macro_china_new_financial_credit()
    if "日期" not in df.columns:
        if "月份" in df.columns:
            df["日期"] = df["月份"].apply(_parse_cn_month)
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_shibor() -> pd.DataFrame:
    """上海银行间同业拆放利率 SHIBOR（全期限）"""
    df = ak.interest_rate_shibor_js()
    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_cn_us_yield() -> pd.DataFrame:
    """中美国债收益率（2/5/10/30年 + 期限利差）"""
    df = ak.bond_zh_us_yield_em()
    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.sort_values("日期").reset_index(drop=True)
    return df


def fetch_usd_cny() -> pd.DataFrame:
    """美元兑人民币汇率（央行中间价，新浪源）"""
    from datetime import datetime, timedelta

    end = datetime.now().strftime("%Y%m%d")
    start = (datetime.now() - timedelta(days=365 * 3)).strftime("%Y%m%d")
    df = ak.fx_boc_rate_sina(symbol="美元", start_date=start, end_date=end)
    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.sort_values("日期").reset_index(drop=True)
    return df


# 数据源注册表：key 为指标名，value 为采集函数
# 分为「核心宏观」和「利率走廊」两组，便于看板分类
FETCHERS = {
    "cpi": fetch_cpi,
    "ppi": fetch_ppi,
    "pmi": fetch_pmi,
    "m2": fetch_m2,
    "cgpi": fetch_cgpi,
    "leverage": fetch_leverage,
    "gdp": fetch_gdp,
    "lpr": fetch_lpr,
    "reserve_ratio": fetch_reserve_ratio,
    "money_supply": fetch_money_supply,
    "social_finance": fetch_social_finance,
    "shibor": fetch_shibor,
    "cn_us_yield": fetch_cn_us_yield,
    "usd_cny": fetch_usd_cny,
}


def fetch_all(cache_dir: str = "data/macro_cache", use_cache: bool = True,
              offline: bool = False) -> dict:
    """采集全部宏观指标；在线读新鲜缓存，离线只读缓存，失败回退旧缓存。

    `gdp` 的「日期」是「2026年第1季度」这类文本，不能被通用日期解析覆盖；
    其余接口的日期列统一转成 datetime。
    """
    date_cols = {name: (() if name == "gdp" else ("日期",))
                 for name in FETCHERS}
    result = cached_frames(
        "宏观", FETCHERS, cache_dir,
        use_cache=use_cache, offline=offline, max_age_hours=12,
        date_cols=date_cols,
        validator=lambda df: len(df) > 0,
    )
    for name, df in result.items():
        print(f"  [宏观] {name}: {len(df)} 条")
    return result
