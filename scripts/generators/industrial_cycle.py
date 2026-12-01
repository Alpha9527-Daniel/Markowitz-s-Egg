"""
由工业增加值与工业企业效益数据推导周期状态

产出 data/industrial.json，供 Hugo 模板读取：
  value_added  工业增加值最新读数
  inventory    产成品存货与营收最新读数
  kitchin      库存（基钦）周期四象限判断
  clock        美林时钟象限判断（增长用工业增加值同比，通胀用 CPI 同比）
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

from generators.inventory import inventory_axes, quadrant_position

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

# 美林时钟四象限：增长方向 × 通胀方向
CLOCK_PHASES = {
    ("up", "down"): {"phase": "复苏", "asset": "股票", "note": "增长回升、通胀回落，盈利改善而成本压力小。"},
    ("up", "up"): {"phase": "过热", "asset": "商品", "note": "增长与通胀同升，上游价格弹性最大。"},
    ("down", "up"): {"phase": "滞胀", "asset": "现金", "note": "增长回落而通胀仍高，盈利与估值双杀。"},
    ("down", "down"): {"phase": "衰退", "asset": "债券", "note": "增长与通胀同降，利率下行推动债券最优。"},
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
    """库存（基钦）周期：方向定阶段，水平定位置

    phase 由两轴的 3 个月变动决定——周期是边际概念，看的不是高低而是拐向；
    position 由两轴相对历史中位数的位置决定——回答「现在站在周期的哪个高度」。
    两者在拐点前后必然出现错位，此时以方向为准，并把错位写进结论。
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
    key = (demand["direction"], stock["direction"])
    info = KITCHIN_PHASES.get(key, {"phase": "方向不明", "tag": "—",
                                    "note": "需求或库存方向落在死区内。"})

    latest = d.iloc[-1]
    out: Dict[str, Any] = {
        "phase": info["phase"],
        "tag": info["tag"],
        "note": info["note"],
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
        if pos["zone"] != info["phase"]:
            out["shift"] = (
                f"位置还在{pos['zone']}区，方向已经落到{info['phase']}："
                "该错位多见于周期拐点前后，此时以方向为准。"
            )

    raw = enterprise.copy()
    raw["日期"] = pd.to_datetime(raw["日期"])
    raw = raw.dropna(subset=["产成品存货同比"]).sort_values("日期")
    if not raw.empty:
        last = raw.iloc[-1]
        out["finished_goods"] = round(float(last["产成品存货"]), 1) if pd.notna(last.get("产成品存货")) else None
        out["revenue_cum"] = round(float(last["营业收入累计"]), 1) if pd.notna(last.get("营业收入累计")) else None
    return out


def clock_state(value_added: pd.DataFrame, cpi: Optional[pd.DataFrame],
                ppi: Optional[pd.DataFrame] = None) -> Optional[Dict[str, Any]]:
    if value_added.empty or cpi is None or cpi.empty:
        return None

    cpi_yoy_col = None
    for col in cpi.columns:
        if "全国" in col and "同比" in col:
            cpi_yoy_col = col
            break
    if cpi_yoy_col is None:
        return None

    cpi_df = cpi.copy()
    date_col = "日期" if "日期" in cpi_df.columns else None
    if date_col is None:
        return None
    cpi_df[date_col] = pd.to_datetime(cpi_df[date_col])
    cpi_df = cpi_df.dropna(subset=[date_col]).sort_values(date_col)

    growth = _direction(value_added["当月同比"], eps=0.05)
    inflation = _direction(cpi_df[cpi_yoy_col], eps=0.05)
    key = (growth["direction"], inflation["direction"])
    info = CLOCK_PHASES.get(key, {"phase": "方向不明", "asset": "—", "note": "增长或通胀方向落在死区内。"})

    result = {
        "phase": info["phase"],
        "asset": info["asset"],
        "note": info["note"],
        "growth": {"value": growth["value"], "delta": growth["delta"], "direction": growth["direction"]},
        "inflation": {"value": inflation["value"], "delta": inflation["delta"],
                      "direction": inflation["direction"], "as_of": cpi_df[date_col].iloc[-1].strftime("%Y-%m")},
    }

    # PPI 与 CPI 背离时给出提示：上游价格压力会被 CPI 口径抹掉
    if ppi is not None and not ppi.empty:
        ppi_col = next((c for c in ppi.columns if "同比" in c), None)
        if ppi_col:
            ppi_series = pd.to_numeric(ppi[ppi_col], errors="coerce").dropna()
            if len(ppi_series):
                ppi_now = round(float(ppi_series.iloc[-1]), 1)
                result["ppi"] = {"value": ppi_now, "direction": _direction(ppi_series)["direction"]}
                if abs(ppi_now - float(inflation["value"])) >= 2:
                    result["caveat"] = (
                        f"PPI 同比 {ppi_now:.1f}% 与 CPI {float(inflation['value']):.1f}% 明显背离："
                        "通胀轴用的是 CPI，若改用 PPI，象限会偏向过热或滞胀。"
                    )
    return result


def build_payload(value_added: pd.DataFrame, enterprise: pd.DataFrame,
                  cpi: Optional[pd.DataFrame], updated: str,
                  ppi: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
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
    clock = clock_state(value_added, cpi, ppi)
    if clock:
        payload["clock"] = clock

    payload["note"] = (
        "需求轴取营业收入单月同比的 3 个月均值，先按 3 倍 MAD 缩尾——单月同比由累计值相减得到，"
        "统计局每年修订上年基数，不缩尾的话修订会变成尖峰，把 3 个月均值一起带偏。"
        "库存轴是产成品存货同比，本身为时点口径，没有累计口径的年内季节性。"
        "四象限按两轴的历史中位数分割，不用 0：存货同比长期为正，以 0 分割等于永远站在「高库存」一侧。"
    )
    return payload


def write_payload(payload: Dict[str, Any], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
