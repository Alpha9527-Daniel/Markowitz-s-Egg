"""进出口细项表：把海关「主要商品」月报压成一张可读的表。

只挑宏观上有信息量的项——出口看机电/高新/集成电路/手机/汽车链与劳动密集型商品，
进口看能源矿产（原油、铁矿、铜矿、煤、天然气）、农产品（大豆、粮食）与集成电路。
全表 200 多项逐条列出来只会让人找不到重点，缺的项在页面上说明「本表为选摘」。

三个率都是自算的，口径要一致：
    同比 = 当月 / 去年同月 − 1     （海关表里只有累计同比，不能用）
    环比 = 当月 / 上月 − 1
    累计同比 = 海关直接公布的金额累计同比（不再自己算，海关调过基期）
占比 = 当月金额 / 该方向当月总额（总额取 customs.csv 的亿美元口径，不是选摘项之和）。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

# (英文项名, 中文标签)。英文名照抄海关月报，匹配时做归一化（全角括号、空白、星号）
EXPORT_ITEMS: Tuple[Tuple[str, str], ...] = (
    ("Mechanical and electrical products *", "机电产品"),
    ("Hi-tech products*", "高新技术产品"),
    ("Automatic data processing machines and parts thereof", "自动数据处理设备及零件"),
    ("Electronic integrated circuits", "集成电路"),
    ("Mobile phones", "手机"),
    ("Motor vehicles（including chassis fitted with engines)", "汽车（含底盘）"),
    ("Electric vehicles*", "电动汽车"),
    ("Lithium-ion batteries", "锂离子蓄电池"),
    ("Solar cells", "太阳能电池"),
    ("Parts and accessories of vehicle", "汽车零部件"),
    ("Garments and clothing accessories", "服装及衣着附件"),
    ("Textile yarn, fabrics and articles thereof", "纺织纱线、织物及制品"),
    ("Footwear", "鞋靴"),
    ("Furniture and parts thereof", "家具及其零件"),
    ("Plastic articles", "塑料制品"),
    ("Suit-cases, hand bags and similar containers", "箱包及类似容器"),
    ("Toys", "玩具"),
    ("Products, of steel or iron", "钢材"),
    ("Refined petroleum products", "成品油"),
    ("Rare-earth ore, metals, compounds and articles thereof", "稀土"),
    ("Agriculture products*", "农产品"),
)

IMPORT_ITEMS: Tuple[Tuple[str, str], ...] = (
    ("Mechanical and electrical products *", "机电产品"),
    ("Hi-tech products*", "高新技术产品"),
    ("Electronic integrated circuits", "集成电路"),
    ("Crude petroleum oils", "原油"),
    ("Iron ores and concentrates", "铁矿砂及其精矿"),
    ("Copper ores and concentrates", "铜矿砂及其精矿"),
    ("Coal and lignite", "煤及褐煤"),
    ("Natural gases", "天然气"),
    ("Refined petroleum products", "成品油"),
    ("Unwrought copper and copper products", "未锻轧铜及铜材"),
    ("Soya beans", "大豆"),
    ("Grain food", "粮食"),
    ("Medicinal materials and pharmaceutical products", "医药材及药品"),
    ("Plastics in primary forms", "塑料原料"),
    ("Agriculture products*", "农产品"),
    ("Motor vehicles（including chassis fitted with engines)", "汽车（含底盘）"),
)


def _norm(name: str) -> str:
    s = name.replace("（", "(").replace("）", ")").replace("，", ",")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s.replace(" *", "*").replace("*", "").strip()


def _rate(cur: Optional[float], base: Optional[float]) -> Optional[float]:
    if cur is None or base in (None, 0) or pd.isna(cur) or pd.isna(base):
        return None
    return round((cur / base - 1) * 100, 1)


def _pick(d: pd.DataFrame, direction: str, spec: Tuple[Tuple[str, str], ...],
          month: str) -> List[Dict[str, Any]]:
    """按选摘顺序取当月金额、同比、环比、累计同比。缺项直接跳过（不编数）。"""
    d = d[d["direction"] == direction]
    cur = d[d["month"] == month].copy()
    cur["key"] = cur["item"].map(_norm)
    by_key = {k: g.iloc[0] for k, g in cur.groupby("key")}

    prev = d[d["month"] == _shift(month, -1)].copy()
    prev["key"] = prev["item"].map(_norm)
    prev_map = {k: g.iloc[0] for k, g in prev.groupby("key")} if len(prev) else {}

    year_ago = d[d["month"] == _shift(month, -12)].copy()
    year_ago["key"] = year_ago["item"].map(_norm)
    year_map = {k: g.iloc[0] for k, g in year_ago.groupby("key")} if len(year_ago) else {}

    out: List[Dict[str, Any]] = []
    for en, zh in spec:
        key = _norm(en)
        row = by_key.get(key)
        if row is None or pd.isna(row["value"]):
            continue
        value = float(row["value"])
        prev_row = prev_map.get(key)
        out.append({
            "name": zh,
            "value": round(value / 1e5, 1),  # 千美元 → 亿美元
            "yoy": _rate(value, _year_value(year_map, key)),
            "mom": _rate(value, float(prev_row["value"])) if prev_row is not None else None,
            "cum_yoy": round(float(row["cum_yoy"]), 1) if pd.notna(row["cum_yoy"]) else None,
        })
    return out


def _year_value(year_map: Dict[str, Any], key: str) -> Optional[float]:
    row = year_map.get(key)
    if row is None or pd.isna(row["value"]):
        return None
    return float(row["value"])


def _shift(month: str, delta: int) -> str:
    ts = pd.Timestamp(month + "-01") + pd.DateOffset(months=delta)
    return ts.strftime("%Y-%m")


def _total(totals: pd.DataFrame, month: str, col: str) -> Dict[str, Any]:
    d = totals.copy()
    d["date"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m")
    cur = d[d["date"] == month]
    if cur.empty:
        return {}
    value = float(cur.iloc[-1][col])
    prev = d[d["date"] == _shift(month, -1)]
    year = d[d["date"] == _shift(month, -12)]
    return {
        "value": round(value, 1),
        "yoy": _rate(value, float(year.iloc[-1][col])) if len(year) else None,
        "mom": _rate(value, float(prev.iloc[-1][col])) if len(prev) else None,
    }


def build(detail: pd.DataFrame, totals: pd.DataFrame,
          updated: Optional[str] = None) -> Dict[str, Any]:
    if detail is None or detail.empty:
        raise ValueError("进出口明细为空")
    month = str(detail["month"].max())
    export = _pick(detail, "export", EXPORT_ITEMS, month)
    imp = _pick(detail, "import", IMPORT_ITEMS, month)
    if not export or not imp:
        raise ValueError(f"{month} 明细选摘项全部缺失")

    exp_total = _total(totals, month, "export")
    imp_total = _total(totals, month, "import")
    for items, total in ((export, exp_total), (imp, imp_total)):
        base = total.get("value")
        for it in items:
            it["share"] = round(it["value"] / base * 100, 1) if base else None
        items.sort(key=lambda x: x["value"], reverse=True)

    return {
        "as_of": month,
        "prev_month": _shift(month, -1),
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "source": "海关总署主要商品月报（英文站）",
        "export": {"total": exp_total, "items": export},
        "import": {"total": imp_total, "items": imp},
        "note": (
            "本表为选摘，不是全部商品：出口 21 项、进口 16 项，覆盖机电、高新技术、"
            "能源矿产与主要劳动密集型商品。金额单位亿美元。"
            "同比 / 环比按当月金额自算（海关表只公布累计同比），累计同比取海关公布值。"
            "占比为占该方向当月总额，选摘项之和不等于总额。"
            "机电产品与高新技术产品口径重叠（后者含计算机与通信、电子技术等），两行不可相加。"
        ),
    }
