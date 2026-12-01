"""
由工业增加值与工业企业效益数据推导周期状态

产出 data/industrial.json，供 Hugo 模板读取：
  value_added  工业增加值最新读数（读数留存，2026-12 起不再进入模型矩阵）
  inventory    产成品存货与营收最新读数
  kitchin      库存（基钦）周期四象限判断，附逐月水平位置
"""

# 2026-12：美林投资时钟从模型矩阵撤下（增长轴与本模型的营收轴重复，CPI/PPI 双口径
# 还会给出两个象限），增长与通胀的水平改由宏观因子模型（分位数）承担，本文件的
# clock_state 与 CLOCK_PHASES 一并删除；value_added 仅保留读数。
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from utils.json_io import write_json

import pandas as pd

from generators.inventory import inventory_axes, quadrant_position, zone_history

# 库存周期四象限：需求方向 × 库存方向
KITCHIN_PHASES = {
    ("up", "up"): {
        "phase": "主动补库",
        "tag": "扩张",
        "note": "需求回升、企业主动补库，景气扩张中段；周期股与商品相对占优。",
    },
    ("up", "down"): {
        "phase": "被动去库",
        "tag": "复苏早期",
        "note": "需求先回暖、库存仍在去化，企业尚未补库；权益通常先于商品启动。",
    },
    ("down", "up"): {
        "phase": "被动补库",
        "tag": "见顶",
        "note": "需求转弱而库存被动累积，是周期见顶的典型信号；久期与防御资产占优。",
    },
    ("down", "down"): {
        "phase": "主动去库",
        "tag": "收缩后期",
        "note": "需求与库存同降，企业主动出清；债券最优，等待需求拐点出现。",
    },
}

def _direction(series: pd.Series, lag: int = 3, smooth: int = 3,
               eps: float = 0.05) -> Dict[str, Any]:
    """用 3 个月均值的 lag 期变化判断方向，eps 为死区，避免贴边抖动"""
    s = pd.to_numeric(series, errors="coerce").dropna()
    if len(s) <= lag:
        return {"direction": "flat", "delta": 0.0, "value": None}
    ma = s.rolling(smooth, min_periods=1).mean()
    now = float(ma.iloc[-1])
    past = float(ma.iloc[-1 - lag])
    delta = now - past
    if delta > eps:
        direction = "up"
    elif delta < -eps:
        direction = "down"
    else:
        direction = "flat"
    return {"direction": direction, "delta": round(delta, 2), "value": round(float(s.iloc[-1]), 2)}


def kitchin_state(enterprise: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """库存（基钦）周期：方向定阶段，水平定位置，连续两月同向才确认换阶段。

    phase 由两轴的 3 个月变动决定——周期是边际概念，看的不是高低而是拐向；
    position 由两轴相对历史中位数的位置决定——回答「现在站在周期的哪个高度」。
    单月 delta 容易被基数修订带翻，所以候选阶段需要当月与上月方向一致才写入
    `phase`；不一致时保留上一次已确认阶段，并把候选写进 `confirmation`。
    """
    axes = inventory_axes(enterprise)
    if axes.empty:
        return None
    d = axes.dropna(subset=["需求", "库存"]).reset_index(drop=True)
    if len(d) < 24:
        return None

    # 轴序列本身已经平滑过（需求是 3 个月均值），这里不再二次平滑：
    # 再滚一次会把最近一个月的拐向抹掉，周期判断最需要的恰恰是那个拐向
    demand = _direction(d["需求"], smooth=1, eps=0.3)
    stock = _direction(d["库存"], smooth=1, eps=0.3)

    def direction_at(series: pd.Series, end: int) -> str:
        return _direction(series.iloc[:end + 1], smooth=1, eps=0.3)["direction"]

    keys = []
    for i in range(len(d)):
        keys.append((direction_at(d["需求"], i), direction_at(d["库存"], i)))

    current_key = keys[-1]
    previous_key = keys[-2] if len(keys) > 1 else None
    current_confirmed = previous_key == current_key and current_key in KITCHIN_PHASES
    candidate = KITCHIN_PHASES.get(
        current_key,
        {"phase": "方向不明", "tag": "—", "note": "需求或库存方向落在死区内。"},
    )

    # 沿历史找最近一次「连续两月同向」的阶段；若当月未确认，就沿用该阶段。
    confirmed_key = None
    for j in range(1, len(keys)):
        if keys[j] == keys[j - 1] and keys[j] in KITCHIN_PHASES:
            confirmed_key = keys[j]
    info = (KITCHIN_PHASES.get(confirmed_key) if confirmed_key else None) or {
        "phase": "方向待确认", "tag": "确认中",
        "note": "两轴方向尚未连续两个月一致，暂不切换阶段。",
    }
    if not current_confirmed:
        info = {**info, "tag": "确认中"}

    confirmation = {
        "required_months": 2,
        "confirmed": current_confirmed,
        "candidate": candidate["phase"],
        "current_key": "/".join(current_key),
        "previous_key": "/".join(previous_key) if previous_key else None,
        "note": ("连续两月方向一致，阶段已确认。" if current_confirmed else
                 f"当月候选为{candidate['phase']}，与上月方向不一致，沿用上次确认阶段。"),
    }

    latest = d.iloc[-1]
    out: Dict[str, Any] = {
        "phase": info["phase"],
        "tag": info["tag"],
        "note": info["note"],
        "candidate_phase": candidate["phase"],
        "confirmation": confirmation,
        "as_of": latest["日期"].strftime("%Y-%m"),
        "demand": {
            "value": demand["value"],
            "delta": demand["delta"],
            "direction": demand["direction"],
            "label": "营业收入单月同比（3 月均）",
        },
        "stock": {
            "value": stock["value"],
            "delta": stock["delta"],
            "direction": stock["direction"],
            "label": "产成品存货同比",
        },
    }

    pos = quadrant_position(axes)
    if pos:
        out["position"] = pos
        if pos["zone"] != candidate["phase"]:
            out["shift"] = (
                f"位置仍在{pos['zone']}区，方向已落到{candidate['phase']}："
                "该错位多见于周期拐点前后，此时以方向为准。"
            )
    # 逐月列示：象限图上的点是位置，这张表补上「哪个月、哪一格」
    zones = zone_history(axes)
    if zones:
        out["zone_history"] = zones

    raw = enterprise.copy()
    raw["日期"] = pd.to_datetime(raw["日期"])
    raw = raw.dropna(subset=["产成品存货同比"]).sort_values("日期")
    if not raw.empty:
        last = raw.iloc[-1]
        out["finished_goods"] = round(float(last["产成品存货"]), 1) if pd.notna(last.get("产成品存货")) else None
        out["revenue_cum"] = round(float(last["营业收入累计"]), 1) if pd.notna(last.get("营业收入累计")) else None
    return out


def build_payload(value_added: pd.DataFrame, enterprise: pd.DataFrame,
                  updated: str) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "updated": updated,
        "source": "国家统计局",
        "unit": "同比 %",
    }

    if not value_added.empty:
        v = value_added.dropna(subset=["当月同比"]).sort_values("日期")
        if not v.empty:
            last = v.iloc[-1]
            prev = v.iloc[-2] if len(v) > 1 else last
            payload["value_added"] = {
                "as_of": last["日期"].strftime("%Y-%m"),
                "yoy": round(float(last["当月同比"]), 1),
                "cumulative": round(float(last["累计同比"]), 1) if pd.notna(last.get("累计同比")) else None,
                "prev": round(float(prev["当月同比"]), 1) if pd.notna(prev.get("当月同比")) else None,
            }

    if not enterprise.empty:
        e = enterprise.dropna(subset=["产成品存货同比"]).sort_values("日期")
        if not e.empty:
            last = e.iloc[-1]
            payload["inventory"] = {
                "as_of": last["日期"].strftime("%Y-%m"),
                "finished_goods": round(float(last["产成品存货"]), 1) if pd.notna(last.get("产成品存货")) else None,
                "yoy": round(float(last["产成品存货同比"]), 1),
                "revenue_yoy": round(float(last["营业收入累计同比"]), 1) if pd.notna(last.get("营业收入累计同比")) else None,
                "revenue_month_yoy": round(float(last["营业收入当月同比"]), 1) if pd.notna(last.get("营业收入当月同比")) else None,
            }

    kitchin = kitchin_state(enterprise)
    if kitchin:
        payload["kitchin"] = kitchin

    payload["note"] = (
        "需求轴取营业收入单月同比的 3 个月均值，先按 3 倍 MAD 缩尾——单月同比由累计值相减得到，"
        "统计局每年修订上年基数，不缩尾的话修订会变成尖峰，把 3 个月均值一起带偏。"
        "库存轴是产成品存货同比，本身为时点口径，没有累计口径的年内季节性。"
        "四象限按两轴的历史中位数分割，不用 0：存货同比长期为正，以 0 分割等于永远站在「高库存」一侧。"
        "库存阶段需连续两个月同向才确认换挡。"
    )
    return payload


def write_payload(payload: Dict[str, Any], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_json(path, payload)
