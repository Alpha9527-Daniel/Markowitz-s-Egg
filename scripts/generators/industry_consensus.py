"""行业一致预期与资金面代理。

两个输入：
  1. scripts/fetchers/分析师意见.xlsx：31 个申万一级行业的配置意见（超配 / 平配 / 低配）。
     这是**单一来源**的配置建议表，不是多家机构预期汇总——页面上必须这么写。
  2. static/equity/industry/data/etf.json（Industry-Insight 同步）：行业 ETF 的
     当日成交额、规模与涨跌。用它做「资金面代理」，不是主力资金净流入。

估值与盈利分位来自 data/industry.json（PE / 换手 / ROE / 加权 ROE 历史分位）。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from utils.json_io import write_json

STANCE_ORDER = {"超配": 0, "平配": 1, "低配": 2}
CONSENSUS_XLSX = Path(__file__).resolve().parent.parent / "fetchers" / "分析师意见.xlsx"


def _load_stances(path: Path) -> Dict[str, str]:
    if not path.exists():
        return {}
    try:
        df = pd.read_excel(path)
        if "行业名称" not in df.columns or "分析师意见" not in df.columns:
            return {}
        return {str(r["行业名称"]).strip(): str(r["分析师意见"]).strip()
                for _, r in df.iterrows() if str(r["行业名称"]).strip()}
    except Exception:
        return {}


def _load_etf(path: Path) -> Dict[str, Dict[str, Any]]:
    """按行业代码汇总 ETF 数量、当日成交额（亿元）、规模（亿元）、成交额加权涨跌。"""
    if not path.exists():
        return {}
    try:
        import json
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for code, rows in (doc.get("industries") or {}).items():
        items = [r for r in (rows or []) if isinstance(r, dict)]
        if not items:
            continue
        amount = sum(float(r.get("amount") or 0) for r in items)
        scale = sum(float(r.get("scale") or 0) for r in items)
        chg_num = sum(float(r.get("chg") or 0) * float(r.get("amount") or 0) for r in items)
        out[str(code)] = {
            "count": len(items),
            "amount_yi": round(amount / 1e8, 2),
            "scale_yi": round(scale / 1e8, 2),
            "chg_weighted": round(chg_num / amount, 2) if amount else None,
            "updated": doc.get("updated"),
            "leaders": [str(r.get("name")) for r in sorted(
                items, key=lambda x: float(x.get("amount") or 0), reverse=True)[:2]],
        }
    return out


def build(data_dir: Path, etf_path: Path, target_path: Path,
          xlsx_path: Optional[Path] = None) -> Dict[str, Any]:
    data_dir = Path(data_dir)
    import json
    industry = {}
    ind_path = data_dir / "industry.json"
    if ind_path.exists():
        try:
            industry = json.loads(ind_path.read_text(encoding="utf-8"))
        except Exception:
            industry = {}
    rows_in = industry.get("industries") or []
    stances = _load_stances(xlsx_path or CONSENSUS_XLSX)
    if not stances:
        # 分析师意见.xlsx 被 .gitignore 排除（本地敏感文件），CI 里没有这份表：
        # 沿用上一次提交的 data/industry-consensus.json 里的配置意见，避免把已覆盖的行业刷成「未评级」。
        prev_path = Path(target_path)
        if prev_path.exists():
            try:
                prev = json.loads(prev_path.read_text(encoding="utf-8"))
                stances = {
                    str(r.get("name")): str(r.get("stance"))
                    for r in (prev.get("rows") or [])
                    if r.get("name") and r.get("stance") not in ("", "未评级")
                }
            except Exception:
                stances = {}
    etfs = _load_etf(etf_path)

    rows: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for item in rows_in:
        name = str(item.get("name") or "")
        code = str(item.get("code") or "")
        stance = stances.get(name) or "未评级"
        counts[stance] = counts.get(stance, 0) + 1
        etf = etfs.get(code) or {}
        rows.append({
            "name": name,
            "code": code,
            "stance": stance,
            "pe": item.get("pe"),
            "pePct": item.get("pePct"),
            "roe": item.get("roe"),
            "roePct": item.get("roePct"),
            "roeCapPct": item.get("roeCapPct"),
            "turnoverPct": item.get("turnoverPct"),
            "r1w": item.get("r1w"),
            "r1m": item.get("r1m"),
            "r1y": item.get("r1y"),
            "etf_count": etf.get("count", 0),
            "etf_amount_yi": etf.get("amount_yi"),
            "etf_scale_yi": etf.get("scale_yi"),
            "etf_chg": etf.get("chg_weighted"),
            "etf_leaders": etf.get("leaders") or [],
        })

    rows.sort(key=lambda r: (STANCE_ORDER.get(r["stance"], 9),
                             -(float(r["roePct"]) if r.get("roePct") is not None else -1)))

    payload = {
        "as_of": industry.get("date") or datetime.now().strftime("%Y-%m-%d"),
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "industry_updated": industry.get("updated"),
        "stance_counts": counts,
        "rows": rows,
        "sources": {
            "consensus": "分析师配置意见表（scripts/fetchers/分析师意见.xlsx）",
            "valuation": "Industry-Insight 申万一级行业看板（PE / 换手 / ROE 历史分位）",
            "etf": "Industry-Insight ETF 行情（成交额 / 规模 / 涨跌）",
        },
        "limitations": [
            "分析师意见是单一来源的配置建议（超配 / 平配 / 低配），不是多家机构一致预期的汇总；本次样本全部为「平配」或未覆盖，不代表市场共识",
            "ETF 成交额与规模只是行业资金面的代理变量，不是主力资金净流入，也不含场外与个股口径",
            "估值分位为历史区间内的相对位置（数据源口径），低分位不等于便宜，需结合 ROE 与盈利质量",
            "行业分类为申万一级，跨行业对比受成分股结构影响",
        ],
        "note": ("把「卖方配置意见」「估值/盈利分位」「行业 ETF 成交额」放在同一张表里对照："
                 "一致预期只说明卖方立场，资金面代理只说明当日交易活跃度，二者都不构成买卖建议。"),
    }
    write_json(Path(target_path), payload)
    return payload
