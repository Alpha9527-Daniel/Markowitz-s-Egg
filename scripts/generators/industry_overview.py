"""权益概览：把行业看板 latest.json 压成 data/industry.json。

看板数据在 static/equity/industry/data/ 下、由前端 JS 读取，Hugo 模板拿不到；
这里挑概览表格要用的列重写到 data/，让权益首页能像宏观概览一样静态渲染。
不复制走势/新闻/ETF，明细仍在看板页；只保留最新一个交易日。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from utils.json_io import write_json

# 表格列：key 与 latest.json 一致，label/unit 照看板的 13 列
COLS = [
    ("pe", "PE", "TTM"),
    ("pePct", "PE 分位", "5Y %"),
    ("turnover", "换手", "10D %"),
    ("turnoverPct", "换手分位", "5Y %"),
    ("roe", "ROE", "TTM %"),
    ("roeYoY", "ROE 同比", "pct"),
    ("roePct", "ROE 分位", "5Y %"),
    ("roeCap", "ROE Cap", "TTM %"),
    ("roeCapYoY", "Cap 同比", "pct"),
    ("roeCapPct", "Cap 分位", "5Y %"),
    ("r1w", "1 周", "%"),
    ("r1m", "1 月", "%"),
    ("r1y", "1 年", "%"),
]


def _num(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _judge(rows: List[Dict[str, Any]]) -> str:
    """从快照算一句核心结论：估值、拥挤、景气三端，不再依赖综合得分。"""
    if not rows:
        return ""

    def _extreme(key: str, label: str, unit: str = "%") -> str:
        vals = [(r["name"], r[key]) for r in rows if r.get(key) is not None]
        if not vals:
            return ""
        vals.sort(key=lambda x: x[1], reverse=True)
        # 标签以拉丁字母结尾（ROE）时补一个空格，中文结尾（分位）直接接「最高」
        sep = " " if label[-1].isascii() else ""
        return (f"{label}{sep}最高 {vals[0][0]} {vals[0][1]:.0f}{unit}、"
                f"最低 {vals[-1][0]} {vals[-1][1]:.0f}{unit}")

    parts = [
        p for p in (
            _extreme("pePct", "PE 分位"),
            _extreme("turnoverPct", "换手分位"),
            _extreme("roeCap", "加权 ROE"),
        ) if p
    ]
    return "；".join(parts) + "。" if parts else ""


def build(board_dir: Path, out_json: Path) -> Dict[str, Any]:
    src = Path(board_dir) / "latest.json"
    payload = json.loads(src.read_text(encoding="utf-8"))
    rows: List[Dict[str, Any]] = []
    for r in payload.get("industries") or []:
        row: Dict[str, Any] = {"name": r.get("name"), "code": r.get("code")}
        for key, _, _ in COLS:
            row[key] = _num(r.get(key))
        row["score"] = _num(r.get("模型总得分"))
        rows.append(row)

    out = {
        "date": payload.get("date"),
        "updated": payload.get("updated"),
        "count": len(rows),
        "source": "Industry-Insight · 申万一级行业看板",
        "judge": _judge(rows),
        "industries": rows,
    }
    write_json(Path(out_json), out)
    return out
