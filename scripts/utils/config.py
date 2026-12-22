"""全局配置：路径、板块配置、数据源 token"""
import os
from pathlib import Path

# 博客根目录：utils/config.py 的上上级是 scripts，再上一级是博客根
ROOT = Path(__file__).resolve().parent.parent.parent

CONTENT_DIR = ROOT / "content"
CHARTS_DIR = ROOT / "static" / "charts"
# 注意：Hugo 会把 data/ 当站点数据目录解析，缓存必须放到非 data 目录
DATA_DIR = ROOT / ".cache" / "data"
# 首页 Hero 栏市场摘要（这个才是 Hugo 真正要读的站点数据）
SNAPSHOT_DIR = ROOT / "data"

# 缓存目录
MACRO_CACHE = DATA_DIR / "macro_cache"
COMMODITY_CACHE = DATA_DIR / "commodity_cache"
ALLOCATION_CACHE = DATA_DIR / "allocation_cache"
INDUSTRIAL_CACHE = DATA_DIR / "industrial_cache"
CREDIT_CACHE = DATA_DIR / "credit_cache"
LIQUIDITY_CACHE = DATA_DIR / "liquidity_cache"
FINANCE_CACHE = DATA_DIR / "finance_cache"
RATES_CACHE = DATA_DIR / "rates_cache"
TRADE_CACHE = DATA_DIR / "trade_cache"
FX_CACHE = DATA_DIR / "fx_cache"
POPULATION_CACHE = DATA_DIR / "population_cache"
POLICY_CACHE = DATA_DIR / "policy_cache"
UNLOCK_CACHE = DATA_DIR / "unlock_cache"
SAMPLE_CACHE = DATA_DIR / "sample_cache"
STOCK_CACHE = DATA_DIR / "stock_diagnosis_cache"
INDEX_CACHE = DATA_DIR / "index_quote_cache"
CHAIN_CACHE = DATA_DIR / "chain_cache"
TECH_CREDIT_CACHE = DATA_DIR / "tech_credit_cache"
NG_CACHE = DATA_DIR / "ng_cache"

# 一级栏目 → 二级子栏目（与 hugo.toml params.sections 对应）
SECTIONS = {
    "macro": {
        "name": "宏观",
        "subs": {
            "cycle": "周期矩阵",
            "rate": "利率走廊",
            "liquidity": "流动性图谱",
            "trade": "进出口贸易",
            "fx": "全球汇率",
            "demographic": "人口趋势",
        }
    },
    "equity": {
        "name": "权益",
        "subs": {
            "industry": "行业洞察",
            "diagnosis": "个股诊断",
            "unlock": "解禁速览",
            "events": "事件驱动",
            "chain": "产业链",
            "tech-credit": "科技信用",
        }
    },
    "bond": {
        "name": "固收",
        "subs": {
            "rate": "利率研判",
            "credit": "信用观察",
        }
    },
    "commodity": {
        "name": "商品",
        "subs": {
            "energy": "能源",
            "metal": "金属",
            "alternatives": "另类资产",
        }
    },
    "allocation": {
        "name": "配置",
        "subs": {
            "framework": "配置框架",
            "backtest": "组合回测",
            "quiz": "配置测验",
            "bl": "BL 配置器",
        }
    },
}

# 宏观指标配置
MACRO_INDICATORS = {
    "cpi": {"name": "CPI同比", "unit": "%"},
    "ppi": {"name": "PPI同比", "unit": "%"},
    "pmi": {"name": "制造业PMI", "unit": ""},
    "m2": {"name": "M2同比", "unit": "%"},
}

# Tushare token（可选，从环境变量读取）
TUSHARE_TOKEN = os.getenv("TUSHARE_TOKEN", "")
