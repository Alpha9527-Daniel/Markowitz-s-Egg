"""配置概览对照：风险平价 vs 已提交的 BL 目标权重。

口径与 BL 配置器一致（沪深300ETF / 科创50ETF / 5年左右国债ETF / 黄金ETF），
统一使用同一价格面板、同一区间、同一成本与频率：

- 风险平价：每月用过去 120 日 EWMA 协方差重算权重，单资产 5%–70%，单次换手上限 15%；
- BL 目标：当前已提交的 target.weights 固定，每月回到目标权重（不设换手上限）。

历史曲线是「把当前 BL 目标带回历史」的回放，不是逐期观点的可投资业绩；
它只回答「同一个区间里，当前目标与风险平价的差异有多大」。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from utils.json_io import write_json

from .portfolio import (
    DEFAULT_RF,
    run_target_comparison,
    sensitivity_analysis,
)


def _pct(v: float | None, digits: int = 2) -> float | None:
    return None if v is None else round(float(v) * 100, digits)


def _num(v: float | None, digits: int = 2) -> float | None:
    return None if v is None else round(float(v), digits)


def _metrics(m: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "total_return": _pct(m.get("total_return")),
        "annual_return": _pct(m.get("annual_return")),
        "volatility": _pct(m.get("volatility")),
        "sharpe": _num(m.get("sharpe")),
        "max_drawdown": _pct(m.get("max_drawdown")),
    }


def build(
    prices,
    cfg: Dict[str, Any],
    target: Dict[str, Any],
    lookback: int = 120,
    years: int = 5,
    cost_bps: float = 5.0,
    ewm_lambda: float = 0.94,
    max_turnover: float = 0.15,
    max_weight: float = 0.70,
    min_weight: float = 0.05,
    rf: float = DEFAULT_RF,
) -> Dict[str, Any]:
    """生成 data/bl-compare.json 的 payload（不含图表，图表由更新入口写）。"""
    assets = cfg.get("assets") or []
    order = cfg.get("order") or [a.get("key") for a in assets]
    meta = {a["key"]: a for a in assets if a.get("key") in order}
    target_weights = {
        a["key"]: float(target.get("weights", [])[i])
        for i, a in enumerate(assets)
        if i < len(target.get("weights", []))
    }
    res = run_target_comparison(
        prices, target_weights, lookback=lookback, years=years,
        cost_bps=cost_bps, ewm_lambda=ewm_lambda,
        max_turnover=max_turnover, max_weight=max_weight,
        min_weight=min_weight, rf=rf,
    )
    sensitivity = sensitivity_analysis(
        prices, lookback=lookback, years=years, cost_bps=cost_bps,
        ewm_lambda=ewm_lambda, max_turnover=max_turnover, rf=rf,
    )

    rp_w = res["current_weights"]
    bl_w = res["target_weights"]
    rp_rc = res["current_risk"]
    bl_rc = res["target_risk"]
    rows = []
    for key in order:
        a = meta.get(key) or {}
        rp = float(rp_w.get(key, 0.0))
        bl = float(bl_w.get(key, 0.0))
        rows.append({
            "key": key,
            "name": a.get("name") or key,
            "symbol": a.get("code") or "",
            "asset_class": a.get("asset_class") or "",
            "color": a.get("color") or "#a9a190",
            "risk_parity": round(rp * 100, 2),
            "bl_target": round(bl * 100, 2),
            "delta_pp": round((bl - rp) * 100, 2),
            "rc_risk_parity": round(float(rp_rc.get(key, 0.0)) * 100, 2),
            "rc_bl_target": round(float(bl_rc.get(key, 0.0)) * 100, 2),
        })

    # 按资产类别汇总（权益含沪深300与科创50）
    groups: Dict[str, Dict[str, float]] = {}
    for row in rows:
        g = groups.setdefault(row["asset_class"], {"risk_parity": 0.0, "bl_target": 0.0})
        g["risk_parity"] = round(g["risk_parity"] + row["risk_parity"], 2)
        g["bl_target"] = round(g["bl_target"] + row["bl_target"], 2)

    nav_rp = res["risk_parity"]["nav"]
    nav_bl = res["target"]["nav"]
    dd = res["drawdown"]
    series = {
        "dates": [d.strftime("%Y-%m-%d") for d in nav_rp.index],
        "nav_risk_parity": [round(float(v), 4) for v in nav_rp.values],
        "nav_bl_target": [round(float(v), 4) for v in nav_bl.values],
        "dd_dates": [d.strftime("%Y-%m-%d") for d in dd.index],
        "dd_risk_parity": [round(float(v) * 100, 2) for v in dd["risk_parity"]],
        "dd_bl_target": [round(float(v) * 100, 2) for v in dd["bl_target"]],
    }

    return {
        "status": "ok",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "start_date": res["start_date"].strftime("%Y-%m-%d"),
        "end_date": res["end_date"].strftime("%Y-%m-%d"),
        "observations": int(res["observations"]),
        "target_set_at": target.get("set_at"),
        "target_as_of": target.get("as_of"),
        "metrics": {
            "risk_parity": _metrics(res["metrics"]["risk_parity"]),
            "bl_target": _metrics(res["metrics"]["bl_target"]),
        },
        "weights": rows,
        "groups": [
            {"asset_class": k, **v} for k, v in groups.items()
        ],
        "sensitivity": sensitivity,
        "parameters": {
            "strategy": "120 日窗口 EWMA 协方差风险平价（λ=0.94）",
            "rebalance": "风险平价月度再平衡、单次单向换手上限 15%；BL 目标每月回到当前目标权重",
            "lookback_days": int(res["lookback"]),
            "cost_bps": float(res["cost_bps"]),
            "ewm_lambda": float(res["ewm_lambda"]),
            "max_turnover": float(res["max_turnover"]),
            "weight_bounds": "单资产 5%–70%，不加杠杆",
            "sharpe_rf": f"{rf * 100:.1f}%",
            "rf": rf,
            "comparison": "风险平价 vs BL 目标（当前目标权重历史回放）",
            "target": f"设定 {target.get('set_at', '—')} · 数据截至 {target.get('as_of', '—')}",
        },
        "note": (
            "BL 目标的历史曲线是把当前已提交目标权重带回同一回测区间（每月回到固定目标），"
            "不是逐期 BL 观点的历史业绩，也不代表未来收益；它只用于在同一成本与区间下"
            "对照风险平价与当前 BL 目标的差异。"
        ),
        "_series": series,
    }


def write_outputs(payload: Dict[str, Any], data_dir: Path, web_path: Path | None = None) -> Path:
    """写 data/bl-compare.json（模板通过 hugo.Data 读取）。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    target = data_dir / "bl-compare.json"
    clean = {k: v for k, v in payload.items() if not str(k).startswith("_")}
    write_json(target, clean)
    return target
