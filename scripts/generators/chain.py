"""产业链：把人工清单（data/chain-spec.json）与当日快照合成页面 payload。

分工固定：**结构与口径靠人工，行情靠采集**。这里不做任何估计——国产化率、价值
捕获、代表公司都原样搬到 payload，只补三件可算的事：

1. 环节的清单内合计成交额（亿元）；
2. 环节的清单内等权涨跌（%），缺行情的公司不参与平均，不按 0 计；
3. 环节落在哪个象限（国产化率中值 vs 阈值 40%，价值捕获 vs high/low）。

象限阈值 40% 是本站约定，不是行业标准，页面脚注会写明。国产化率一律带口径与
年份，混用口径（设备 21% / 35% / 55% 三套）会直接把象限摆错。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

QUADRANTS = [
    ("tl", "高价值 · 未突破", "替代空间最大，也最难——真正的卡脖子在这里。"),
    ("tr", "高价值 · 已站稳", "替代已经兑现，接下来看份额与价格。"),
    ("bl", "低价值 · 未突破", "缺口不算大，但缺了照样停线，先解决有无。"),
    ("br", "低价值 · 已替代", "拼成本与交付，价格战是常态。"),
]

CHAIN_ORDER = ["ai", "both", "ic"]
TIER_ORDER = ["up", "mid", "down"]


def chg_text(v: float | None) -> str:
    """涨跌的显示串。0.00 是有效值，必须显示成 +0.00% 而不是「—」。"""
    return "—" if v is None else f"{v:+.2f}%"


def chg_class(v: float | None) -> str:
    if v is None or v == 0:
        return ""
    return "is-up" if v > 0 else "is-down"


def _agg(stage: dict, quotes: dict) -> dict:
    rows, amt, chgs = [], 0.0, []
    for c in stage["companies"]:
        q = quotes.get(c["code"]) or {}
        has = q.get("chg_pct") is not None
        rows.append({
            "code": c["code"],
            "name": c["name"],
            "chg": q.get("chg_pct"),
            "chg_txt": chg_text(q.get("chg_pct")),
            "chg_cls": chg_class(q.get("chg_pct")),
            "amount_yi": q.get("amount_yi"),
        })
        if has:
            chgs.append(q["chg_pct"])
            amt += q.get("amount_yi") or 0.0
    avg = round(sum(chgs) / len(chgs), 2) if chgs else None
    return {
        "n": len(rows),
        "quoted": len(chgs),
        "amount_yi": round(amt, 1) if chgs else None,
        "amount_txt": f"{amt:.0f} 亿" if chgs else "—",
        "chg_pct": avg,
        "chg_txt": chg_text(avg),
        "chg_cls": chg_class(avg),
        "companies": rows,
    }


def quadrant_of(mid: float, value: str, threshold: float) -> str:
    return ("t" if value == "high" else "b") + ("l" if mid < threshold else "r")


def build(spec: dict, quotes: dict, meta: dict) -> dict:
    threshold = float(spec.get("threshold", 40))
    stages = []
    for s in spec["stages"]:
        item = {k: s[k] for k in ("id", "chain", "tier", "name", "desc", "loc",
                                  "value", "value_note", "indicator", "barrier")}
        item.update(_agg(s, quotes))
        item["quad"] = quadrant_of(item["loc"]["mid"], item["value"], threshold)
        stages.append(item)

    order = {c: i for i, c in enumerate(CHAIN_ORDER)}
    tier_order = {t: i for i, t in enumerate(TIER_ORDER)}
    stages.sort(key=lambda x: (order.get(x["chain"], 9), tier_order.get(x["tier"], 9),
                               x["loc"]["mid"]))

    chains = []
    for chain in spec["chains"]:
        rows = []
        for tier in chain["tiers"]:
            # 共有环节（chain=both）在全局排序里自成一组，落进某一行时要按国产化率重排，
            # 否则「存储」永远吊在本段最后，打乱「从最卡到最不卡」的读法。
            picked = sorted(
                [x for x in stages
                 if x["tier"] == tier["id"] and x["chain"] in (chain["id"], "both")],
                key=lambda x: x["loc"]["mid"])
            amt = sum(x["amount_yi"] or 0.0 for x in picked)
            has_amt = any(x["amount_yi"] is not None for x in picked)
            rows.append({**tier, "stages": picked,
                         "amount_txt": f"{amt:.0f} 亿" if has_amt else "—"})
        total = sum(len(r["stages"]) for r in rows)
        chains.append({**chain, "rows": rows, "n_stages": total})

    quads = []
    for qid, name, note in QUADRANTS:
        items = [{"id": x["id"], "name": x["name"], "chain": x["chain"],
                  "loc_mid": x["loc"]["mid"], "value": x["value"]}
                 for x in sorted(stages, key=lambda y: y["loc"]["mid"]) if x["quad"] == qid]
        quads.append({"id": qid, "name": name, "note": note, "items": items})

    tl = next(q for q in quads if q["id"] == "tl")
    hardest = sorted(tl["items"], key=lambda x: x["loc_mid"])[:3]
    settled = len(next(q for q in quads if q["id"] == "tr")["items"]) + \
        len(next(q for q in quads if q["id"] == "br")["items"])
    hard_txt = "、".join(f"{x['name']}（{x['loc_mid']:g}%）" for x in hardest)
    call = (f"{len(stages)} 个环节里 {len(tl['items'])} 个还在「高价值 · 未突破」，"
            f"国产化率最低的三处是 {hard_txt}；"
            f"另有 {settled} 个环节已经越过 40% 的线，问题从「能不能做」变成「赚不赚钱」。")

    n_quoted = sum(1 for x in stages if x["quoted"])
    payload = {
        "as_of": meta.get("quote_date") or datetime.now().astimezone().date().isoformat(),
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "threshold": threshold,
        "chains": chains,
        "stages": stages,
        "quadrants": quads,
        "call": call,
        "counts": {
            "stages": len(stages),
            "companies": sum(len(x["companies"]) for x in stages),
            "quoted_stages": n_quoted,
        },
        "quote": {
            "status": meta.get("status", "degraded"),
            "source": meta.get("source"),
            "fetched_at": meta.get("fetched_at"),
            "quote_date": meta.get("quote_date"),
            "missing": meta.get("missing", []),
            "note": ("环节规模用清单内合计成交额度量，不用市值：快照接口不返回股本，"
                     "逐只取股本要打 52 次接口，且清单不是全口径，市值合计会系统性低估。"),
        },
        "basis": {
            "threshold": "40% 是本站约定，不是行业标准；换个阈值，四象限的边界会整体挪动。",
            "caliber": "国产化率一律标注口径与年份，设备有 21%（新购额）/ 35%（保有量）/"
                       "55%（招标额）三套，混用会直接把象限摆错。",
            "value": "价值捕获只分高/低：高＝毛利率 35% 以上或占下游成本 20% 以上，"
                     "依据写在每个环节的说明里。",
            "list": "代表公司是人工精选的 2–4 家，不是行业全成分；成交额与涨跌只代表这份清单。",
        },
    }
    return payload


def write_outputs(payload: dict, snapshot_dir: Path) -> Path:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    path = snapshot_dir / "chain.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    return path


def load_spec(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
