"""美联储点阵图：把 SEP 点阵分布整理成页面读数与 ECharts option。

点阵图回答「FOMC 参与者认为利率会走到哪」：
  - 每个点是一位参与者对某预测年末（或更长周期）联邦基金利率目标区间中点的预测；
  - 点的高度是利率档位，同一档有多人时横向并排；
  - 金色菱形折线是各年中位数，灰色虚线是上一期 SEP 的中位路径。

图上不画标题和图例：标题由页面 sheet 头承担，图例用 HTML 画（与 COT 图一致），
这样图例可用站点的字体与颜色变量。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional


def median_of(dots: list[list[float | int]]) -> Optional[float]:
    """由 [[rate, count], ...] 展开后的中位数（偶数取中间两档均值）。"""
    vals: List[float] = []
    for rate, count in dots or []:
        vals.extend([float(rate)] * int(count))
    if not vals:
        return None
    vals.sort()
    n = len(vals)
    mid = n // 2
    med = vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2
    return round(med, 4)


def _fmt_rate(v: Optional[float]) -> str:
    if v is None:
        return "—"
    text = f"{float(v):.3f}".rstrip("0").rstrip(".")
    return text + "%"


def _fmt_target(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return f"{float(v):.2f}%"


def _delta(chg: Optional[float], has_prev: bool) -> tuple[str, str]:
    if not has_prev:
        return "", "flat"
    if chg is None:
        return "—", "flat"
    bp = int(round(chg))
    if bp > 0:
        return f"+{bp}bp", "up"
    if bp < 0:
        return f"-{abs(bp)}bp", "down"
    return "持平", "flat"


def _meeting_label(meeting: str) -> str:
    try:
        y, m = meeting[:4], int(meeting[5:7])
        return f"{y} 年 {m} 月 SEP"
    except (ValueError, TypeError):
        return "SEP"


def build(data: dict, target: Optional[dict] = None) -> Dict[str, Any]:
    """组装 data/fed-dots.json：中位路径、环比变动、摘要与口径说明。"""
    years = list(data.get("years") or [])
    dist = data.get("dist") or {}
    meeting = str(data.get("meeting") or "")
    prev = data.get("prev") or {}
    prev_meeting = prev.get("meeting")
    prev_years = prev.get("years") or []
    prev_dist = prev.get("dist") or {}
    prev_med = {y: median_of(prev_dist.get(y) or []) for y in prev_years}
    prev_label = f"{int(str(prev_meeting)[5:7])} 月" if prev_meeting else None

    medians: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for y in years:
        dots = dist.get(y) or []
        n = sum(int(c) for _, c in dots)
        med = median_of(dots)
        pm = prev_med.get(y)
        chg = round((med - pm) * 100, 1) if (med is not None and pm is not None) else None
        chg_text, direction = _delta(chg, prev_label is not None)
        counts[y] = n
        medians.append({
            "year": y,
            "label": y,
            "value": med,
            "text": _fmt_rate(med),
            "count": n,
            "level_count": len(dots),
            "prev": pm,
            "chg_bp": chg,
            "chg_text": chg_text,
            "dir": direction,
        })

    max_n = max(counts.values()) if counts else 0

    tgt: Optional[Dict[str, Any]] = None
    if target:
        tgt = {
            "lower": target.get("lower"),
            "upper": target.get("upper"),
            "mid": target.get("mid"),
            "as_of": target.get("as_of"),
            "lower_text": _fmt_target(target.get("lower")),
            "upper_text": _fmt_target(target.get("upper")),
            "mid_text": _fmt_rate(target.get("mid")),
        }

    summary = _summary(medians, tgt, prev_label, meeting)
    note = _note(medians, tgt, meeting, prev_meeting)

    return {
        "as_of": meeting,
        "meeting": meeting,
        "meeting_label": _meeting_label(meeting),
        "prev_meeting": prev_meeting,
        "prev_label": prev_label,
        "participants": max_n,
        "years": years,
        "medians": medians,
        "target": tgt,
        "summary": summary,
        "note": note,
    }


def _year_phrase(label: str) -> str:
    return "长期" if label == "长期" else f"{label} 年"


def _summary(medians: List[Dict[str, Any]], target: Optional[Dict[str, Any]],
             prev_label: Optional[str], meeting: str) -> str:
    parts: List[str] = []

    # 某年全员落在同一档（常见于当前年份）时，直接点出共识
    for m in medians:
        if m["level_count"] == 1 and m["count"]:
            if target and m["value"] is not None and abs(m["value"] - target["mid"]) < 1e-6:
                parts.append(
                    f"{_year_phrase(m['label'])} {m['count']} 位参与者一致落在当前区间中点 {m['text']}。"
                )
            else:
                parts.append(
                    f"{_year_phrase(m['label'])} {m['count']} 位参与者一致落在 {m['text']}。"
                )
            break

    if prev_label:
        changed = [m for m in medians if m["chg_bp"] not in (None, 0)]
        flat = [m["label"] for m in medians if m["chg_bp"] == 0]
        if changed:
            bits = "、".join(f"{m['label']} {m['chg_text']}" for m in changed)
            text = f"较 {prev_label}中位：{bits}"
            if flat:
                text += f"，{'、'.join(flat)} 持平"
            parts.append(text + "。")
        else:
            parts.append(f"各年中位与 {prev_label}持平。")

    if target and meeting[:4].isdigit():
        next_year = str(int(meeting[:4]) + 1)
        nxt = next((m for m in medians if m["label"] == next_year), None)
        if nxt and nxt["value"] is not None:
            diff = int(round((nxt["value"] - target["mid"]) * 100))
            if abs(diff) >= 1:
                word = "高" if diff > 0 else "低"
                parts.append(
                    f"{nxt['label']} 中位 {nxt['text']}，较当前区间中点 {target['mid_text']} "
                    f"{word} {abs(diff)}bp。"
                )
    return "".join(parts)


def _note(medians: List[Dict[str, Any]], target: Optional[Dict[str, Any]],
          meeting: str, prev_meeting: Optional[str]) -> str:
    bits = [
        "点为每位 FOMC 参与者预测的年末联邦基金利率目标区间中点（长期为更长周期均衡利率），"
        "中位数为全部预测的中值"
    ]
    groups: Dict[int, List[str]] = {}
    for m in medians:
        groups.setdefault(m["count"], []).append(m["label"])
    if len(groups) > 1:
        detail = "；".join(
            f"{'、'.join(labels)} {n} 位" for n, labels in sorted(groups.items(), reverse=True)
        )
        bits.append(f"各年参与者：{detail}")
    source = f"来源：美联储 SEP（{meeting}）"
    if prev_meeting:
        source += f"，对比期 {prev_meeting} SEP"
    bits.append(source)
    if target:
        bits.append(
            f"当前目标区间 {target['lower_text']}–{target['upper_text']}"
            f"（截至 {target['as_of']}，FRED DFEDTARU/L）"
        )
    return "；".join(bits) + "。"


def chart_option(data: dict, payload: dict) -> Dict[str, Any]:
    """ECharts option：散点按档位横向并排，中位折线 + 上一期中位虚线。"""
    years = list(payload.get("years") or data.get("years") or [])
    dist = data.get("dist") or {}
    medians = payload.get("medians") or []
    totals = {m["label"]: m["count"] for m in medians}
    medvals = {m["label"]: m["value"] for m in medians}
    labels = [m["label"] for m in medians]

    max_count = max(totals.values()) if totals else 0
    size = 7 if max_count >= 14 else 8
    step = round(size * 0.92, 2)

    dots: List[Dict[str, Any]] = []
    for i, y in enumerate(years):
        for rate, count in dist.get(y) or []:
            count = int(count)
            rate = round(float(rate), 4)
            for k in range(count):
                dx = (k - (count - 1) / 2.0) * step
                dots.append({
                    "value": [i, rate],
                    "symbolOffset": [round(dx, 2), 0],
                    "year": y,
                    "rate": rate,
                    "count": count,
                    "total": totals.get(y, 0),
                    "median": medvals.get(y),
                })

    median_points = [
        [i, round(float(m["value"]), 4)]
        for i, m in enumerate(medians) if m.get("value") is not None
    ]
    prev_points = [
        [i, round(float(m["prev"]), 4)]
        for i, m in enumerate(medians) if m.get("prev") is not None
    ]

    all_vals = [d["rate"] for d in dots] + [p[1] for p in median_points] + [p[1] for p in prev_points]
    if all_vals:
        lo, hi = min(all_vals), max(all_vals)
        y_min = math.floor((lo - 0.2) * 2) / 2
        y_max = math.ceil((hi + 0.05) * 2) / 2
        if y_max <= hi:
            y_max = hi + 0.25
        if y_max - y_min < 1.0:
            y_max = y_min + 1.0
    else:
        y_min, y_max = 0.0, 5.0

    opt: Dict[str, Any] = {
        "backgroundColor": "transparent",
        "animation": False,
        "tooltip": {
            "trigger": "item",
            "formatter": "fed-dot",
            "backgroundColor": "#141a21",
            "borderColor": "#414a55",
            "borderWidth": 1,
            "padding": [9, 12],
            "textStyle": {"color": "#d8d3c6", "fontSize": 12},
            "extraCssText": "box-shadow:0 8px 22px rgba(0,0,0,.45);",
        },
        "grid": {"left": 44, "right": 18, "top": 30, "bottom": 30, "containLabel": False},
        "xAxis": {
            "type": "category",
            "data": labels,
            "axisLine": {"lineStyle": {"color": "#2a3038"}},
            "axisTick": {"show": False},
            "axisLabel": {"color": "#a8a090", "fontSize": 11, "margin": 12},
            "splitLine": {"show": True, "lineStyle": {"color": "#171d26"}},
        },
        "yAxis": {
            "type": "value",
            "name": "%",
            "min": y_min,
            "max": y_max,
            "interval": 0.5,
            "nameTextStyle": {"color": "#a8a090", "fontSize": 10, "align": "left"},
            "nameGap": 12,
            "axisLine": {"show": False},
            "axisTick": {"show": False},
            "axisLabel": {"color": "#8f887a", "fontSize": 10},
            "splitLine": {"lineStyle": {"color": "#171d26"}},
        },
        "series": [
            {
                "name": "参与者预测",
                "type": "scatter",
                "symbolSize": size,
                "data": dots,
                "itemStyle": {"color": "#8ea3b8", "borderColor": "#0e1218", "borderWidth": 1},
                "emphasis": {
                    "scale": 1.35,
                    "itemStyle": {"borderColor": "#f2eee4", "borderWidth": 1},
                },
                "z": 3,
            },
            {
                "name": "本次中位",
                "type": "line",
                "data": median_points,
                "symbol": "diamond",
                "symbolSize": 11,
                "lineStyle": {"color": "#d3ab3a", "width": 1.4},
                "itemStyle": {"color": "#f7e9bd", "borderColor": "#0e1218", "borderWidth": 1.5},
                "z": 5,
                "silent": True,
            },
        ],
    }
    if payload.get("prev_label") and len(prev_points) >= 2:
        opt["series"].append({
            "name": "上期中位",
            "type": "line",
            "data": prev_points,
            "symbol": "circle",
            "symbolSize": 6,
            "lineStyle": {"color": "#8c939c", "width": 1.2, "type": "dashed"},
            "itemStyle": {"color": "#0e1218", "borderColor": "#8c939c", "borderWidth": 1.4},
            "z": 4,
            "silent": True,
        })
    return opt
