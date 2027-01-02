"""BL 目标权重与调仓清单。

分工：
- data/bl-target.json 是「我的目标」——由 tools/bl-studio 本地调观点后产出并提交，
  只放观点强度、设定日期和后验权重，网页端不提供任何交互。
- data/bl-rebalance.json 是流水线产物——把新目标与上一期目标（首次用风险平价先验）
  对比，算出每项资产的买卖百分点与单边换手，供只读页展示。

关键约定：
1. 目标没变时保留上一期清单，不因每日刷新行情而把差额重置为 0。
2. 上一期 = 上一次提交的目标，不是上一次浏览器会话的滑块位置。
3. 权重用 generators/bl_config.solve_views 算，和本地工具保存时同一套算式。
"""
from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

from . import bl_config

try:
    from utils.json_io import write_json
except ImportError:  # pragma: no cover
    from scripts.utils.json_io import write_json

EPS_PP = 0.05  # 小于 0.05 个百分点的变化视为不动


def seed_target(cfg: dict) -> dict:
    """没有目标文件时的种子：零观点，后验即风险平价先验。"""
    return {
        "status": "ok",
        "set_at": cfg.get("as_of", datetime.now().strftime("%Y-%m-%d")),
        "as_of": cfg.get("as_of", ""),
        "tilts": [0.0] * len(cfg.get("views", [])),
        "weights": list(cfg.get("weight_rp", [])),
        "note": "尚未设定观点，暂以风险平价先验为目标。",
    }


def load_target(path: Path, cfg: dict) -> dict:
    """读目标文件；缺失或字段不合法时回退到种子目标。"""
    if not path.exists():
        return seed_target(cfg)
    try:
        raw = json.loads(path.read_bytes().decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return seed_target(cfg)
    n = len(cfg.get("views", []))
    tilts = raw.get("tilts")
    if not isinstance(tilts, list) or len(tilts) != n:
        return seed_target(cfg)
    try:
        tilts = [float(x) for x in tilts]
    except (TypeError, ValueError):
        return seed_target(cfg)
    if any(not -1.0 <= t <= 1.0 for t in tilts):
        return seed_target(cfg)

    # 权重以本地工具保存时算出的为准；缺失时用当前配置重算，始终保持同一套算式
    res = bl_config.solve_views(cfg, tilts)
    weights = raw.get("weights")
    if not isinstance(weights, list) or len(weights) != len(res["weights"]):
        weights = res["weights"]
    else:
        try:
            weights = [float(x) for x in weights]
        except (TypeError, ValueError):
            weights = res["weights"]
    return {
        "status": "ok",
        "set_at": str(raw.get("set_at", cfg.get("as_of", ""))),
        "as_of": str(raw.get("as_of", cfg.get("as_of", ""))),
        "tilts": tilts,
        "weights": [round(float(x), 10) for x in weights],
        "note": str(raw.get("note", "")),
    }


def same_target(a: dict | None, b: dict | None) -> bool:
    """目标是否相同：只看观点强度。

    重新保存同一组观点（设定日变了）不算新目标——否则每次点保存都会
    拿上一期权重当基准重算一遍，明明没调却冒出一份反向清单。
    """
    if not a or not b:
        return False
    ta, tb = a.get("tilts"), b.get("tilts")
    if not isinstance(ta, list) or not isinstance(tb, list) or len(ta) != len(tb):
        return False
    return all(abs(float(x) - float(y)) < 1e-9 for x, y in zip(ta, tb))


def build_actions(cfg: dict, target: dict, previous_weights: list[float]) -> list[dict]:
    """逐资产生成买卖清单：from/to 都是小数权重，delta_pp 是百分点。"""
    prior = cfg["weight_rp"]
    rows = []
    for i, asset in enumerate(cfg["assets"]):
        frm, to = float(previous_weights[i]), float(target["weights"][i])
        d = to - frm
        pp = d * 100.0
        side = "buy" if pp > EPS_PP else "sell" if pp < -EPS_PP else "hold"
        rows.append({
            "key": asset["key"],
            "name": asset["name"],
            "code": asset.get("code", ""),
            "asset_class": asset.get("asset_class", ""),
            "color": asset.get("color", ""),
            "prior": round(float(prior[i]), 10),
            "from": round(frm, 10),
            "to": round(to, 10),
            "delta_pp": round(pp, 2),
            "side": side,
        })
    return rows


def build(cfg: dict, target: dict, old_payload: dict | None) -> dict:
    """生成对外 payload：目标未变则沿用上一期清单，只刷新数据日期。

    `set_at` 是最近一次保存日期；`effective_since` 是当前这组观点首次生效的日期——
    重复保存同一组观点不会重置 `effective_since`，对照回放与组合跟踪都以此为准。
    """
    generated = datetime.now().strftime("%Y-%m-%d")
    old_target = (old_payload or {}).get("target") if old_payload else None
    if same_target(old_target, target):
        payload = copy.deepcopy(old_payload)
        payload["as_of"] = cfg.get("as_of", "")
        payload["generated_at"] = generated
        # 观点没变但重新保存过：沿用清单，只把展示用的日期/备注更新成新的
        payload["set_at"] = target["set_at"]
        payload["effective_since"] = (
            old_payload.get("effective_since")
            or old_target.get("set_at")
            or target["set_at"]
        )
        payload["target"] = target
        return payload

    if old_payload and isinstance(old_payload.get("target", {}).get("weights"), list):
        previous_weights = old_payload["target"]["weights"]
        baseline = "previous"
    else:
        previous_weights = cfg["weight_rp"]
        baseline = "prior"

    actions = build_actions(cfg, target, previous_weights)
    turnover = sum(abs(r["delta_pp"]) for r in actions) / 2.0
    payload = {
        "status": "ok",
        "generated_at": generated,
        "as_of": cfg.get("as_of", ""),
        "set_at": target["set_at"],
        "effective_since": target["set_at"],
        "baseline": baseline,
        "target": target,
        "previous": {
            "set_at": old_payload.get("set_at", "") if old_payload else "",
            "weights": [round(float(x), 10) for x in previous_weights],
        },
        "actions": actions,
        "turnover_pp": round(turnover, 2),
        "views": [
            {"label": v["label"], "tilt": target["tilts"][i]}
            for i, v in enumerate(cfg["views"])
        ],
        "note": (
            "清单对比的是你上一次提交的目标（首次以风险平价先验为基准），"
            "差额为百分点；单边换手 = Σ|Δw|/2。目标不变时清单不随每日行情重置。"
            "这里是情景假设，不是交易指令。"
        ),
    }
    return payload


def write_outputs(payload: dict, data_dir: Path, web_path: Path) -> list[Path]:
    paths = [data_dir / "bl-rebalance.json", web_path]
    for p in paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json(p, payload)
    return paths


def update_history(old_history: dict | None, target: dict,
                   effective_since: str, max_items: int = 60) -> dict:
    """维护目标版本存档：每当观点组变化时追加一条，供回溯「上一次/历次配置」。

    相同观点重复保存不重复入档；每条记录保留首次生效日 `effective_since`、
    保存日 `set_at`、观点强度 `tilts` 与后验权重 `weights`。
    """
    items = list((old_history or {}).get("items") or [])
    last_target = items[-1] if items else None
    # items 里直接存的是与 target 同构的字段（含 tilts），same_target 只读 tilts
    if not same_target(last_target, target):
        items.append({
            "set_at": target.get("set_at"),
            "effective_since": effective_since,
            "as_of": target.get("as_of"),
            "tilts": list(target.get("tilts") or []),
            "weights": [round(float(x), 10) for x in (target.get("weights") or [])],
            "note": target.get("note", ""),
        })
    items = items[-max_items:]
    return {
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "count": len(items),
        "items": items,
    }
