"""方法与数据总页：数据来源、口径、模型版本日志、数据截止日历。

全部取自现成文件：
  - data/freshness.json：每个模块的 as_of / 频率 / 容忍窗口 → 截止日历
  - data/model-changelog.json：人工维护的口径变更日志
  - 各模块 JSON 自带的 limitations 字段 → 已知边界
不在模板里做派生计算，页面只负责展示。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

from utils.json_io import write_json

# 每个模块的来源与口径（与 freshness.SPECS 的 key 对齐）
SOURCES: Dict[str, Dict[str, str]] = {
    "market-snapshot": {"source": "中债 / 央行 / 东财 / 新浪等，由各模块汇总",
                         "method": "只汇总各模块最新读数，不改口径"},
    "macro-indicators": {"source": "国家统计局、中国人民银行（经 AKShare / 东财）",
                          "method": "增长 = 信用脉冲、M1-M2、PMI 动能加权；通胀 = CPI、PPI 加权，输出 0–100 分位"},
    "cycle-matrix": {"source": "中债、A 股指数、商品指数（本地缓存）",
                     "method": "普林格六阶段：按先行/同步/滞后资产顶底次序分阶段，月度换阶段需连续两月确认"},
    "industrial": {"source": "国家统计局 · 工业企业效益表",
                    "method": "需求 = 营业收入单月同比 3 月均值（3×MAD 缩尾）；库存 = 产成品存货同比"},
    "money-credit": {"source": "中国人民银行 · M2 与新增人民币贷款",
                      "method": "横轴 M2 同比 3 月均值，纵轴新增贷款 12 个月滚动和的同比变化（信用脉冲）"},
    "commodity-axis": {"source": "东方财富 大宗商品价格指数、中证商品期货指数、统计局 PPI",
                        "method": "6 个月动量符号决定方向；两条序列基期不同，只比方向不比点位"},
    "commodity": {"source": "新浪 / 东财 / 腾讯 商品行情",
                  "method": "主力连续合约收盘价，日频；比价为作者衍生指标"},
    "commodity-cot": {"source": "CFTC Commitments of Traders（Legacy Futures Only）",
                       "method": "周度持仓；净头寸 = 多 − 空（万手）；持仓占比与 z 分数为作者衍生指标"},
    "ng-fundamentals": {"source": "EIA 周度天然气库存、NOAA 度日",
                         "method": "库存偏离 5 年均值，度日看需求"},
    "bond": {"source": "中债 国债收益率曲线（经东财 / AKShare）；5 年期国债 ETF 前复权日线",
              "method": "2/5/10/30Y 关键期限与月变动、曲线形态；期限利差与分位从 2002 年起；ETF 体检为价格收益"},
    "liquidity": {"source": "外汇交易中心 FDR001 / FDR007、中债 AA 中票 − 国债、中债中票分等级曲线",
                  "method": "资金面看定盘利率分位，信用看 5Y AA 中票利差与 AAA+→A 分等级利差阶梯；分位窗口见各读数标注"},
    "real-rates": {"source": "FRED（DFII10 / T10YIE）、中美国债配对表、中国 CPI",
                   "method": "美债实际利率 = 10Y TIPS；中美利差同日配对；中国实际利率 = 10Y − CPI 同比"},
    "fed-dots": {"source": "美联储 SEP 经济预测摘要",
                  "method": "每位参与者年末联邦基金利率预测中位数；当前目标区间单列"},
    "policy-rates": {"source": "中国人民银行公开市场业务公告",
                      "method": "OMO 隔夜 / 7 天逆回购操作利率，按最近一次操作日"},
    "fx": {"source": "外汇管理局中间价、新浪离岸与交叉盘",
            "method": "人民币兑美元中间价与 CNH、欧元/日元交叉汇率"},
    "trade": {"source": "中国海关总署",
               "method": "进出口金额与同比，月度"},
    "population": {"source": "世界银行 WDI、联合国人口展望",
                    "method": "总量、年龄结构与出生数，年度"},
    "unlock": {"source": "东方财富限售解禁日历、A 股行情",
                "method": "月度解禁市值与大盘收益对照"},
    "stock-diagnosis": {"source": "东方财富 / 新浪行情、财报与质押数据",
                         "method": "十年估值分位、股息率、财务排雷（红/黄/绿）"},
    "events": {"source": "公开财经日历",
                "method": "未来 180 天重要事件，按影响资产标注"},
    "industry": {"source": "Industry-Insight · 申万一级行业看板",
                  "method": "PE / 换手 / ROE / 加权 ROE 的历史分位与近期收益"},
    "tech-credit": {"source": "DTCC 掉期数据仓库（SDR）成交回报",
                     "method": "5 年期单名 CDS 利差（bp），日频"},
    "allocation": {"source": "四只 ETF 前复权日线（沪深300 / 科创50 / 5年国债 / 黄金）",
                    "method": "EWMA 协方差 + 风险平价 + 月度再平衡；无风险利率 rf=1.5%；配置概览用 bl-compare 对照 BL 目标"},
    "bl-compare": {"source": "沪深300 / 科创50 / 5年国债 / 黄金 ETF 前复权日线；已提交的 data/bl-target.json",
                    "method": "自当前观点首次生效日（effective_since）起算：风险平价月度再平衡 vs BL 目标每月回到目标，同成本；不足 60 个交易日不展示年化与夏普"},
    "sample-portfolios": {"source": "上证综合全收益指数等",
                           "method": "固定样本组合的收益与风险指标"},
    "us-curve": {"source": "FRED（DGS2 / DGS5 / DGS10 / DGS30 / BAA10Y / BAMLC0A0CM / BAMLH0A0HYM2）",
                  "method": "美债到期收益率曲线；信用利差用 Baa−10Y（1986 起）与美银 IG/HY OAS"},
    "signals": {"source": "本页五个模型的本地汇总",
                 "method": "每日快照，周度 diff 与月度复盘；一致度只度量方向是否同向"},
    "cma": {"source": "公开市场收益率、回测协方差与作者假设",
             "method": "预期收益 = 无风险利率 + 风险溢价（假设明示）；压力测试为情景假设"},
    "global-macro": {"source": "FRED（美国就业/通胀、ECB 存款便利利率、日本短端、美元指数）、本地汇率",
                      "method": "同比与分位；日本用 3 个月银行间利率代理"},
}

MODULE_FILES = [
    ("money-credit", "货币-信用"),
    ("liquidity", "流动性图谱"),
    ("macro-indicators", "宏观指标层"),
    ("real-rates", "全球利率"),
    ("us-curve", "美债曲线与信用利差"),
    ("commodity-cot", "商品 COT"),
    ("commodity-axis", "商品轴"),
    ("industrial", "工业与库存"),
    ("bond", "固收收益率"),
    ("fx", "人民币汇率"),
    ("tech-credit", "科技信用"),
    ("allocation", "组合回测"),
    ("signals", "每日信号快照"),
    ("cma", "预期收益与压力测试"),
    ("global-macro", "全球宏观"),
]

# 模块自身没有 limitations 数组时，用这里的说明兜底
EXTRA_LIMITS: Dict[str, List[str]] = {
    "bond": ["中债曲线只保留日频关键期限；分位从 2002 年起，更早口径不可比"],
    "commodity-cot": ["COT 为每周二持仓、周五公布的滞后数据，不能当作实时资金流"],
    "signals": ["快照历史从本次上线开始积累；周度/月度对比在积累满 7 天 / 跨月后才有效"],
    "cma": ["预期收益是假设拼出来的，不是预测；情景冲击为作者设定的历史类比，不外推概率"],
    "global-macro": ["日本与欧元区政策利率来自 FRED 代理序列，可能滞后于央行最新决议"],
}


def _load(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _parse_date(value: Any) -> date | None:
    text = str(value or "")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def build(data_dir: Path, changelog_path: Path, target_path: Path) -> Dict[str, Any]:
    data_dir = Path(data_dir)
    fresh = _load(data_dir / "freshness.json")
    changelog = _load(changelog_path)

    sources: List[Dict[str, Any]] = []
    cutoff: List[Dict[str, Any]] = []
    today = date.today()

    for item in fresh.get("items", []):
        key = item.get("key")
        meta = SOURCES.get(key, {"source": "见各模块 JSON", "method": "见模块页面口径说明"})
        sources.append({
            "key": key,
            "label": item.get("label"),
            "source": meta["source"],
            "method": meta["method"],
            "frequency": item.get("frequency"),
            "as_of": item.get("as_of"),
            "status": item.get("status"),
            "detail": item.get("detail"),
        })

        observed = item.get("observed")
        threshold = int(item.get("threshold_days") or 0)
        obs_date = _parse_date(observed)
        deadline = (obs_date + timedelta(days=threshold)).isoformat() if obs_date and threshold else None
        days_left = (obs_date + timedelta(days=threshold) - today).days if obs_date and threshold else None
        cutoff.append({
            "key": key,
            "label": item.get("label"),
            "frequency": item.get("frequency"),
            "observed": observed,
            "as_of": item.get("as_of"),
            "threshold_days": threshold,
            "age_days": item.get("age_days"),
            "deadline": deadline,
            "days_left": days_left,
            "status": item.get("status"),
        })
    cutoff.sort(key=lambda x: (x.get("deadline") or "9999", x.get("label") or ""))

    # 已知边界：从各模块 JSON 的 limitations 汇总
    limits: List[Dict[str, Any]] = []
    for stem, label in MODULE_FILES:
        doc = _load(data_dir / f"{stem}.json")
        rows = doc.get("limitations")
        if isinstance(rows, list) and rows:
            limits.append({"module": label, "items": [str(x) for x in rows]})
        elif stem in EXTRA_LIMITS:
            limits.append({"module": label, "items": EXTRA_LIMITS[stem]})
    for stem, label in MODULE_FILES:
        if stem not in EXTRA_LIMITS:
            continue
        if any(l["module"] == label for l in limits):
            continue
        doc = _load(data_dir / f"{stem}.json")
        items = list(EXTRA_LIMITS[stem])
        note = doc.get("note")
        if isinstance(note, str) and note and stem == "commodity-cot":
            items.insert(0, note)
        limits.append({"module": label, "items": items})

    payload = {
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "freshness_checked_at": fresh.get("checked_at"),
        "ok_count": fresh.get("ok_count"),
        "total": fresh.get("total"),
        "stale": fresh.get("stale", []),
        "sources": sources,
        "cutoff": cutoff,
        "limitations": limits,
        "changelog": changelog.get("entries", []),
        "note": ("数据截止日历按「观测日 + 容忍窗口」给出最晚复核日；窗口按发布频率留了节假日余量，"
                 "超过只提示核验，不自动隐藏旧读数。口径版本号是本站内部版本，不是软件发布版本。"),
    }
    write_json(Path(target_path), payload)
    return payload
