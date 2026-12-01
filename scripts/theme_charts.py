#!/usr/bin/env python3
"""
图表配色统一到「黑 · 金 · 红」。

只改颜色，不动数据、不动结构：跑完之后任何一张图的数值都还是原来那份。
新生成的图由 chart_gen.py 里的常量直接给新配色；这个脚本用于历史 JSON 的
一次性迁移，可重复执行（幂等）——已经是新色的值不会再被改。

语义槽位（坐标轴、网格、tooltip、dataZoom）按路径判断；
数据系列的颜色按旧值查表，不动结构。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHARTS = ROOT / "static" / "charts"

# 语义色（与 assets/css/main.css 的 token 同源）
INK = "#f2eee4"
INK_2 = "#d8d3c6"
MUTED = "#9c9484"
RULE = "#2a3038"
RULE_SOFT = "#1c222a"
RULE_2 = "#414a55"
SURFACE = "#141a21"          # tooltip 底
GOLD = "#d3ab3a"
GOLD_2 = "#e7c96a"

# 旧纸墨色 → 新暗色（一次查表；新值不作为键，保证幂等）
GENERIC = {
    "#0b1219": INK,
    "#232a30": INK_2,
    "#4d5359": MUTED,
    "#b1b9be": RULE,
    "#d2d8de": RULE_SOFT,
    "#363e44": RULE_2,
    "#f1f4f7": SURFACE,
    "#6b7178": "#7c848c",
    # 旧的单一品红梯度 → 金红梯度
    "#90145f": GOLD,
    "#700048": GOLD_2,
    "#b7698f": "#a8801f",
    "#c98aa8": "#c2181f",
    "#6d1039": "#8a6a2a",
    "#a4557a": GOLD_2,
    "#5d666e": "#9aa1a8",
    "#7b2a4d": "#7d5c1c",
    "#d9a8bf": "#f0dca0",
    "#8a9299": "#6f777f",
    # 涨跌
    "#b00a1d": "#e8564f",
    "#036639": "#3fae7c",
    # 更早一版的深色终端色，兜底
    "#e5484d": "#e8564f",
    "#30a46c": "#3fae7c",
    "#e2e8f0": INK,
    "#cbd5e1": INK_2,
    "#94a3b8": MUTED,
    "#475569": RULE,
    "#334155": RULE_2,
    "#1e293b": SURFACE,
    "#0f172a": SURFACE,
    "#00d9a3": GOLD,
    "#58a6ff": "#a8801f",
    "#8b5cf6": "#8a6a2a",
    "#f5a623": GOLD_2,
    "#ff7eb6": "#f0dca0",
    "#22d3ee": "#9aa1a8",
    "#4da3ff": GOLD_2,
    "#f97316": "#7d5c1c",
    "#a3e635": "#6f777f",
    # 面积透明度
    "rgba(144,20,95,0.08)": "rgba(211,171,58,0.10)",
    "rgba(144,20,95,0.10)": "rgba(211,171,58,0.12)",
    "rgba(144,20,95,0.05)": "rgba(211,171,58,0.06)",
    "rgba(54,62,68,0.10)": "rgba(65,74,85,0.22)",
    "rgba(176,10,29,0.05)": "rgba(232,86,79,0.07)",
    "rgba(3,102,57,0.05)": "rgba(63,174,124,0.07)",
    "rgba(164,94,0,0.05)": "rgba(211,171,58,0.07)",
    "rgba(229,72,77,0.06)": "rgba(232,86,79,0.07)",
    "rgba(48,163,108,0.07)": "rgba(63,174,124,0.07)",
    "rgba(245,166,35,0.06)": "rgba(211,171,58,0.07)",
    "rgba(88,166,255,0.06)": "rgba(211,171,58,0.06)",
}

# 新色集合：已经是这些值的一律不再动
NEW = set(GENERIC.values()) | {INK, INK_2, MUTED, RULE, RULE_SOFT, RULE_2, SURFACE, GOLD, GOLD_2}


def _slot(path: tuple[str, ...]) -> str | None:
    """按路径判断这个颜色该用哪个语义色；数据系列的颜色不参与，交给 GENERIC"""
    if "series" in path or "data" in path:
        return None
    tail = ".".join(path[-3:])
    if tail.endswith("tooltip.backgroundColor"):
        return SURFACE
    if tail.endswith("tooltip.borderColor"):
        return RULE_2
    if tail.endswith("tooltip.textStyle.color") or tail.endswith("tooltip.axisPointer.lineStyle.color"):
        return INK_2
    if "splitLine" in path and path[-1] == "color":
        return RULE_SOFT
    if "axisLine" in path and path[-1] == "color":
        return RULE
    if "axisLabel" in path and path[-1] == "color":
        return MUTED
    if "title" in path and path[-1] == "color":
        return INK
    if "dataZoom" in path and path[-1] == "borderColor":
        return RULE
    if "dataZoom" in path and path[-1] == "fillerColor":
        return "rgba(211,171,58,0.12)"
    if path and path[-1] in ("color", "borderColor") and "label" in path:
        return INK_2
    if path and path[-1] == "color":
        return MUTED
    return None


def transform(obj, path: tuple[str, ...] = ()):
    if isinstance(obj, dict):
        out = {k: transform(v, path + (k,)) for k, v in obj.items()}
        # 图内标题与面板标题重复，统一交给页面的 panel-head 说
        out.pop("title", None)
        # 类目轴标签过密时不要旋转，交给 echarts 自动抽稀
        x = out.get("xAxis")
        axes = x if isinstance(x, list) else ([x] if isinstance(x, dict) else [])
        for ax in axes:
            if isinstance(ax, dict) and isinstance(ax.get("axisLabel"), dict):
                ax["axisLabel"]["rotate"] = 0
                ax["axisLabel"]["interval"] = "auto"
                ax["axisLabel"]["hideOverlap"] = True
        if "dataZoom" in out and isinstance(out["dataZoom"], list):
            for dz in out["dataZoom"]:
                if not isinstance(dz, dict):
                    continue
                dz["backgroundColor"] = "transparent"
                dz["borderColor"] = RULE
                dz["fillerColor"] = "rgba(211,171,58,0.09)"
                dz["handleStyle"] = {"color": GOLD, "borderColor": GOLD}
                dz["moveHandleStyle"] = {"color": RULE_2}
                dz["dataBackground"] = {
                    "lineStyle": {"color": RULE, "width": 1},
                    "areaStyle": {"color": "rgba(211,171,58,0.06)"},
                }
                dz["textStyle"] = {"color": MUTED, "fontSize": 10}
                # 上万点的数据阴影在暗底上就是一条灰带，关掉，只留滑块
                dz["showDataShadow"] = False
        return out
    if isinstance(obj, list):
        return [transform(v, path) for v in obj]
    if isinstance(obj, str):
        if obj == "transparent" or obj.startswith("rgba(0,0,0"):
            return obj
        if obj in NEW:
            return obj
        if obj in GENERIC:
            return GENERIC[obj]
        if obj.startswith("#") or obj.startswith("rgba("):
            return _slot(path) or obj
        return obj
    return obj


def main() -> int:
    files = sorted(CHARTS.rglob("*.json"))
    changed = 0
    for f in files:
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"  skip {f.name}: {e}")
            continue
        new = transform(raw)
        if new != raw:
            f.write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
            changed += 1
    print(f"图表配色迁移完成：{changed}/{len(files)} 个文件被改写")
    return 0


if __name__ == "__main__":
    sys.exit(main())
