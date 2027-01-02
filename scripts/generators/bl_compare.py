"""配置概览对照：风险平价 vs 已提交的 BL 目标权重。

口径与 BL 配置器一致（沪深300ETF / 科创50ETF / 5年左右国债ETF / 黄金ETF），
统一使用同一价格面板、同一区间、同一成本与频率：

- 风险平价：每月用过去 120 日 EWMA 协方差重算权重，单资产 5%–70%，单次换手上限 15%；
- BL 目标：当前已提交的 target.weights 固定，每月回到目标权重（不设换手上限）。

默认从当前配置的生效起点（target.effective_since，即这组观点首次设定的日期）起算：
两条组合都在起点当天以各自权重初始建仓（建仓成本同样计 0 口径、后续调仓按 5bp 扣费），
比较的是「配置生效以来」的实际表现，而不是把当前目标带回 2021 年的假设回放。
若显式传 `start_date=None` 之外的模式或回退到 years 窗口，才会使用固定年数窗口。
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
    start_date: str | None = None,
    min_annual_days: int = 60,
) -> Dict[str, Any]:
    """生成 data/bl-compare.json 的 payload（不含图表，图表由更新入口写）。

    `start_date` 给定时从配置生效起点起算（默认调用方传 effective_since），
    未给定则回退到近 `years` 年窗口。`observations < min_annual_days` 时
    `sample_sufficient=False`，页面只展示区间累计收益/波动/回撤，不展示年化与夏普。
    """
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
        min_weight=min_weight, rf=rf, start_date=start_date,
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

    obs = int(res["observations"])
    sample_ok = obs >= int(min_annual_days)
    since_set = start_date is not None and str(start_date) != ""
    return {
        "status": "ok",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "start_date": res["start_date"].strftime("%Y-%m-%d"),
        "end_date": res["end_date"].strftime("%Y-%m-%d"),
        "observations": obs,
        "start_mode": "since_set" if since_set else "years_window",
        "effective_since": target.get("effective_since") or target.get("set_at") if since_set else target.get("set_at"),
        "sample_sufficient": sample_ok,
        "min_annual_days": int(min_annual_days),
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
            "comparison": ("风险平价 vs BL 目标（自配置起点起算）" if since_set
                           else "风险平价 vs BL 目标（当前目标权重历史回放）"),
            "target": f"生效 {target.get('effective_since') or start_date or target.get('set_at', '—')} · 数据截至 {target.get('as_of', '—')}",
            "sensitivity_window": f"近 {years} 年风险平价参数窗口（与上方配置以来区间独立）",
        },
        "note": (
            "对照从当前配置生效起点起算：两条组合均在起点首个交易日以各自权重建仓，"
            "此后按月再平衡并扣同一成本。配置不足 60 个交易日时只读区间累计收益与回撤，"
            "不对短样本做年化。若中途修改观点组，起点切换到新目标首次生效日。"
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
