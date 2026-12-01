"""首页「样本组合」回测：一个区间、三条腿、四个指标。

为什么单资产也要跑一遍回测函数：单资产不是「买着不动就完了」，
它同样要落在和风险平价、60/40 完全相同的起止日和交易日序列上，
否则同区间的对比就是假的。所以统一取 lookback 之后的第一天作为起点。
"""
from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd

from generators.portfolio import (
    TRADING_DAYS,
    _run_strategy,
    ewma_covariance,
    performance_metrics,
    risk_parity_weights,
)

# 顺序即页面上的顺序：先三条单资产基准，再两个组合，最后留给 Black-Litterman
ROWS = [
    {"key": "sh000888", "col": "equity", "name": "上证综指全收益", "tag": "100% 权益"},
    {"key": "bond10y", "col": "bond", "name": "国债 10Y", "tag": "100% 债券"},
    {"key": "gold", "col": "gold", "name": "黄金", "tag": "100% 商品"},
    {"key": "rp", "name": "风险平价", "tag": "三资产 · EWMA · 月度再平衡"},
    {"key": "p6040", "name": "60/40", "tag": "股 60 / 债 40"},
]


def _pct(v, digits: int = 1):
    return None if v is None else round(float(v) * 100, digits)


def _num(v, digits: int = 2):
    return None if v is None else round(float(v), digits)


def _row(key: str, name: str, tag: str, metrics: dict) -> dict:
    return {
        "key": key,
        "name": name,
        "tag": tag,
        "annual_return": _pct(metrics.get("annual_return")),
        "volatility": _pct(metrics.get("volatility")),
        "sharpe": _num(metrics.get("sharpe")),
        "max_drawdown": _pct(metrics.get("max_drawdown")),
    }


def build(
    prices: pd.DataFrame,
    lookback: int = 120,
    years: int = 5,
    cost_bps: float = 5.0,
    ewm_lambda: float = 0.94,
    max_turnover: float = 0.15,
) -> Dict[str, Any]:
    """三条腿的价格矩阵 → 六个样本组合的同区间指标。"""
    if lookback < 60:
        raise ValueError("EWMA 风险平价的滚动窗口不应小于 60 个交易日")
    returns = prices.pct_change(fill_method=None).dropna()
    if len(returns) < lookback + TRADING_DAYS:
        raise ValueError("有效收益样本不足一年")
    returns = returns.tail(min(len(returns), lookback + TRADING_DAYS * years))

    def rp_func(history: pd.DataFrame) -> pd.Series:
        return risk_parity_weights(ewma_covariance(history, lam=ewm_lambda))

    fixed_6040 = pd.Series({"equity": 0.60, "bond": 0.40, "gold": 0.0})

    def p6040_func(_: pd.DataFrame) -> pd.Series:
        return fixed_6040.reindex(returns.columns).fillna(0.0)

    rp = _run_strategy(returns, rp_func, lookback, cost_bps,
                       max_turnover=max_turnover)
    p6040 = _run_strategy(returns, p6040_func, lookback, cost_bps)

    # 单资产与两个组合共用同一段交易日：策略从 lookback 之后第一天开始跑
    window = rp["returns"].index
    single = returns.loc[window]

    rows: List[dict] = []
    for spec in ROWS:
        if spec["key"] == "rp":
            rows.append(_row("rp", spec["name"], spec["tag"], performance_metrics(rp["returns"])))
        elif spec["key"] == "p6040":
            rows.append(_row("p6040", spec["name"], spec["tag"], performance_metrics(p6040["returns"])))
        else:
            series = single[spec["col"]]
            rows.append(_row(spec["key"], spec["name"], spec["tag"], performance_metrics(series)))

    best = max((r for r in rows if r["sharpe"] is not None), key=lambda r: r["sharpe"])["key"]

    # Black-Litterman 组合还没做出来，这行先占位：页面上留出位置，但不编数字
    rows.append({
        "key": "bl",
        "name": "Black-Litterman",
        "tag": "待模型上线",
        "annual_return": None,
        "volatility": None,
        "sharpe": None,
        "max_drawdown": None,
        "pending": True,
    })

    latest = returns.iloc[-lookback:]
    weights = risk_parity_weights(ewma_covariance(latest, lam=ewm_lambda))
    # short 只给页面脚注用：1/3 版面上写全名会把一行挤成两行
    label = {"equity": ("上证全收益", "股"), "bond": ("国债 10Y", "债"), "gold": ("黄金", "金")}
    rp_weights = [
        {
            "name": label.get(col, (col, col))[0],
            "short": label.get(col, (col, col))[1],
            "weight": round(float(w) * 100, 1),
        }
        for col, w in weights.items()
    ]

    return {
        "window": {
            "start": window[0].strftime("%Y-%m-%d"),
            "end": window[-1].strftime("%Y-%m-%d"),
            "years": years,
            "observations": int(len(window)),
            "cost_bps": float(cost_bps),
            "lookback_days": int(lookback),
            "ewm_lambda": float(ewm_lambda),
            "max_turnover": float(max_turnover),
            "return_basis": "全收益：000888 上证综合全收益指数 / ETF 前复权净值",
        },
        "best": {"sharpe": best},
        "rows": rows,
        # 页面右下角那句口径说明用得到：风险平价最新一期权重
        "rp_weights": rp_weights,
    }
