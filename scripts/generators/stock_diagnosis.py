"""个股诊断：把采集到的单只股票数据压成 payload + 两张 ECharts option。

健康度指标参考「陈杰森财报排雷」框架，但只做可核验的量化项：
三条保命口诀里能自动算的两条（应收/营收、经营现金流/净利润）+ 扣非质量、
商誉、质押，再加一组常规指标。审计意见、四季度调节、保理出表等定性项
无法从公开接口稳定拿到，放进 note 里交给读者自己核对，不假装能算。

状态灯三档：ok（绿灯）/ warn（黄灯）/ danger（红灯）；阈值按通识口径，
行业差异（银行天生高应收、地产天生高少数股东权益）在 note 里说明，不做一刀切。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

from generators.chart_gen import (
    COLOR_ACCENT, COLOR_AXIS, COLOR_DOWN, COLOR_INK_2, COLOR_SPLIT,
    COLOR_SURFACE, COLOR_TEXT, COLOR_UP, _axis_line, _base_option, _split_line,
)
from utils.json_io import write_json


# 图表全局字体是 Consolas 等宽（数字好看），但中文会回退到宋体，字形与
# 拉丁字母不协调。图例/提示框里出现中文时单独指定无衬线中文栈。
CJK_FONT = '"Noto Sans SC", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'


# 常见股票名称兜底：名单接口整体失败时至少让默认页有名字
NAME_FALLBACK = {
    "000001": "平安银行", "000002": "万科A", "000858": "五粮液",
    "000333": "美的集团", "002594": "比亚迪", "300750": "宁德时代",
    "600519": "贵州茅台", "600036": "招商银行", "601318": "中国平安",
    "601899": "紫金矿业", "600030": "中信证券", "601012": "隆基绿能",
}


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _num(v) -> Optional[float]:
    try:
        f = float(v)
        return None if pd.isna(f) else f
    except (TypeError, ValueError):
        return None


def _series(df: Optional[pd.DataFrame], label: str) -> Dict[str, float]:
    """从财务摘要 DataFrame 里取某个指标的全期 {报告日: 值}。"""
    if df is None or df.empty or "指标" not in df.columns:
        return {}
    hit = df[df["指标"].astype(str) == label]
    if hit.empty:
        return {}
    row = hit.iloc[0]
    out = {}
    for col in df.columns:
        if str(col).isdigit() and len(str(col)) == 8:
            v = _num(row[col])
            if v is not None:
                out[str(col)] = v
    return out


def _date_key(v) -> str:
    """报告日统一成 YYYYMMDD 字符串；兼容浮点 20260930.0 / 2026-09-30。"""
    s = str(v).replace("-", "").strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s


def _report(df: Optional[pd.DataFrame], *subjects: str) -> Dict[str, float]:
    """从三大原始报表里取某科目的全期 {报告日: 值}。

    subject 是**列名**（如「应收账款」），不是报告日——早期版本误用科目名去
    筛「报告日」列，命中恒为空，导致所有原始报表科目都显示「—」。
    这里按列名精确匹配优先、包含匹配兜底，取全表所有报告日的值；多个候选
    科目按传入顺序取第一个存在的（如银行用「客户存款(吸收存款)」）。
    """
    if df is None or df.empty or "报告日" not in df.columns:
        return {}
    col = None
    for subject in subjects:
        for c in df.columns:
            if str(c) == subject:
                col = c
                break
        if col is not None:
            break
    if col is None:
        for subject in subjects:
            for c in df.columns:
                if subject in str(c):
                    col = c
                    break
            if col is not None:
                break
    if col is None:
        return {}
    out: Dict[str, float] = {}
    for _, r in df.iterrows():
        key = _date_key(r["报告日"])
        v = _num(r[col])
        if v is not None:
            out[key] = v
    return out


def _report_any(df: Optional[pd.DataFrame], *subjects: str) -> Dict[str, float]:
    """多列按报告日合并取数：每个报告日取第一个非空值。

    新浪三表的季报会只披露合计科目（例如 Q3 只有「固定资产及清理合计」，
    明细列「固定资产净额」为 NaN），单列取数会把整期数据判成缺失。
    """
    if df is None or df.empty or "报告日" not in df.columns:
        return {}
    cols = [c for c in df.columns if str(c) in subjects]
    if not cols:
        cols = [c for s in subjects for c in df.columns if s in str(c)]
    out: Dict[str, float] = {}
    for _, r in df.iterrows():
        key = _date_key(r["报告日"])
        for c in cols:
            v = _num(r[c])
            if v is not None:
                out[key] = v
                break
    return out


def _latest(d: Dict[str, float]) -> tuple[Optional[str], Optional[float]]:
    if not d:
        return None, None
    k = max(d)
    return k, d[k]


def _light(value: Optional[float], warn: float, danger: float,
           direction: str = "high", soft: bool = False) -> str:
    """按阈值判断状态灯。direction=high 表示值越大越危险。"""
    if value is None:
        return "na"
    if direction == "high":
        level = "danger" if value >= danger else ("warn" if value >= warn else "ok")
    else:
        level = "danger" if value <= danger else ("warn" if value <= warn else "ok")
    if soft and level == "danger":
        level = "warn"  # 软阈值：只提示不判死
    return level


def _fmt_money(v: Optional[float]) -> str:
    if v is None:
        return "—"
    a = abs(v)
    if a >= 1e8:
        return f"{v / 1e8:.2f} 亿"
    if a >= 1e4:
        return f"{v / 1e4:.0f} 万"
    return f"{v:.0f}"


# ---------------------------------------------------------------------------
# 健康度计算
# ---------------------------------------------------------------------------
# 申万一级行业 → 行业指标窗口分组。只影响「下方看哪些指标」，不改核心阈值口径。
INDUSTRY_GROUPS = (
    ("bank", ("银行",)),
    ("nonbank", ("非银金融", "证券", "保险", "多元金融")),
    ("consumer", ("食品饮料", "家用电器", "纺织服饰", "美容护理", "商贸零售", "社会服务", "农林牧渔")),
    ("realestate", ("房地产", "建筑装饰", "建筑材料")),
    ("cyclical", ("有色金属", "煤炭", "钢铁", "基础化工", "石油石化")),
    ("utility", ("公用事业", "交通运输", "环保")),
    ("tech", ("电子", "计算机", "通信", "电力设备", "国防军工", "机械设备", "汽车", "医药生物")),
)


def _industry_group(industry: str) -> str:
    s = industry or ""
    for key, kws in INDUSTRY_GROUPS:
        if any(k in s for k in kws):
            return key
    return "default"


def _ttm(series: Dict[str, float], date: Optional[str]) -> Optional[float]:
    """把「年初至今累计」的利润表/现金流科目折算成 TTM。

    报告期 md=1231 直接取全年；其余用「本期累计 + 上一年全年 − 上年同期累计」。
    缺上年同期时按季度数简单年化，避免个别新股因缺历史整项显示「—」。
    """
    if not date or date not in series:
        return None
    y, md = date[:4], date[4:]
    if md == "1231":
        return series[date]
    prev_fy = f"{int(y) - 1}1231"
    prev_same = f"{int(y) - 1}{md}"
    if prev_fy in series and prev_same in series:
        return series[date] + series[prev_fy] - series[prev_same]
    q = {"0331": 1, "0630": 2, "0930": 3}.get(md)
    return series[date] * 4 / q if q else None


def _avg_balance(series: Dict[str, float], date: Optional[str]) -> Optional[float]:
    """资产负债表科目的期初期末均值；报告期缺失取最近一期，缺上年同期用期末值。"""
    if not series:
        return None
    dates = sorted(series)
    anchor = date if date in series else None
    if anchor is None:
        prior = [d for d in dates if not date or d <= date]
        anchor = prior[-1] if prior else dates[-1]
    cur = series[anchor]
    prev = series.get(f"{int(anchor[:4]) - 1}{anchor[4:]}")
    return (cur + prev) / 2 if prev is not None else cur


def _at(series: Dict[str, float], date: Optional[str]) -> Optional[float]:
    """取指定报告期的余额，没有就取最新一期。"""
    if not series:
        return None
    if date and date in series:
        return series[date]
    return _latest(series)[1]


def _pct(num: Optional[float], den: Optional[float]) -> Optional[float]:
    return num / den * 100 if (num is not None and den not in (None, 0)) else None


def _health(abstract, balance, income, cash, pledge: dict,
            industry: str = "") -> Dict[str, Any]:
    """把三表 + 摘要 + 质押压成前端需要的指标数组。"""
    # 摘要指标（关键：同比、ROE、现金流质量都能直接取）
    rev = _series(abstract, "营业总收入")
    net = _series(abstract, "净利润")
    parent = _series(abstract, "归母净利润")
    deduct = _series(abstract, "扣非净利润")
    ocf = _series(abstract, "经营现金流量净额") or _series(abstract, "每股现金流")
    equity = _series(abstract, "股东权益合计(净资产)")
    goodwill = _series(abstract, "商誉")
    roe = _series(abstract, "净资产收益率(ROE)")
    gross = _series(abstract, "毛利率")
    netmargin = _series(abstract, "销售净利率")
    debt = _series(abstract, "资产负债率")
    rev_growth = _series(abstract, "营业总收入增长率")
    profit_growth = _series(abstract, "归属母公司净利润增长率")
    ocf_to_parent = _series(abstract, "经营活动净现金/归属母公司的净利润")

    # 原始报表科目（应收绝对值、货币资金、短期借款等）
    # 银行/保险报表科目口径不同：无「货币资金/存货」，改用「客户存款(吸收存款)」
    # 与「发放贷款及垫款净额」；应收用「应收款项」兜底。多列合并取数兜住季报
    # 只披露合计科目造成的 NaN。
    ar = _report_any(balance, "应收账款", "应收票据及应收账款", "应收款项")
    inv = _report_any(balance, "存货", "存货净额")
    cash_bal = _report_any(balance, "货币资金", "现金及存放中央银行款项")
    st_loan = _report_any(balance, "短期借款", "向中央银行借款")
    cust_dep = _report_any(balance, "客户存款(吸收存款)", "吸收存款", "客户存款")
    gross_loan = _report_any(balance, "发放贷款及垫款净额", "发放贷款及垫款")
    total_assets = _report_any(balance, "资产总计")
    minority = _report_any(balance, "少数股东权益")

    date_r, rev_v = _latest(rev)
    _, net_v = _latest(net)
    _, parent_v = _latest(parent)
    _, deduct_v = _latest(deduct)
    _, ocf_v = _latest(ocf)
    _, equity_v = _latest(equity)
    _, goodwill_v = _latest(goodwill)
    _, ar_v = _latest(ar)

    # 营收用同一报告日，避免 Q3 跟 Q4 错配
    rev_at = rev.get(date_r) if date_r else None
    # 现金流/净利润：摘要「经营活动净现金/归属母公司的净利润」是倍数
    # （茅台 1.30 = 1.3 倍），必须 ×100 才是百分比；自算路径本就是百分比。
    ocf_ratio = None
    if ocf_to_parent:
        raw = _latest(ocf_to_parent)[1]
        ocf_ratio = raw * 100 if raw is not None else None
    if ocf_ratio is None and ocf_v is not None and parent_v not in (None, 0):
        ocf_ratio = ocf_v / parent_v * 100
    ar_ratio = ar_v / rev_at * 100 if (ar_v is not None and rev_at) else None
    deduct_ratio = deduct_v / parent_v * 100 if (deduct_v is not None and parent_v not in (None, 0)) else None
    goodwill_ratio = goodwill_v / equity_v * 100 if (goodwill_v is not None and equity_v) else None

    def item(key, name, value, unit, light, threshold, note, fmt="%.2f"):
        # 缺值时不带单位，避免出现「—天」「— 次」这种别扭文本
        txt = "—" if value is None else ((fmt % value) + (unit if unit else ""))
        return {"key": key, "name": name, "value": value, "text": txt,
                "light": light, "threshold": threshold, "note": note}

    core = [
        item("arRev", "应收账款 / 营业收入", ar_ratio, "%",
             _light(ar_ratio, 30, 50), "关注 >50%",
             "占比偏高时，利润的现金含量需要核对；账龄结构、坏账计提与增速是否快过营收宜一起看。"),
        item("ocfNet", "经营现金流 / 净利润", ocf_ratio, "%",
             _light(ocf_ratio, 60, 30, direction="low"), "关注 <30%",
             "净利润为正而经营现金流长期偏低时，需核对利润的现金含量；分红情况可作辅助观察项。"),
        item("deductNet", "扣非净利润 / 净利润", deduct_ratio, "%",
             _light(deduct_ratio, 80, 50, direction="low"), "关注 <50%",
             "扣非为负而净利为正时，需核对利润来源；投资收益、债务重组与政府补助占净利比重值得关注。"),
        item("goodwillEquity", "商誉 / 净资产", goodwill_ratio, "%",
             _light(goodwill_ratio, 20, 30), "关注 >30%",
             "商誉减值测试的关键假设由公司设定，占净资产比例较高时需关注减值敏感性。"),
        item("pledge", "实控人质押率", pledge.get("ratio") if pledge else None, "%",
             _light(pledge.get("ratio") if pledge else None, 50, 80), "关注 >80%",
             "质押比例较高时，可结合大股东资金状况与其他应收款、预付账款等科目交叉观察；东财口径为全市场质押股数占比。",
             fmt="%.2f"),
    ]

    # 软账三科目余额（展示用，不单独亮灯）
    soft = [
        {"name": "应收账款", "value": _fmt_money(ar_v), "note": "看账龄、计提、增速"},
        {"name": "存货", "value": _fmt_money(_latest(inv)[1]), "note": "计提比例与规模是否匹配"},
        {"name": "商誉", "value": _fmt_money(goodwill_v), "note": "占净资产比例见上"},
    ]

    # 存贷结构：金融企业（银行/保险）走「客户存款 + 发放贷款 + 存贷比」口径；
    # 一般企业走「货币资金 + 短期借款 + 存贷双高」（账上大额现金与大额短借并存）。
    cash_v, loan_v = _latest(cash_bal)[1], _latest(st_loan)[1]
    dep_v, gross_loan_v = _latest(cust_dep)[1], _latest(gross_loan)[1]
    is_financial = any(k in (industry or "") for k in ("银行", "非银金融", "证券", "保险"))
    if is_financial and (dep_v is not None or gross_loan_v is not None):
        ratio_txt = ("%.2f%%" % (gross_loan_v / dep_v * 100)
                     if (dep_v and gross_loan_v is not None) else "—")
        deposit = [
            {"name": "客户存款", "value": _fmt_money(dep_v),
             "note": "吸收存款余额"},
            {"name": "发放贷款", "value": _fmt_money(gross_loan_v),
             "note": "贷款及垫款净额"},
            {"name": "存贷比", "value": ratio_txt,
             "note": "发放贷款÷客户存款，金融企业口径；监管与行业差异较大，仅作横向对比"},
        ]
    else:
        deposit = [
            {"name": "货币资金", "value": _fmt_money(cash_v)},
            {"name": "短期借款", "value": _fmt_money(loan_v)},
            {"name": "存贷双高", "value": ("是" if (cash_v and loan_v and cash_v > 1e8 and loan_v > 1e8
                                                 and loan_v / cash_v > 0.3) else "否"),
             "note": "账上大额现金与大额短借并存时，可算利息收入÷货币资金交叉验证资金可用性"},
        ]

    # ---- 周转与偿债：TTM 口径 ----
    # 利润表/现金流是年初至今累计，先折成 TTM 才能和资产负债表余额算周转率。
    flow_rev = _report(income, "营业总收入", "营业收入") or rev
    flow_cost = _report(income, "营业成本") or _series(abstract, "营业成本")
    flow_ocf = _series(abstract, "经营现金流量净额") or _report(cash, "经营活动产生的现金流量净额")
    flow_parent = _report(income, "归属于母公司所有者的净利润", "归属于母公司的净利润") or parent
    flow_pretax = _report(income, "利润总额")
    flow_interest = _report(income, "利息费用")
    flow_sell = _report(income, "销售费用")
    flow_admin = _report(income, "管理费用", "业务及管理费用", "业务及管理费")
    flow_rd = _report(income, "研发费用")
    flow_sales_cash = _report(cash, "销售商品、提供劳务收到的现金")
    flow_capex = _report(cash, "购建固定资产、无形资产和其他长期资产所支付的现金",
                          "购建固定资产、无形资产及其他资产支付的现金")
    flow_fees = _report(income, "手续费及佣金净收入")
    flow_inv = _report(income, "投资收益")
    flow_net_int = _report(income, "净利息收入")

    d0 = max(flow_rev) if flow_rev else date_r
    ttm_rev = _ttm(flow_rev, d0)
    ttm_cost = _ttm(flow_cost, d0)
    ttm_ocf = _ttm(flow_ocf, d0)
    ttm_parent = _ttm(flow_parent, d0)
    ttm_pretax = _ttm(flow_pretax, d0)
    ttm_interest = _ttm(flow_interest, d0)
    ttm_admin = _ttm(flow_admin, d0)
    ttm_rd = _ttm(flow_rd, d0)
    ttm_sales_cash = _ttm(flow_sales_cash, d0)
    ttm_capex = _ttm(flow_capex, d0)
    ttm_fees = _ttm(flow_fees, d0)
    ttm_inv = _ttm(flow_inv, d0)
    ttm_net_int = _ttm(flow_net_int, d0)
    ttm_sell = _ttm(flow_sell, d0)

    ap = _report_any(balance, "应付账款", "应付票据及应付账款")
    total_liab = _report_any(balance, "负债合计")
    fa = _report_any(balance, "固定资产净额", "固定资产及清理合计", "固定资产合计", "固定资产净值")
    lt_loan = _report_any(balance, "长期借款")
    bond = _report_any(balance, "应付债券", "应付债券款")
    cur_nc = _report_any(balance, "一年内到期的非流动负债")
    allowance = _report_any(balance, "减:贷款损失准备", "贷款损失准备")
    eq_bal = _report_any(balance, "所有者权益(或股东权益)合计", "所有者权益合计",
                         "股东权益合计", "所有者权益")
    pre = _report_any(balance, "预收款项", "预收账款")
    contract = _report_any(balance, "合同负债")
    ca = _report_any(balance, "流动资产合计", "流动资产")
    cl = _report_any(balance, "流动负债合计", "流动负债")

    ar_avg = _avg_balance(ar, d0)
    inv_avg = _avg_balance(inv, d0)
    ap_avg = _avg_balance(ap, d0)
    ta_avg = _avg_balance(total_assets, d0)
    fa_avg = _avg_balance(fa, d0)
    ar_days = ar_avg / ttm_rev * 365 if (ar_avg is not None and ttm_rev) else None
    inv_days = inv_avg / ttm_cost * 365 if (inv_avg is not None and ttm_cost) else None
    ap_days = ap_avg / ttm_cost * 365 if (ap_avg is not None and ttm_cost) else None
    ta_turn = ttm_rev / ta_avg if (ttm_rev is not None and ta_avg) else None
    fa_turn = ttm_rev / fa_avg if (ttm_rev is not None and fa_avg) else None
    cash_ratio_pct = _pct(ttm_sales_cash, ttm_rev)
    ca_v, cl_v = _at(ca, d0), _at(cl, d0)
    current_ratio = ca_v / cl_v if (ca_v is not None and cl_v not in (None, 0)) else None
    ibd_parts = [v for v in (_at(st_loan, d0), _at(lt_loan, d0), _at(bond, d0), _at(cur_nc, d0))
                 if v is not None]
    ibd = sum(ibd_parts) if ibd_parts else None
    ta_v = _at(total_assets, d0)
    ibd_ratio = _pct(ibd, ta_v)
    interest_cover = (None if (ttm_interest is None or ttm_pretax is None or ttm_interest <= 0)
                      else (ttm_pretax + ttm_interest) / ttm_interest)
    gross_ttm = _pct((ttm_rev - ttm_cost) if (ttm_rev is not None and ttm_cost is not None) else None, ttm_rev)
    net_margin_ttm = _pct(ttm_parent, ttm_rev)
    ocf_net_ttm = _pct(ttm_ocf, ttm_parent)
    rd_rate = _pct(ttm_rd, ttm_rev)
    sell_rate = _pct(ttm_sell, ttm_rev)
    admin_rate = _pct(ttm_admin, ttm_rev)
    capex_ocf = _pct(ttm_capex, ttm_ocf)
    pre_v, contract_v = _at(pre, d0), _at(contract, d0)
    adv_ratio = (_pct((pre_v or 0) + (contract_v or 0), ttm_rev)
                 if (pre_v is not None or contract_v is not None) else None)
    eq_v2 = _at(eq_bal, d0) or equity_v
    minority_ratio = _pct(_at(minority, d0), eq_v2)
    leverage = ta_v / eq_v2 if (eq_v2 and ta_v is not None) else None
    roa_ttm = _pct(ttm_parent, ta_avg)

    group = _industry_group(industry)
    is_fin_grp = group in ("bank", "nonbank")

    # 存货周转阈值按行业特性处理：地产土储、白酒基酒天然长周期，不给红灯误伤
    inv_light, inv_thr = _light(inv_days, 180, 365), "关注 >180 天"
    if group == "realestate":
        inv_light, inv_thr = "na", "行业特性 · 土储周期长"
    elif "食品饮料" in (industry or ""):
        inv_light, inv_thr = "na", "行业特性 · 基酒/原料库存周期长"
    ccc = (ar_days + inv_days - ap_days
           if (ar_days is not None and inv_days is not None and ap_days is not None
               and inv_light != "na") else None)

    operations = []
    if not is_fin_grp:
        operations = [
            item("arDays", "应收账款周转天数", ar_days, "天", _light(ar_days, 90, 180),
                 "关注 >90 天",
                 "应收账款平均余额÷TTM 营业收入×365；建筑、医药流通账期天然更长，宜与自己历史比。",
                 fmt="%.0f"),
            item("invDays", "存货周转天数", inv_days, "天", inv_light, inv_thr,
                 "存货平均余额÷TTM 营业成本×365；看备货与去化速度，需结合行业库存周期。",
                 fmt="%.0f"),
            item("taTurn", "总资产周转率", ta_turn, " 次", _light(ta_turn, 0.3, 0.15, direction="low"),
                 "关注 <0.3 次", "TTM 营业收入÷平均总资产；重资产与金融行业天然偏低。"),
            item("cashCycle", "现金循环周期", ccc, "天", _light(ccc, 120, 240), "关注 >120 天",
                 "应收周转天数 + 存货周转天数 − 应付周转天数；越高说明营运资金占用越重。",
                 fmt="%.0f"),
            item("salesCash", "收现比", cash_ratio_pct, "%", _light(cash_ratio_pct, 90, 80, direction="low"),
                 "关注 <90%", "销售商品/提供劳务收到的现金 ÷ TTM 营业收入；长期低于 1 说明收入含应收。"),
            item("currentRatio", "流动比率", current_ratio, "", _light(current_ratio, 1.0, 0.7, direction="low"),
                 "关注 <1.0", "流动资产÷流动负债；高周转零售、车企的应付款经营模式会压低该值。"),
            item("intDebt", "有息负债率", ibd_ratio, "%", _light(ibd_ratio, 30, 50), "关注 >30%",
                 "短期借款+长期借款+应付债券+一年内到期非流动负债 ÷ 总资产；不含经营性负债。"),
            item("intCover", "利息保障倍数", interest_cover, " 倍", _light(interest_cover, 3, 1.5, direction="low"),
                 "关注 <3 倍", "（利润总额+利息费用）÷ 利息费用；无利息费用或未披露时显示「—」。",
                 fmt="%.1f"),
        ]

    def witem(key, name, value, unit, note, fmt="%.2f"):
        """行业窗口的观察项：亮灯为中性，只展示数值与行业含义，不套统一阈值。"""
        return item(key, name, value, unit, "na", "行业观察项", note, fmt=fmt)

    window_map = {
        "bank": ("银行 · 存贷与息差结构", [
            witem("ltd", "存贷比", _pct(_at(gross_loan, d0), _at(cust_dep, d0)), "%",
                  "发放贷款净额÷客户存款；不设统一红线，横向看趋势。"),
            witem("provisionLoan", "拨备占贷款", _pct(_at(allowance, d0), _at(gross_loan, d0)), "%",
                  "贷款损失准备÷发放贷款；与不良率、拨备覆盖率一起读。"),
            witem("costIncome", "成本收入比", _pct(ttm_admin, ttm_rev), "%",
                  "业务及管理费÷营业收入，衡量经营效率。"),
            witem("depositLiab", "存款占负债", _pct(_at(cust_dep, d0), _at(total_liab, d0)), "%",
                  "客户存款÷全部负债，负债端的稳定性来源。"),
            witem("nonInterest", "非息收入占比",
                  _pct((ttm_rev - ttm_net_int) if (ttm_rev is not None and ttm_net_int is not None) else None,
                       ttm_rev), "%",
                  "（营业收入−净利息收入）÷营业收入，手续费与投资收益的贡献。"),
        ]),
        "nonbank": ("非银金融 · 杠杆与收入结构", [
            witem("leverage", "杠杆倍数", leverage, " 倍", "总资产÷净资产；证券、保险杠杆天然高于一般企业。"),
            witem("feeShare", "手续费净收入占比", _pct(ttm_fees, ttm_rev), "%", "手续费及佣金净收入÷营业收入。"),
            witem("invShare", "投资收益占营收", _pct(ttm_inv, ttm_rev), "%",
                  "投资收益÷营业收入，权益市场波动会影响该占比。"),
            witem("adminRate", "业务及管理费用率", _pct(ttm_admin, ttm_rev), "%", "业务及管理费÷营业收入。"),
            witem("roa", "ROA（TTM）", roa_ttm, "%", "TTM 归母净利润÷平均总资产。"),
        ]),
        "consumer": ("消费 · 品牌与渠道", [
            witem("grossTtm", "毛利率（TTM）", gross_ttm, "%", "（TTM 营收−TTM 营业成本）÷TTM 营收。"),
            witem("sellRate", "销售费用率", sell_rate, "%", "销售费用÷TTM 营业收入，品牌与渠道投入强度。"),
            witem("advanceRatio", "预收+合同负债 / 营收", adv_ratio, "%",
                  "渠道打款与在手订单的先行指标，白酒、家电常见。"),
            witem("arDays", "应收账款周转天数", ar_days, "天", "回款速度；直营占比高的企业通常更低。", fmt="%.0f"),
            witem("invDays", "存货周转天数", inv_days, "天", "库存消化速度；白酒基酒等长周期库存需单独看。",
                  fmt="%.0f"),
            witem("salesCash", "收现比", cash_ratio_pct, "%", "销售回款现金÷营业收入。"),
        ]),
        "realestate": ("地产链 · 预收与杠杆", [
            witem("advanceRatio", "预收+合同负债 / 营收", adv_ratio, "%",
                  "已售未结与渠道预收款，结算收入的前置池。"),
            witem("invDays", "存货周转天数", inv_days, "天", "土储与在建去化周期；行业下行期会显著拉长。",
                  fmt="%.0f"),
            witem("intDebt", "有息负债率", ibd_ratio, "%", "有息负债÷总资产。"),
            witem("minorityShare", "少数股东权益 / 净资产", minority_ratio, "%",
                  "合作开发项目多时占比高，归母权益会被摊薄。"),
            witem("ocfNetTtm", "经营现金流 / 净利润", ocf_net_ttm, "%", "TTM 经营现金流÷TTM 归母净利润。"),
            witem("grossTtm", "毛利率（TTM）", gross_ttm, "%", "地产结算毛利率。"),
        ]),
        "tech": ("科技制造 · 研发与周转", [
            witem("rdRate", "研发费用率", rd_rate, "%", "研发费用÷TTM 营业收入。"),
            witem("faTurn", "固定资产周转率", fa_turn, " 次", "TTM 营收÷平均固定资产净额，看产能利用效率。"),
            witem("arDays", "应收账款周转天数", ar_days, "天", "回款周期。", fmt="%.0f"),
            witem("invDays", "存货周转天数", inv_days, "天", "备货与去化速度。", fmt="%.0f"),
            witem("grossTtm", "毛利率（TTM）", gross_ttm, "%", "产品结构与议价能力。"),
            witem("ocfNetTtm", "经营现金流 / 净利润", ocf_net_ttm, "%", "利润的现金含量。"),
        ]),
        "cyclical": ("周期资源 · 产能与现金流", [
            witem("grossTtm", "毛利率（TTM）", gross_ttm, "%", "价格与成本错位的结果，周期高点/低点含义不同。"),
            witem("invDays", "存货周转天数", inv_days, "天", "库存周期位置。", fmt="%.0f"),
            witem("faTurn", "固定资产周转率", fa_turn, " 次", "产能利用效率。"),
            witem("intDebt", "有息负债率", ibd_ratio, "%", "周期底部的偿债缓冲。"),
            witem("ocfNetTtm", "经营现金流 / 净利润", ocf_net_ttm, "%", "利润的现金含量。"),
            witem("capexRate", "资本开支 / 经营现金流", capex_ocf, "%",
                  "扩张强度；高于 100% 说明扩张依赖外部融资。"),
        ]),
        "utility": ("公用交运 · 资产与现金流", [
            witem("faTurn", "固定资产周转率", fa_turn, " 次", "重资产行业的产能利用效率。"),
            witem("intDebt", "有息负债率", ibd_ratio, "%", "杠杆水平。"),
            witem("ocfNetTtm", "经营现金流 / 净利润", ocf_net_ttm, "%", "折旧大，现金流通常高于净利润。"),
            witem("capexRate", "资本开支 / 经营现金流", capex_ocf, "%", "资本开支强度与自由现金流空间。"),
            witem("salesCash", "收现比", cash_ratio_pct, "%", "回款质量。"),
        ]),
        "default": ("通用 · 盈利与周转", [
            witem("grossTtm", "毛利率（TTM）", gross_ttm, "%", "盈利能力。"),
            witem("netMarginTtm", "净利率（TTM）", net_margin_ttm, "%", "归母净利润÷营业收入。"),
            witem("arDays", "应收账款周转天数", ar_days, "天", "回款速度。", fmt="%.0f"),
            witem("invDays", "存货周转天数", inv_days, "天", "库存消化速度。", fmt="%.0f"),
            witem("taTurn", "总资产周转率", ta_turn, " 次", "资产使用效率。"),
            witem("salesCash", "收现比", cash_ratio_pct, "%", "回款质量。"),
        ]),
    }
    win_title, win_items = window_map.get(group, window_map["default"])
    industry_window = {
        "group": group,
        "industry": industry or "未分类",
        "title": win_title,
        "subtitle": f"申万一级：{industry or '未分类'} · 行业观察项",
        "items": win_items,
        "note": ("行业窗口只改变观察指标，不改变上面的量化阈值；同一指标在不同商业模式下含义不同，"
                 "需结合年报附注与同行对比。"),
    }

    def money_item(key, name, value, note):
        return {"key": key, "name": name, "value": value, "text": _fmt_money(value),
                "light": "na", "threshold": "—", "note": note}

    regular = [
        item("roe", "ROE", _latest(roe)[1], "%", "na", "—", "净资产收益率", fmt="%.2f"),
        item("gross", "毛利率", _latest(gross)[1], "%", "na", "—", "盈利能力", fmt="%.2f"),
        item("netmargin", "净利率", _latest(netmargin)[1], "%", "na", "—", "销售净利率", fmt="%.2f"),
        item("debt", "资产负债率", _latest(debt)[1], "%", "na", "—", "财务杠杆", fmt="%.2f"),
        item("revGrowth", "营收同比", _latest(rev_growth)[1], "%", "na", "—", "成长能力", fmt="%+.2f"),
        item("profitGrowth", "净利同比", _latest(profit_growth)[1], "%", "na", "—", "成长能力", fmt="%+.2f"),
        money_item("ocf", "经营现金流", ocf_v, "现金流量净额"),
        money_item("parentNet", "归母净利润", parent_v, "归属于母公司"),
        money_item("deductNetVal", "扣非净利润", deduct_v, "扣除非经常损益"),
        money_item("equity", "净资产", equity_v, "股东权益合计"),
    ]

    flagged = core + operations
    n_danger = sum(1 for x in flagged if x["light"] == "danger")
    n_warn = sum(1 for x in flagged if x["light"] == "warn")
    n_ok = sum(1 for x in flagged if x["light"] == "ok")
    # 结论只描述「有多少项触线」这一客观事实，不含回避/稳健等行动建议词，
    # 避免被读成买卖推荐。level 单独给前端判色，与文案解耦。
    if n_danger >= 2:
        level, score = "danger", "多项触线"
        verdict = f"{n_danger} 项筛查指标触及关注阈值，明细见下方逐项数据。"
    elif n_danger == 1:
        level, score = "danger", "单项触线"
        verdict = f"{n_danger} 项筛查指标触及关注阈值，明细见下方逐项数据。"
    elif n_warn >= 2:
        level, score = "warn", "接近阈值"
        verdict = f"{n_warn} 项筛查指标接近关注阈值，明细见下方逐项数据。"
    else:
        level, score = "ok", "未见触线"
        verdict = "筛查指标均未触及关注阈值；数据缺失项显示为「—」，不作推断。"

    return {
        "as_of": date_r,
        "core": core, "operations": operations, "industry_window": industry_window,
        "soft": soft, "deposit": deposit, "regular": regular,
        "summary": {"level": level, "score": score, "verdict": verdict,
                    "danger": n_danger, "warn": n_warn, "ok": n_ok},
        "note": ("这是财报科目的量化筛查，不是对公司优劣的判断，不构成投资建议。行业差异大："
                 "银行天生高应收、医药流通天生高应收、地产天生高少数股东权益，阈值要跟自己比、"
                 "跟同行比、看三五年趋势。审计意见、四季度收入调节、应收保理出表、会计差错更正等"
                 "定性信号无法从公开接口稳定取得，需在年报附注与 F10 中自行核对。"),
    }


# ---------------------------------------------------------------------------
# 图表 option
# ---------------------------------------------------------------------------
def kline_pe_option(price: pd.DataFrame, pe: pd.DataFrame,
                    name: str = "") -> Optional[Dict[str, Any]]:
    """蜡烛图（近十年）+ 右轴 PE_TTM 折线。"""
    if price is None or price.empty:
        return None
    dates = price["date"].tolist()
    ohlc = [[r.open, r.close, r.low, r.high] for r in price.itertuples()]
    pe_map = {}
    if pe is not None and not pe.empty:
        pe_map = dict(zip(pe["date"], pe["value"]))
    pe_vals = [pe_map.get(d) for d in dates]

    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "cross"},
                    "backgroundColor": COLOR_SURFACE, "borderColor": "#414a55",
                    "borderWidth": 1, "textStyle": {"color": COLOR_INK_2, "fontSize": 11,
                                                    "fontFamily": CJK_FONT},
                    "formatter": "{b}<br/>{a0} 开{c0[1]} 收{c0[2]}<br/>低{c0[3]} 高{c0[4]}<br/>{a1} {c1}"},
        "grid": {"top": 30, "right": 62, "bottom": 58, "left": 12, "containLabel": True},
        "legend": {"data": ["K线", "PE_TTM"], "top": 2, "right": 8,
                   "textStyle": {"color": COLOR_TEXT, "fontFamily": CJK_FONT, "fontSize": 11},
                   "icon": "roundRect", "itemWidth": 12, "itemHeight": 6, "itemGap": 14},
        "xAxis": {"type": "category", "data": dates, "boundaryGap": True,
                  "axisLine": _axis_line(), "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True},
                  "splitLine": {"show": False}},
        "yAxis": [
            {"scale": True, "position": "left", "splitLine": _split_line(),
             "axisLine": _axis_line(), "axisLabel": {"color": COLOR_TEXT, "fontSize": 10}},
            # 右轴不再挂 name：原来 name:"PE" 默认贴轴顶，正好压在图例
            # 「日K」上造成错位；图例里的「PE_TTM」已标明右轴含义。
            {"scale": True, "position": "right", "splitLine": {"show": False},
             "axisLine": _axis_line(), "axisLabel": {"color": COLOR_ACCENT, "fontSize": 10}},
        ],
        "dataZoom": [
            {"type": "inside", "xAxisIndex": 0, "start": 55, "end": 100},
            {"type": "slider", "xAxisIndex": 0, "start": 55, "end": 100, "height": 18, "bottom": 6,
             "borderColor": COLOR_AXIS, "fillerColor": "rgba(221,186,78,0.08)",
             "handleStyle": {"color": COLOR_ACCENT},
             "textStyle": {"color": COLOR_TEXT, "fontSize": 9},
             "dataBackground": {"lineStyle": {"color": COLOR_AXIS},
                                "areaStyle": {"color": COLOR_SPLIT}}},
        ],
        "series": [
            {"name": "K线", "type": "candlestick", "data": ohlc,
             "itemStyle": {"color": COLOR_UP, "color0": COLOR_DOWN,
                           "borderColor": COLOR_UP, "borderColor0": COLOR_DOWN}},
            {"name": "PE_TTM", "type": "line", "yAxisIndex": 1, "data": pe_vals,
             "smooth": True, "showSymbol": False, "connectNulls": True,
             "lineStyle": {"width": 1.6, "color": COLOR_ACCENT, "opacity": 0.85},
             "itemStyle": {"color": COLOR_ACCENT}},
        ],
    })
    return opt


def dividend_option(div: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """股息率走势（%），面积线，与 K 线同时间轴。"""
    if div is None or div.empty:
        return None
    dates = div["date"].tolist()
    vals = [round(float(v), 3) if v is not None else None for v in div["value"]]
    opt = _base_option()
    opt.update({
        "animation": False,
        "tooltip": {"trigger": "axis", "backgroundColor": COLOR_SURFACE,
                    "borderColor": "#414a55", "borderWidth": 1,
                    "textStyle": {"color": COLOR_INK_2, "fontSize": 11, "fontFamily": CJK_FONT},
                    "formatter": "{b}<br/>股息率 {c}%"},
        "grid": {"top": 22, "right": 62, "bottom": 30, "left": 12, "containLabel": True},
        "xAxis": {"type": "category", "data": dates, "boundaryGap": False,
                  "axisLine": _axis_line(), "axisTick": {"show": False},
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10, "hideOverlap": True},
                  "splitLine": {"show": False}},
        "yAxis": {"type": "value", "scale": True, "splitLine": _split_line(),
                  "axisLine": _axis_line(),
                  "axisLabel": {"color": COLOR_TEXT, "fontSize": 10,
                                "formatter": "{value}%"}},
        "dataZoom": [{"type": "inside", "xAxisIndex": 0, "start": 55, "end": 100}],
        "series": [{
            "name": "股息率", "type": "line", "data": vals, "smooth": True,
            "showSymbol": False, "connectNulls": True,
            "lineStyle": {"width": 1.8, "color": COLOR_ACCENT},
            "itemStyle": {"color": COLOR_ACCENT},
            "areaStyle": {"color": COLOR_ACCENT, "opacity": 0.12},
        }],
    })
    return opt


# ---------------------------------------------------------------------------
# 组装
# ---------------------------------------------------------------------------
def build(payloads: dict, meta: dict, pure: str, sina: str,
          updated: Optional[str] = None) -> Dict[str, Any]:
    """把采集结果组装成前端 payload。"""
    price = payloads.get("price")
    pe = payloads.get("pe")
    div = payloads.get("dividend")
    fin = payloads.get("financials") or {}
    pledge = payloads.get("pledge") or {}

    # 名称：名单接口传入优先，兜底常见股映射，再兜底代码
    name = meta.get("name") or NAME_FALLBACK.get(pure) or pure

    # 最新价与涨跌
    price_last = None
    if price is not None and not price.empty:
        last = price.iloc[-1]
        price_last = {"date": last["date"], "close": round(float(last["close"]), 2)}
        if len(price) >= 2:
            prev = float(price.iloc[-2]["close"])
            price_last["chg"] = round((float(last["close"]) / prev - 1) * 100, 2) if prev else None

    pe_last = _latest(dict(zip(pe["date"], pe["value"])))[1] if (pe is not None and not pe.empty) else None
    div_last = _latest(dict(zip(div["date"], div["value"])))[1] if (div is not None and not div.empty) else None

    health = _health(fin.get("abstract"), fin.get("balance"),
                     fin.get("income"), fin.get("cash"), pledge,
                     industry=meta.get("industry") or "")

    sources = []
    for k in ("price", "pe", "dividend", "financials", "pledge", "industry_meta"):
        m = meta.get(k) or {}
        src = m.get("source")
        if src and src != "none":
            sources.append(src)

    return {
        "code": pure,
        "sina": sina,
        "name": name,
        "industry": meta.get("industry"),
        "as_of": price_last["date"] if price_last else updated,
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "price": price_last,
        "peTTM": round(pe_last, 2) if pe_last is not None else None,
        "divYield": round(div_last, 2) if div_last is not None else None,
        "health": health,
        "judge": f"{name} 核心指标筛查：{health['summary']['danger']} 项触线 / "
                 f"{health['summary']['warn']} 项接近 / {health['summary']['ok']} 项正常。",
        "sources": sorted(set(sources)),
        "note": "行情与估值来自公开接口，财务科目来自公司定期报告；"
                "指标为量化筛查，不构成投资建议。",
    }


def search_index(stock_list: list[dict]) -> list[list[str]]:
    """搜索框用的紧凑名单：[["000001.SZ", "平安银行"], ...]。

    全量 A 股约 5500 只，如果内联进模板会撑出 200KB+ 的 HTML；改为静态 JSON
    按需加载。只保留前端需要的带后缀代码与简称，字段名也省掉。
    """
    out: list[list[str]] = []
    for item in stock_list or []:
        code = str(item.get("code", "")).strip()
        if not code:
            continue
        if code[0] in "69":
            suffix = ".SH"
        elif code[0] in "84":
            suffix = ".BJ"
        else:
            suffix = ".SZ"
        out.append([code + suffix, str(item.get("name", "")).strip()])
    return out


def write_outputs(payload: dict, price: pd.DataFrame, pe: pd.DataFrame,
                  div: pd.DataFrame, data_dir: Path, chart_dir: Path,
                  pure: str, web_dir: Path | None = None) -> dict:
    """写 data/stock-diagnosis-<code>.json + 两张图表 option。

    data_dir 供 Hugo 首屏 SSR；web_dir（static/equity/diagnosis/data）供前端
    搜索切换时 fetch——Hugo 不会把 data/ 发布到 public，必须另存一份。
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    chart_dir.mkdir(parents=True, exist_ok=True)
    write_json(data_dir / f"stock-diagnosis-{pure}.json", payload)
    if web_dir is not None:
        web_dir.mkdir(parents=True, exist_ok=True)
        write_json(web_dir / f"{pure}.json", payload)

    kline = kline_pe_option(price, pe, payload.get("name", ""))
    dividend = dividend_option(div)
    paths = {}
    if kline:
        write_json(chart_dir / f"stock-diagnosis-{pure}-kline.json", kline)
        paths["kline"] = f"/charts/equity/diagnosis/stock-diagnosis-{pure}-kline.json"
    if dividend:
        write_json(chart_dir / f"stock-diagnosis-{pure}-dividend.json", dividend)
        paths["dividend"] = f"/charts/equity/diagnosis/stock-diagnosis-{pure}-dividend.json"
    return paths
