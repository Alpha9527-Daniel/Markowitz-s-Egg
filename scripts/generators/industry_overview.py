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
    """从快照算一句核心结论：得分分布 + 高低估值两端。"""
    if not rows:
        return ""
    hi_score = [r["name"] for r in rows if (r.get("score") or 0) >= 1]
    lo_score = [r["name"] for r in rows if (r.get("score") or 0) <= -1]
    pe = [(r["name"], r["pePct"]) for r in rows if r.get("pePct") is not None]
    pe.sort(key=lambda x: x[1], reverse=True)
    parts = []
    if hi_score:
        parts.append(f"模型得分 ≥ +1 的只 {len(hi_score)} 个（{'、'.join(hi_score[:3])}）")
    else:
        parts.append("没有行业模型得分 ≥ +1")
    if lo_score:
        parts.append(f"≤ −1 的有 {len(lo_score)} 个")
    if pe:
        parts.append(f"PE 分位最高 {pe[0][0]} {pe[0][1]:.0f}%、最低 {pe[-1][0]} {pe[-1][1]:.0f}%")
    return "；".join(parts) + "。"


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
