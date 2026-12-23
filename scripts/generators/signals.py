"""每日信号快照、周度变动与月度复盘。

把五个周期/流动性模型的「当前读数」压成一条可逐日比较的快照，落到
`data/signal-history.json`，再生成 `data/signals.json` 供 /weekly/ 与 /review/
两页读取。

五个模型口径不同，这里不合成单一结论，只做两件事：
  1. 把每个模型的当前状态统一翻译成「偏防守 / 偏进攻 / 偏商品」三类倾向，
     统计多数方向的一致度（支持多数派的模型数 / 模型总数），让分歧显性化；
  2. 和历史快照比：最近一次（约 7 天前）→ 本周变动；月初 → 本月复盘。

翻译规则固定写在本文件 SIDE_RULES 里，页面上原样展示，避免「黑箱打分」。
历史快照只增不改：同一日期重复生成时覆盖当天那条，不重复追加。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.json_io import write_json

SIDE_DEFENSE = "防守"
SIDE_ATTACK = "进攻"
SIDE_COMMODITY = "商品"
SIDE_NEUTRAL = "中性"

SIDE_RULES = [
    "普林格六阶段：占优资产为现金/债券 → 防守；股票 → 进攻；商品 → 商品",
    "宏观因子象限：衰退 → 防守（债券）；复苏 → 进攻（权益）；过热 → 商品；滞胀 → 防守（现金）",
    "工业库存（基钦）：主动补库 / 被动去库 → 进攻；被动补库 / 主动去库 → 防守",
    "货币-信用：宽货币宽信用 → 进攻；紧货币紧信用 → 防守；其余按象限占优资产归类",
    "流动性：资金紧或信用收缩（预警）→ 防守；资金松且信用阔 → 进攻；混合 → 中性",
]

MAX_HISTORY = 400  # 约一年半的日频快照，足够周度/月度回看


def _load(data_dir: Path, stem: str) -> Dict[str, Any]:
    path = Path(data_dir) / f"{stem}.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _side_asset(asset: str) -> str:
    text = str(asset or "")
    if any(k in text for k in ("现金", "债券", "货币", "短久期")):
        return SIDE_DEFENSE
    if any(k in text for k in ("股票", "权益", "成长")):
        return SIDE_ATTACK
    if "商品" in text:
        return SIDE_COMMODITY
    return SIDE_NEUTRAL


def _side_pring(asset: str) -> str:
    return _side_asset(asset)


def _side_macro(quadrant: str) -> str:
    return {
        "衰退": SIDE_DEFENSE,
        "复苏": SIDE_ATTACK,
        "过热": SIDE_COMMODITY,
        "滞胀": SIDE_DEFENSE,
    }.get(str(quadrant or ""), SIDE_NEUTRAL)


def _side_kitchin(phase: str) -> str:
    if phase in ("主动补库", "被动去库"):
        return SIDE_ATTACK
    if phase in ("被动补库", "主动去库"):
        return SIDE_DEFENSE
    return SIDE_NEUTRAL


def _side_money_credit(asset: str, name: str) -> str:
    side = _side_asset(asset)
    if side != SIDE_NEUTRAL:
        return side
    if "宽货币宽信用" in name:
        return SIDE_ATTACK
    if "紧货币紧信用" in name:
        return SIDE_DEFENSE
    return SIDE_NEUTRAL


def _side_liquidity(regime: Dict[str, Any]) -> str:
    tone = str(regime.get("tone") or "")
    tight = str(regime.get("tight")) == "True"
    wide = str(regime.get("wide")) == "True"
    if tone in ("warn", "bad") or tight:
        return SIDE_DEFENSE
    if not tight and wide:
        return SIDE_ATTACK
    return SIDE_NEUTRAL


def _model_list(cm: Dict[str, Any], mi: Dict[str, Any], ind: Dict[str, Any],
                mc: Dict[str, Any], lq: Dict[str, Any]) -> List[Dict[str, Any]]:
    models: List[Dict[str, Any]] = []

    # 1. 普林格六阶段
    stage = str(cm.get("current_stage") or "—")
    phase = str(cm.get("current_phase") or "—")
    best = str(cm.get("best_asset") or "—")
    models.append({
        "key": "pring",
        "name": "普林格六阶段",
        "reading": f"阶段 {stage} · {phase}",
        "detail": f"占优资产：{best}；{cm.get('logic') or ''}",
        "short": f"阶段{stage} {phase}",
        "side": _side_pring(best),
        "rule": "占优资产为现金/债券 → 防守；股票 → 进攻；商品 → 商品",
    })

    # 2. 宏观因子象限
    comp = mi.get("composite") or {}
    quad = str(comp.get("quadrant") or "—")
    models.append({
        "key": "macro",
        "name": "宏观因子象限",
        "reading": f"{quad}（增长 {comp.get('growth', '—')} / 通胀 {comp.get('inflation', '—')} 分位）",
        "detail": str(comp.get("quadrant_asset") or comp.get("quadrant_note") or ""),
        "short": f"增长{comp.get('growth', '—')} 通胀{comp.get('inflation', '—')} {quad}",
        "side": _side_macro(quad),
        "rule": "衰退→防守；复苏→进攻；过热→商品；滞胀→防守（现金）",
    })

    # 3. 工业库存（基钦）
    kit = (ind.get("kitchin") or {})
    kphase = str(kit.get("phase") or "—")
    pos = ((kit.get("position") or {}).get("zone")) or "—"
    models.append({
        "key": "kitchin",
        "name": "工业库存（基钦）",
        "reading": f"{kphase}（位置：{pos}）",
        "detail": str(kit.get("note") or ""),
        "short": f"{kphase} / {pos}",
        "side": _side_kitchin(kphase),
        "rule": "主动补库 / 被动去库 → 进攻；被动补库 / 主动去库 → 防守",
    })

    # 4. 货币-信用
    mq = (mc.get("quadrant") or {})
    mname = str(mq.get("name") or "—")
    masset = str(mq.get("asset") or "")
    models.append({
        "key": "money_credit",
        "name": "货币-信用",
        "reading": mname,
        "detail": str(mq.get("note") or ""),
        "short": mname,
        "side": _side_money_credit(masset, mname),
        "rule": "宽货币宽信用 → 进攻；紧货币紧信用 → 防守；其余按占优资产归类",
    })

    # 5. 流动性
    lreg = (lq.get("regime") or {})
    lname = str(lreg.get("name") or "—")
    models.append({
        "key": "liquidity",
        "name": "流动性",
        "reading": lname,
        "detail": str(lreg.get("asset") or ""),
        "short": lname,
        "side": _side_liquidity(lreg),
        "rule": "资金紧或信用收缩预警 → 防守；资金松且信用阔 → 进攻；混合 → 中性",
    })
    return models


def _snapshot_date(cm: Dict[str, Any], mi: Dict[str, Any]) -> str:
    for value in (cm.get("date"), mi.get("as_of_daily"), mi.get("as_of"), mi.get("as_of_monthly")):
        if value:
            return str(value)[:10]
    return date.today().isoformat()


def _agreement(models: List[Dict[str, Any]]) -> Dict[str, Any]:
    sides = [m["side"] for m in models]
    counts: Dict[str, int] = {}
    for s in sides:
        counts[s] = counts.get(s, 0) + 1
    total = len(sides) or 1
    order = [SIDE_DEFENSE, SIDE_ATTACK, SIDE_COMMODITY, SIDE_NEUTRAL]
    majority = max(order, key=lambda k: (counts.get(k, 0), -order.index(k)))
    count = counts.get(majority, 0)
    score = round(count / total * 100)
    dissent = [m["name"] for m in models if m["side"] != majority]
    return {
        "score": score,
        "majority": majority,
        "count": count,
        "total": len(sides),
        "counts": {k: counts.get(k, 0) for k in order if counts.get(k, 0)},
        "label": f"{count}/{len(sides)} 个模型指向{majority}",
        "dissent": dissent,
    }


def _summary_row(snap: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "date": snap["date"],
        "models": {m["key"]: m["short"] for m in snap["models"]},
        "sides": {m["key"]: m["side"] for m in snap["models"]},
        "labels": {m["key"]: m["reading"] for m in snap["models"]},
        "agreement_score": snap["agreement"]["score"],
        "majority_side": snap["agreement"]["majority"],
        "counts": snap["agreement"]["counts"],
    }


def _diff_rows(prev_models: Dict[str, str], curr_models: Dict[str, str],
               prev_sides: Dict[str, str], curr_sides: Dict[str, str],
               names: Dict[str, str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for key in ("pring", "macro", "kitchin", "money_credit", "liquidity"):
        before = prev_models.get(key)
        after = curr_models.get(key)
        if before is None or after is None:
            continue
        if before != after or prev_sides.get(key) != curr_sides.get(key):
            side_txt = ""
            if prev_sides.get(key) != curr_sides.get(key):
                side_txt = f"（倾向 {prev_sides.get(key)} → {curr_sides.get(key)}）"
            rows.append({
                "key": key,
                "name": names.get(key, key),
                "prev": before,
                "curr": after,
                "text": f"{before} → {after}{side_txt}",
            })
    return rows


def _monthly(history: List[Dict[str, Any]], today: str,
             names: Dict[str, str]) -> Dict[str, Any]:
    month = today[:7]
    rows = [s for s in history if str(s.get("date", "")).startswith(month)]
    if not rows:
        return {"month": month, "days": 0, "changes": [], "summary": "本月尚无快照。",
                "quadrant_counts": {}, "labels": {}}
    first, last = rows[0], rows[-1]
    changes = _diff_rows(first.get("models", {}), last.get("models", {}),
                         first.get("sides", {}), last.get("sides", {}), names)
    counts: Dict[str, int] = {}
    for s in rows:
        maj = s.get("majority_side") or "—"
        counts[maj] = counts.get(maj, 0) + 1
    return {
        "month": month,
        "days": len(rows),
        "first_date": first.get("date"),
        "last_date": last.get("date"),
        "changes": changes,
        "quadrant_counts": counts,
        "agreement_first": first.get("agreement_score"),
        "agreement_last": last.get("agreement_score"),
        "summary": ("本月模型读数出现 " + str(len(changes)) + " 处变化" if changes
                    else "本月模型读数未发生变化"),
        "rows": rows[-31:],
    }


def build(data_dir: Path, history_path: Path, target_path: Path,
          names: Optional[Dict[str, str]] = None,
          today: Optional[str] = None) -> Dict[str, Any]:
    data_dir = Path(data_dir)
    cm = _load(data_dir, "cycle-matrix")
    mi = _load(data_dir, "macro-indicators")
    ind = _load(data_dir, "industrial")
    mc = _load(data_dir, "money-credit")
    lq = _load(data_dir, "liquidity")

    snap_date = today or _snapshot_date(cm, mi)
    models = _model_list(cm, mi, ind, mc, lq)
    agreement = _agreement(models)
    snap = {
        "date": snap_date,
        "models": models,
        "agreement": agreement,
        "as_of": {
            "cycle": cm.get("date"),
            "macro": mi.get("as_of_daily") or mi.get("as_of"),
            "industrial": (ind.get("inventory") or {}).get("as_of"),
            "money_credit": mc.get("as_of"),
            "liquidity": lq.get("as_of"),
        },
    }
    row = _summary_row(snap)

    history: List[Dict[str, Any]] = []
    if Path(history_path).exists():
        try:
            old = json.loads(Path(history_path).read_text(encoding="utf-8"))
            history = list(old.get("snapshots") or [])
        except Exception:
            history = []
    # 同一天覆盖；日期升序
    history = [s for s in history if s.get("date") != snap_date]
    history.append(row)
    history.sort(key=lambda s: str(s.get("date")))
    history = history[-MAX_HISTORY:]

    names = names or {m["key"]: m["name"] for m in models}

    # 周度变动：取不晚于 snap_date - 7 天的最近一条快照
    cutoff = (datetime.strptime(snap_date, "%Y-%m-%d").date() - timedelta(days=7)).isoformat()
    earlier = [s for s in history if str(s.get("date")) <= cutoff]
    if earlier:
        prev = earlier[-1]
        changes = _diff_rows(prev.get("models", {}), row["models"],
                             prev.get("sides", {}), row["sides"], names)
        weekly = {
            "available": True,
            "from_date": prev["date"],
            "to_date": snap_date,
            "days": (datetime.strptime(snap_date, "%Y-%m-%d").date()
                     - datetime.strptime(prev["date"], "%Y-%m-%d").date()).days,
            "changes": changes,
            "score_prev": prev.get("agreement_score"),
            "score_curr": row["agreement_score"],
            "summary": ("本周 " + str(len(changes)) + " 个模型读数变化"
                        if changes else "本周模型读数无变化"),
        }
    else:
        earliest = history[0]["date"] if history else snap_date
        weekly = {
            "available": False,
            "from_date": earliest,
            "to_date": snap_date,
            "days": 0,
            "changes": [],
            "score_prev": None,
            "score_curr": row["agreement_score"],
            "summary": "历史快照不足 7 天，下周起自动生成周度对比（当前作为基线）。",
        }

    payload = {
        "as_of": snap_date,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "snapshot": snap,
        "agreement": agreement,
        "weekly": weekly,
        "monthly": _monthly(history, snap_date, names),
        "history": history[-60:],
        "side_rules": SIDE_RULES,
        "note": ("每日把五个模型的当前读数存一条快照；一致度 = 支持多数倾向的模型数 / 模型总数，"
                 "只度量方向是否同向，不表示正确概率。口径不同的模型本就允许分歧。"),
    }

    write_json(Path(history_path), {"updated": snap_date, "snapshots": history})
    write_json(Path(target_path), payload)
    return payload
