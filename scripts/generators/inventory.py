"""库存（基钦）周期的两轴与象限

两轴都用同比水平（单位 %）：
  需求轴 = 营业收入**单月**同比的 3 个月均值（先按 3 倍 MAD 缩尾）
  库存轴 = 产成品存货同比

为什么需求用单月而不是累计：
累计同比自带年内衰减（年初高、年末低），画成散点会被一条季节性斜带盖住真实的位移；
单月同比把这块季节性消掉了，代价是要处理基数修订的尖峰。

为什么要缩尾：
单月同比 = (本年累计 − 上月累计) / (上年同期累计差)，统计局每年修订上年基数，
相减会把修订放大成单月尖峰（2026-06 就出现过一个）。不压住它，3 个月均值也会被带偏。
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

import pandas as pd

DEMAND_SMOOTH = 3
MAD_K = 3.0


def mad_clip(series: pd.Series, k: float = MAD_K) -> pd.Series:
    """按 k 倍 MAD 缩尾。中位数与 MAD 免疫于少数尖峰，比均值 ± 标准差稳。"""
    s = pd.to_numeric(series, errors="coerce")
    med = s.median()
    mad = (s - med).abs().median()
    if pd.isna(med) or pd.isna(mad) or mad == 0:
        return s
    lo = med - k * 1.4826 * mad
    hi = med + k * 1.4826 * mad
    return s.clip(lo, hi)


def inventory_axes(enterprise: pd.DataFrame) -> pd.DataFrame:
    """把工业企业效益表折成两轴，返回 日期 / 需求 / 库存"""
    if enterprise is None or enterprise.empty:
        return pd.DataFrame(columns=["日期", "需求", "库存"])

    d = enterprise.copy()
    d["日期"] = pd.to_datetime(d["日期"])
    d = d.sort_values("日期").reset_index(drop=True)

    month_yoy = d.get("营业收入当月同比")
    if month_yoy is not None and month_yoy.notna().sum() >= 24:
        demand = mad_clip(month_yoy).rolling(DEMAND_SMOOTH, min_periods=2).mean()
    else:
        # 单月序列不够长时退回累计同比：有一点季节性，总比空轴好
        demand = pd.to_numeric(d.get("营业收入累计同比"), errors="coerce")

    d["需求"] = demand
    d["库存"] = pd.to_numeric(d.get("产成品存货同比"), errors="coerce")
    return d[["日期", "需求", "库存"]]


# 水平位置四象限：(需求是否高于中位, 库存是否高于中位)
ZONES: Dict[Tuple[bool, bool], Dict[str, str]] = {
    (True, True): {
        "zone": "主动补库",
        "tag": "扩张区",
        "note": "需求与库存均高于历史中位，企业处于主动补库阶段；该阶段营收弹性最大，后续取决于库存能否被需求消化。",
    },
    (False, True): {
        "zone": "被动补库",
        "tag": "见顶区",
        "note": "需求已回落至中位以下、库存仍处高位——典型的需求转弱与库存被动累积。",
    },
    (True, False): {
        "zone": "被动去库",
        "tag": "复苏区",
        "note": "需求高于中位而库存低于中位，产成品持续去化，企业尚未启动补库。",
    },
    (False, False): {
        "zone": "主动去库",
        "tag": "收缩区",
        "note": "需求与库存同处中位以下，企业主动去库存，等待需求拐点。",
    },
}


def quadrant_position(axes: pd.DataFrame,
                      window: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """按历史中位数切四象限，返回最新点位落在哪一格

    window 给定时只用最近 window 个月定中位数（默认全样本）。
    中位数而不是 0：存货同比长期为正，以 0 分割等于永远在「高库存」一侧。
    """
    if axes is None or axes.empty:
        return None
    d = axes.dropna(subset=["需求", "库存"])
    if len(d) < 24:
        return None
    if window:
        d = d.tail(window)

    mx = round(float(d["需求"].median()), 1)
    my = round(float(d["库存"].median()), 1)
    last = d.iloc[-1]
    x, y = float(last["需求"]), float(last["库存"])
    hi_x, hi_y = x >= mx, y >= my

    def block(col: str, value: float, median: float) -> Dict[str, Any]:
        return {
            "value": round(value, 1),
            "median": median,
            "gap": round(value - median, 1),
            "percentile": round(float((d[col] < value).mean() * 100), 1),
            "side": "high" if value >= median else "low",
        }

    info = ZONES[(hi_x, hi_y)]
    return {
        "zone": info["zone"],
        "zone_tag": info["tag"],
        "zone_note": info["note"],
        "as_of": last["日期"].strftime("%Y-%m"),
        "demand": block("需求", x, mx),
        "stock": block("库存", y, my),
    }


def zone_history(axes: pd.DataFrame, months: int = 36) -> list:
    """近 N 个月逐月落在哪一格

    象限图上的点只说位置，不说是哪个月、属于哪一格；这张列示把两者补上。
    分割用全样本中位数，与 quadrant_position 同一口径——换口径两边会对不上。
    """
    if axes is None or axes.empty:
        return []
    d = axes.dropna(subset=["需求", "库存"]).reset_index(drop=True)
    if len(d) < 24:
        return []
    mx = round(float(d["需求"].median()), 1)
    my = round(float(d["库存"].median()), 1)
    rows = []
    for _, r in d.tail(months).iterrows():
        x, y = float(r["需求"]), float(r["库存"])
        info = ZONES[(x >= mx, y >= my)]
        rows.append({
            "date": r["日期"].strftime("%Y-%m"),
            "zone": info["zone"],
            "tag": info["tag"],
            "demand": round(x, 1),
            "stock": round(y, 1),
        })
    return rows
