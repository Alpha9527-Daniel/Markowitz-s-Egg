"""跨模块数据新鲜度检查。

宏观概览把月度库存、月度贸易、日频汇率和年度人口放在同一页，各模块自己的
`as_of` 不足以提示「这一块已经落后正常发布节奏」。这里给每个数据文件定一个
容忍天数，输出 `data/freshness.json`，模板只负责展示，不做日期计算。

容忍天数按发布频率给：日频 10–12 天、月频 62 天、年度 400 天。月频的
`YYYY-MM` 按月末计算观测日（当月截到今天），避免月初起算把年龄多算近一个月。
节假日不做交易日历校准，阈值刻意留余量，避免把正常发布延迟误报为故障。
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

from utils.json_io import write_json
from pathlib import Path
from typing import Any

# (文件 stem, 展示名, 日期字段路径, 容忍天数, 口径)
SPECS = [
    ("market-snapshot", "首页快照", "date", 10, "日频"),
    ("macro-indicators", "宏观指标层", "as_of_daily", 10, "日频"),
    ("cycle-matrix", "普林格六阶段", "date", 55, "月频"),
    ("industrial", "工业与库存", "inventory.as_of", 62, "月频"),
    ("money-credit", "货币-信用", "as_of", 62, "月频"),
    ("commodity-axis", "商品轴", "as_of", 62, "月频"),
    ("commodity", "商品行情", "as_of", 12, "日频"),
    ("commodity-cot", "商品COT", "as_of", 16, "周频"),
    ("ng-fundamentals", "天然气库存与天气", "as_of", 18, "周频"),
    ("bond", "固收收益率", "as_of", 12, "日频"),
    ("liquidity", "流动性图谱", "as_of", 12, "日频"),
    ("real-rates", "全球利率", "as_of", 12, "日频"),
    ("fed-dots", "美联储点阵图", "as_of", 130, "季度"),
    ("policy-rates", "政策利率", "as_of", 12, "日频"),
    ("fx", "人民币汇率", "as_of", 12, "日频"),
    ("trade", "进出口贸易", "as_of", 62, "月频"),
    ("population", "人口趋势", "as_of", 400, "年度"),
    ("unlock", "解禁速览", "as_of", 12, "日频"),
    ("stock-diagnosis", "个股诊断", "updated", 30, "按需"),
    ("events", "事件驱动", "as_of", 30, "日历"),
    ("industry", "行业洞察", "date", 12, "日频"),
    ("tech-credit", "科技信用", "as_of", 12, "日频"),
    ("allocation", "组合回测", "generated_at", 12, "日频"),
    ("bl-compare", "配置对照（BL vs 风险平价）", "generated_at", 12, "日频"),
    ("sample-portfolios", "样本组合", "generated_at", 12, "日频"),
    ("us-curve", "美债曲线与信用利差", "as_of", 12, "日频"),
    ("signals", "每日信号快照", "as_of", 12, "日频"),
    ("cma", "预期收益与压力测试", "as_of", 12, "日频"),
    ("global-macro", "全球宏观", "as_of", 12, "日频"),
]


def _dig(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def parse_date(value: Any) -> date | None:
    """兼容 2026-11-30 / 2026-09 / 2025 / ISO datetime / 20261130。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(\d{4})-(\d{1,2})(?!-)", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), 1)
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{8})", text)
    if m:
        try:
            return datetime.strptime(text, "%Y%m%d").date()
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{4})", text)
    if m:
        # 年度序列以该年最后一个代表日为观测点
        return date(int(text), 12, 31)
    return None


def _effective_observed(raw: Any, observed: date, frequency: str, today: date) -> date:
    """月频的 YYYY-MM 代表整月观测，按月末算年龄；否则月初会把年龄多算近一个月。

    当月/当年这类尚未走完的周期，观测日截到今天，避免出现负年龄。
    """
    text = str(raw).strip()
    if frequency == "月频" and re.fullmatch(r"\d{4}-\d{1,2}", text):
        if observed.month == 12:
            observed = date(observed.year, 12, 31)
        else:
            observed = date(observed.year, observed.month + 1, 1) - timedelta(days=1)
    if observed > today:
        observed = today
    return observed


def build(snapshot_dir: Path, today: date | None = None) -> dict:
    snapshot_dir = Path(snapshot_dir)
    today = today or date.today()
    items: list[dict] = []
    for stem, label, path, threshold, frequency in SPECS:
        source = snapshot_dir / f"{stem}.json"
        raw = None
        if source.exists():
            try:
                raw = _dig(json.loads(source.read_text(encoding="utf-8")), path)
            except (OSError, ValueError):
                raw = None
        observed = parse_date(raw)
        if observed is not None:
            observed = _effective_observed(raw, observed, frequency, today)
        if observed is None:
            status = "unknown"
            age = None
            detail = "日期字段缺失或无法解析"
        else:
            age = (today - observed).days
            if age > threshold:
                status = "stale"
                detail = f"已超过 {frequency} 容忍窗口 {age - threshold} 天"
            elif age >= int(threshold * 0.75):
                status = "aging"
                detail = "接近容忍窗口上限"
            else:
                status = "ok"
                detail = "在容忍窗口内"
        items.append({
            "key": stem,
            "label": label,
            "as_of": str(raw) if raw is not None else None,
            "observed": observed.isoformat() if observed else None,
            "age_days": age,
            "threshold_days": threshold,
            "frequency": frequency,
            "status": status,
            "detail": detail,
        })

    stale = [i for i in items if i["status"] in {"stale", "unknown"}]
    aging = [i for i in items if i["status"] == "aging"]
    return {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "checked_at": today.isoformat(),
        "items": items,
        "stale": stale,
        "aging": aging,
        "ok_count": sum(i["status"] == "ok" for i in items),
        "total": len(items),
        "note": "容忍窗口按发布频率设定，含节假日余量；超过窗口只提示核验，不自动隐藏旧读数。",
    }


def write(payload: dict, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_json(path, payload)
