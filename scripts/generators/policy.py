"""政策利率层：央行公开市场操作（OMO）的隔夜与 7 天逆回购操作利率。

这两个利率才是「利率走廊」里真正被央行按着的那两条线：
  - 7 天逆回购利率是名义政策利率（2024 年 7 月起被明确为唯一主政策利率）；
  - 隔夜逆回购（临时正/逆回购）2024 年 7 月上线后，成了事实上的短端下限，
    通常比 7 天低 15–20bp。看资金面松紧，隔夜比 7 天更灵敏。

输出只做「最新一次操作 + 与上次同期限的变动」两件事，不画图：
OMO 是操作制，不是连续行情，画成线会把"没操作"和"利率没变"混在一起。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

TENOR_LABEL = {"隔夜": "OMO 1D", "7天": "OMO 7D", "14天": "OMO 14D", "28天": "OMO 28D"}


def _latest(ops: List[dict], tenor: str) -> Optional[dict]:
    cand = [o for o in ops if o.get("tenor") == tenor and o.get("rate")]
    return max(cand, key=lambda o: o["date"]) if cand else None


def _prev(ops: List[dict], tenor: str, before: str) -> Optional[dict]:
    cand = [o for o in ops if o.get("tenor") == tenor and o.get("rate") and o["date"] < before]
    return max(cand, key=lambda o: o["date"]) if cand else None


def _card(ops: List[dict], tenor: str) -> Optional[Dict[str, Any]]:
    cur = _latest(ops, tenor)
    if not cur:
        return None
    prev = _prev(ops, tenor, cur["date"])
    chg = round((cur["rate"] - prev["rate"]) * 100, 0) if prev else None
    return {
        "id": "omo_1d" if tenor == "隔夜" else "omo_7d",
        "label": TENOR_LABEL.get(tenor, f"OMO {tenor}"),
        "value": cur["rate"],
        "unit": "%",
        "tenor": tenor,
        "date": cur["date"],
        "amount": cur.get("amount"),
        "prev": prev["rate"] if prev else None,
        "prev_date": prev["date"] if prev else None,
        "chg_bp": chg,
    }


def build(raw: dict, snapshot_target: Path | None = None) -> Dict[str, Any]:
    ops = raw.get("ops") or []
    cards = [c for c in (_card(ops, "隔夜"), _card(ops, "7天")) if c]
    payload: Dict[str, Any] = {
        "as_of": max((c["date"] for c in cards), default=None),
        "source": "中国人民银行 · 公开市场业务交易公告",
        "omo_1d": next((c for c in cards if c["id"] == "omo_1d"), None),
        "omo_7d": next((c for c in cards if c["id"] == "omo_7d"), None),
        "ops": ops[:24],
        "limitations": [
            "OMO 是操作制不是行情：当天没有对应期限的操作，就没有新值，卡片沿用最近一次操作日",
            "隔夜逆回购 2024 年 7 月才上线，历史长度不如 7 天逆回购；两者不能直接当同一条曲线延伸",
            "公告页只列最近一屏，历史靠本地缓存累积，冷启动时看不到早年操作",
        ],
    }

    if snapshot_target:
        snapshot_target = Path(snapshot_target)
        snapshot_target.parent.mkdir(parents=True, exist_ok=True)
        snapshot_target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return payload
