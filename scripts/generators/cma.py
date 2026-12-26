"""CMA（Capital Market Assumptions，预期收益）与情景压力测试。

预期收益不是预测，而是把「无风险利率 + 风险溢价」的假设摊开写清楚，让组合
预期收益可被审视、可被反驳：

  预期收益 = 无风险利率 rf + 风险溢价（每个资产的假设单独列在 rows[].build_up）

  - rf 与回测统一取 1.5%（allocation.parameters.rf）
  - 沪深300：rf + 权益风险溢价 5.5%
  - 标普500（人民币计价）：rf + 海外权益风险溢价 4.5%，汇率假设中性
  - 5 年国债 ETF：取当前 10Y 国债收益率作为持有收益近似（来自 data/bond.json）
  - 黄金：rf + 长期实际溢价 1.0%

波动率与协方差矩阵来自 data/bl-config.json（四资产 EWMA 协方差），
组合权重来自 data/allocation.json 当前策略权重。

压力测试为作者设定的历史类比情景（单次静态冲击，不再平衡、不计相关性变化），
只回答「如果明天重演某段冲击，按当前权重会亏多少」，不外推概率。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.json_io import write_json

# 每个资产的风险溢价假设（%），页面上原样展示
PREMIUM_ASSUMPTIONS = {
    "equity": {"label": "权益风险溢价", "premium": 0.055,
               "basis": "长期 A 股股权风险溢价假设；不区分风格与估值起点"},
    "global": {"label": "海外权益风险溢价", "premium": 0.045,
               "basis": "标普500 长期股权风险溢价；人民币计价，汇率假设中性"},
    "bond": {"label": "持有收益（当前 10Y 国债）", "premium": None,
             "basis": "以当前 10Y 国债收益率作为 5 年国债 ETF 的预期持有收益近似"},
    "gold": {"label": "长期实际溢价", "premium": 0.010,
             "basis": "黄金长期实际回报约 0.8–1.2%，取 1.0% 作为风险溢价假设"},
}

# 历史类比情景：对四类资产的百分比冲击（作者设定的静态情景，不是模型预测）
# window：对应的历史真实区间（用于页面标注「这段冲击对应哪段时间」，让假设可溯源）
# kind：历史类比（真实回撤）还是作者假设（无直接历史对照）
SCENARIOS = [
    {"key": "gfc", "name": "2008 式流动性危机",
     "basis": "全球金融危机：权益腰斩、黄金被阶段性抛售、国债避险",
     "kind": "历史类比", "window": "2007-10 ~ 2009-03（沪深300 期间最大回撤约 72%）",
     "shocks": {"equity": -0.45, "global": -0.35, "bond": 0.06, "gold": -0.15}},
    {"key": "taper", "name": "2013 缩减恐慌",
     "basis": "美联储退出 QE：美债利率跳升、黄金大跌、新兴市场权益承压",
     "kind": "历史类比", "window": "2013-05 ~ 2013-12（缩减恐慌至利率跳升）",
     "shocks": {"equity": -0.12, "global": -0.10, "bond": -0.05, "gold": -0.18}},
    {"key": "a2015", "name": "2015 A 股调整",
     "basis": "杠杆牛破裂：A 股急跌，海外与国债影响有限，黄金小幅波动",
     "kind": "历史类比", "window": "2015-06 ~ 2016-01（上证指数高点回落约 49%）",
     "shocks": {"equity": -0.35, "global": -0.05, "bond": 0.04, "gold": -0.05}},
    {"key": "covid", "name": "2020 疫情冲击",
     "basis": "全球停摆：权益急跌、国债上涨、黄金先跌后涨（这里取恐慌期首轮）",
     "kind": "历史类比", "window": "2020-02 ~ 2020-03（标普500 约 34% 急跌）",
     "shocks": {"equity": -0.25, "global": -0.20, "bond": 0.04, "gold": -0.08}},
    {"key": "2022", "name": "2022 股债双杀",
     "basis": "通胀与加息：权益与债券同跌，黄金小幅承压，美元走强",
     "kind": "历史类比", "window": "2022-01 ~ 2022-09（股债相关性由负转正，经典同步回撤）",
     "shocks": {"equity": -0.22, "global": -0.18, "bond": -0.04, "gold": -0.03}},
    {"key": "stagflation", "name": "滞胀深化（作者情景）",
     "basis": "增长下台阶、通胀黏性：债跌股跌，黄金因避险与抗通胀上行",
     "kind": "作者假设", "window": "无直接历史对照——这是对当前周期向后外推的假设情景，不是历史回撤",
     "shocks": {"equity": -0.20, "global": -0.12, "bond": -0.05, "gold": 0.12}},
    {"key": "corr1", "name": "相关性→1 的极端同跌",
     "basis": "所有资产相关性同时向 1 收敛（流动性挤兑下的极端情形）：权益、债券、黄金、海外资产同向下跌，"
             "对冲完全失效。这是压力上界，不是某个历史片段的再现，用于回答「最坏情况下债能不能兜住」。",
     "kind": "压力上界", "window": "理论极端情景（相关性完美同跌），无单一历史对照",
     "shocks": {"equity": -0.30, "global": -0.25, "bond": -0.05, "gold": -0.10}},
]

DEFAULT_ORDER = ["equity", "bond", "gold", "global"]
KEY_BY_CLASS = {"权益": "equity", "固收": "bond", "黄金": "gold", "海外权益": "global"}
DEFAULT_NAMES = {"equity": "沪深300ETF", "bond": "5年期国债ETF",
                 "gold": "黄金ETF", "global": "标普500ETF"}
CLASS_BY_KEY = {"equity": "权益", "bond": "固收", "gold": "黄金", "global": "海外权益"}


def _load(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build(data_dir: Path, target_path: Path,
          market: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """market 可选：{"order":[...], "names":{...}, "vols":{...}, "cov":[[...]]}；
    由 update_cma 用回测同一份四资产价格面板算 EWMA 协方差后传入（与回测同口径）。
    未传入时退回 bl-config 的三资产协方差 + 默认波动率。"""
    data_dir = Path(data_dir)
    alloc = _load(data_dir / "allocation.json")
    bl = _load(data_dir / "bl-config.json")
    bond = _load(data_dir / "bond.json")

    order: List[str] = list((market or {}).get("order") or DEFAULT_ORDER)
    names_map: Dict[str, str] = dict(DEFAULT_NAMES)
    if market and isinstance(market.get("names"), dict):
        names_map.update(market["names"])
    for a in bl.get("assets") or []:
        if isinstance(a, dict) and a.get("key") in names_map:
            names_map.setdefault(a["key"], a.get("name"))
    vol_map: Dict[str, float] = dict((market or {}).get("vols") or {})
    if not vol_map:
        for a in bl.get("assets") or []:
            if isinstance(a, dict):
                vol_map[a.get("key")] = float(a.get("vol") or 0.0)
    cov: List[List[float]] = list((market or {}).get("cov") or [])
    if not cov and bl.get("order") == order:
        cov = bl.get("cov") or []
    rf = float((alloc.get("parameters") or {}).get("rf") or 0.015)
    # bond.json 里的 cn10y 是百分数（1.52 表示 1.52%），转成小数参与计算
    cn10y_pct = float((bond.get("cn10y") or {}).get("value") or 1.5)
    cn10y = cn10y_pct / 100.0

    # 当前策略权重（百分比 → 小数），按 KEY_BY_CLASS 映射
    weights: Dict[str, float] = {k: 0.0 for k in order}
    for w in alloc.get("weights") or []:
        key = KEY_BY_CLASS.get(str(w.get("asset_class") or ""))
        if key:
            weights[key] = float(w.get("weight") or 0) / 100.0
    has_weights = any(v > 0 for v in weights.values())

    rows: List[Dict[str, Any]] = []
    er_map: Dict[str, float] = {}
    for key in order:
        name = names_map.get(key) or key
        vol = float(vol_map.get(key) or 0)
        prem = PREMIUM_ASSUMPTIONS.get(key) or {}
        if key == "bond":
            er = cn10y
            build_up = f"当前 10Y 国债 {cn10y_pct:.2f}%"
        else:
            p = float(prem.get("premium") or 0.0)
            er = rf + p
            build_up = f"rf {rf * 100:.1f}% + {prem.get('label', '风险溢价')} {p * 100:.1f}%"
        er_map[key] = er
        excess = er - rf
        rows.append({
            "key": key,
            "name": name,
            "asset_class": CLASS_BY_KEY.get(key, name),
            "expected_return": round(er * 100, 2),
            "risk_premium": round((er - rf) * 100, 2),
            "volatility": round(vol * 100, 1),
            "sharpe": round(excess / vol, 2) if vol else None,
            "build_up": build_up,
            "basis": prem.get("basis") or "",
            "weight": round(weights.get(key, 0.0) * 100, 2) if has_weights else None,
        })

    # 组合预期收益与波动：w'μ、sqrt(w'Σw)
    portfolio = None
    if has_weights:
        w_vec = [weights.get(k, 0.0) for k in order]
        er_p = sum(w * er_map.get(k, 0.0) for w, k in zip(w_vec, order))
        var_p = 0.0
        if cov:
            for i, ki in enumerate(order):
                for j, kj in enumerate(order):
                    try:
                        c = float(cov[i][j])
                    except (IndexError, TypeError, ValueError):
                        c = 0.0
                    var_p += w_vec[i] * w_vec[j] * c
        vol_p = var_p ** 0.5 if var_p > 0 else 0.0
        portfolio = {
            "expected_return": round(er_p * 100, 2),
            "volatility": round(vol_p * 100, 2),
            "sharpe": round((er_p - rf) / vol_p, 2) if vol_p else None,
            "rf": round(rf * 100, 2),
            "weights": {k: round(weights.get(k, 0.0) * 100, 2) for k in order},
        }

    scenarios: List[Dict[str, Any]] = []
    for sc in SCENARIOS:
        contributions: List[Dict[str, Any]] = []
        total = 0.0
        for key in order:
            shock = float(sc["shocks"].get(key, 0.0))
            w = weights.get(key, 0.0) if has_weights else 0.0
            contrib = w * shock * 100  # 百分点
            total += contrib
            contributions.append({
                "key": key,
                "name": names_map.get(key) or key,
                "shock": round(shock * 100, 1),
                "weight": round(w * 100, 2),
                "contrib_pp": round(contrib, 2),
            })
        scenarios.append({
            "key": sc["key"],
            "name": sc["name"],
            "basis": sc["basis"],
            "kind": sc.get("kind", "历史类比"),
            "window": sc.get("window", ""),
            "shocks": {k: round(v * 100, 1) for k, v in sc["shocks"].items()},
            "impact_pct": round(total, 2),
            "contributions": contributions,
        })

    payload = {
        "as_of": datetime.now().strftime("%Y-%m-%d"),
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "rf": round(rf * 100, 2),
        "cn10y": round(cn10y_pct, 2),
        "horizon": "长期（5 年以上）年化假设",
        "rows": rows,
        "portfolio": portfolio,
        "scenarios": scenarios,
        "assumptions": [
            f"无风险利率 rf = {rf * 100:.1f}%，与组合回测一致",
            "权益类预期收益 = rf + 风险溢价；国债预期收益 = 当前 10Y 国债收益率；黄金 = rf + 长期实际溢价",
            "波动率与协方差来自四资产 EWMA 协方差（近 500 个交易日），只刻画历史联动",
            "情景冲击是对历史片段的静态近似，不是概率预测，也不含再平衡、流动性与相关性跳变",
        ],
        "limitations": [
            "CMA 是假设驱动，不是预测：风险溢价每调整 1 个百分点，权益预期收益同步变化 1 个百分点",
            "历史协方差在危机中会失效（相关性向 1 收敛），压力测试的静态冲击可能低估尾部相关性风险",
            "标普500 以人民币计价，汇率假设中性；实际汇率波动会显著改变海外资产的人民币回报",
            "未计入税费、申赎费率、ETF 跟踪误差与流动性折扣",
        ],
        "note": ("这张表的用途不是告诉你「该赚多少」，而是让你看见自己的预期收益来自哪些假设、"
                 "在什么情景下会被证伪；如果假设不成立，组合的预期收益也随之作废。"),
    }
    write_json(Path(target_path), payload)
    return payload
