"""可审计的风险平价回测：滚动协方差、月度再平衡、权重漂移与交易成本。"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def _normalize_with_bounds(weights: np.ndarray, min_weight: float, max_weight: float) -> np.ndarray:
    """归一化后重新投影到上下限，避免 clip 再归一化破坏权重上限。"""
    result = np.clip(np.asarray(weights, dtype=float), min_weight, max_weight)
    for _ in range(100):
        difference = 1.0 - float(result.sum())
        if abs(difference) < 1e-12:
            break
        eligible = result < max_weight - 1e-12 if difference > 0 else result > min_weight + 1e-12
        if not eligible.any():
            raise ValueError("权重上下限与满仓约束不兼容")
        result[eligible] += difference / int(eligible.sum())
        result = np.clip(result, min_weight, max_weight)
    return result


def risk_parity_weights(
    covariance: pd.DataFrame,
    min_weight: float = 0.05,
    max_weight: float = 0.70,
    iterations: int = 500,
) -> pd.Series:
    """用乘性迭代求等风险贡献权重，并施加单资产上下限。"""
    cov = covariance.to_numpy(dtype=float)
    if cov.ndim != 2 or cov.shape[0] != cov.shape[1] or cov.shape[0] < 2:
        raise ValueError("协方差矩阵维度无效")
    if not np.isfinite(cov).all():
        raise ValueError("协方差矩阵含非有限值")

    n = cov.shape[0]
    cov = cov + np.eye(n) * 1e-10
    weights = np.repeat(1.0 / n, n)
    target = 1.0 / n

    for _ in range(iterations):
        variance = float(weights @ cov @ weights)
        if variance <= 0:
            raise ValueError("组合方差必须为正")
        risk_fraction = weights * (cov @ weights) / variance
        risk_fraction = np.maximum(risk_fraction, 1e-8)
        weights *= np.sqrt(target / risk_fraction)
        weights = _normalize_with_bounds(weights, min_weight, max_weight)

    return pd.Series(weights, index=covariance.columns, name="weight")


def ewma_covariance(
    returns: pd.DataFrame,
    lam: float = 0.94,
    min_periods: int = 60,
) -> pd.DataFrame:
    """用 RiskMetrics EWMA 估计协方差，近期观测权重更高但保留长窗口样本。

    `lam=0.94` 的半衰期约 11 个交易日；配合月度再平衡与换手上限，既让权重
    跟随波动变化，又不会因单个尖峰把组合大幅换仓。输入应是 T-1 及以前的收益，
    调用方 `_run_strategy` 已保证这一点。
    """
    if not 0 < lam < 1:
        raise ValueError("EWMA 衰减系数必须在 (0, 1) 内")
    if returns.ndim != 2 or returns.shape[1] < 2:
        raise ValueError("协方差估计至少需要两列收益")
    values = returns.to_numpy(dtype=float)
    if len(values) < min_periods:
        raise ValueError("EWMA 估计窗口不足")
    if not np.isfinite(values).all():
        raise ValueError("收益序列含非有限值")

    cov = np.outer(values[0], values[0])
    for row in values[1:]:
        cov = lam * cov + (1.0 - lam) * np.outer(row, row)
    return pd.DataFrame(cov, index=returns.columns, columns=returns.columns)


def risk_contributions(weights: pd.Series, covariance: pd.DataFrame) -> pd.Series:
    """返回各资产占组合总波动风险的比例。"""
    w = weights.to_numpy(dtype=float)
    cov = covariance.loc[weights.index, weights.index].to_numpy(dtype=float)
    variance = float(w @ cov @ w)
    if variance <= 0:
        raise ValueError("组合方差必须为正")
    result = w * (cov @ w) / variance
    return pd.Series(result, index=weights.index, name="risk_contribution")


def _run_strategy(
    returns: pd.DataFrame,
    weight_func,
    lookback: int,
    cost_bps: float,
    max_turnover: float | None = None,
) -> dict:
    """T 日权重仅使用 T-1 及以前收益；再平衡后权重随市场自然漂移。

    `max_turnover` 是单次再平衡的单向换手上限（0.5×L1 距离）。目标权重变化
    过大时按线性插值部分调整，避免 EWMA 对近期波动的敏感性直接变成交易量。
    """
    weights = None
    daily_returns = []
    costs = []
    rebalance_count = 0
    current_period = None

    for i in range(lookback, len(returns)):
        date = returns.index[i]
        row = returns.iloc[i]
        period = date.to_period("M")
        should_rebalance = weights is None or period != current_period
        cost = 0.0

        if should_rebalance:
            history = returns.iloc[i - lookback:i]
            new_weights = weight_func(history)
            new_weights = new_weights.reindex(returns.columns).fillna(0.0)
            if weights is not None and max_turnover is not None:
                delta = new_weights - weights
                turnover = float(delta.abs().sum() / 2.0)
                if turnover > max_turnover and turnover > 0:
                    scale = max_turnover / turnover
                    new_weights = weights + delta * scale
                    new_weights = new_weights / new_weights.sum()
            if weights is not None:
                cost = float((new_weights - weights).abs().sum() * cost_bps / 10000)
            weights = new_weights
            current_period = period
            rebalance_count += 1

        gross_return = float((weights * row).sum())
        daily_returns.append(gross_return - cost)
        costs.append(cost)

        # 成本从现金口径扣除；资产相对权重按当日毛收益漂移。
        denom = 1.0 + gross_return
        if denom > 0:
            weights = weights * (1.0 + row) / denom
            weights /= weights.sum()

    index = returns.index[lookback:]
    strategy_returns = pd.Series(daily_returns, index=index, name="return")
    nav = pd.concat([
        pd.Series([1.0], index=[returns.index[lookback - 1]]),
        (1.0 + strategy_returns).cumprod(),
    ])
    nav = nav[~nav.index.duplicated(keep="last")]
    return {
        "returns": strategy_returns,
        "nav": nav,
        "costs": pd.Series(costs, index=index),
        "rebalance_count": rebalance_count,
    }


def performance_metrics(returns: pd.Series) -> dict:
    """收益和风险指标均使用小数口径；Sharpe 的无风险利率假设为 0。"""
    clean = returns.dropna()
    if len(clean) < 2:
        raise ValueError("收益序列过短")
    nav = (1.0 + clean).cumprod()
    years = len(clean) / TRADING_DAYS
    annual_return = float(nav.iloc[-1] ** (1.0 / years) - 1.0)
    # 常数收益的样本标准差只有浮点噪声（~1e-18），直接进分母会算出 1e16 量级的
    # 假夏普。近零一律归零，夏普按「不定义」返回 None。
    std = float(clean.std(ddof=1))
    if std < 1e-12:
        std = 0.0
    volatility = float(std * math.sqrt(TRADING_DAYS))
    sharpe = float(clean.mean() / std * math.sqrt(TRADING_DAYS)) if std > 0 else None
    drawdown = nav / nav.cummax() - 1.0
    return {
        "total_return": float(nav.iloc[-1] - 1.0),
        "annual_return": annual_return,
        "volatility": volatility,
        "sharpe": sharpe,
        "max_drawdown": float(drawdown.min()),
    }


def run_backtest(
    prices: pd.DataFrame,
    lookback: int = 120,
    years: int = 5,
    cost_bps: float = 5.0,
    ewm_lambda: float = 0.94,
    max_turnover: float = 0.15,
) -> dict:
    """执行 EWMA 风险平价策略与 60/40 基准的同口径回测。"""
    if lookback < 60:
        raise ValueError("EWMA 风险平价的滚动窗口不应小于 60 个交易日")
    if not 0 < max_turnover <= 1:
        raise ValueError("单次再平衡换手上限必须在 (0, 1] 内")
    returns = prices.pct_change(fill_method=None).dropna()
    required = lookback + 60
    if len(returns) < required:
        raise ValueError("有效收益样本不足")
    returns = returns.tail(min(len(returns), lookback + TRADING_DAYS * years))

    def rp_func(history: pd.DataFrame) -> pd.Series:
        return risk_parity_weights(ewma_covariance(history, lam=ewm_lambda))

    benchmark_weights = pd.Series(
        {"equity": 0.60, "bond": 0.40, "gold": 0.0}
    ).reindex(returns.columns).fillna(0.0)

    strategy = _run_strategy(returns, rp_func, lookback, cost_bps,
                             max_turnover=max_turnover)
    benchmark = _run_strategy(returns, lambda _: benchmark_weights, lookback, cost_bps)
    latest_cov = ewma_covariance(returns.iloc[-lookback:], lam=ewm_lambda)
    current_weights = rp_func(returns.iloc[-lookback:])
    current_risk = risk_contributions(current_weights, latest_cov)

    strategy_drawdown = strategy["nav"] / strategy["nav"].cummax() - 1.0
    benchmark_drawdown = benchmark["nav"] / benchmark["nav"].cummax() - 1.0

    return {
        "strategy": strategy,
        "benchmark": benchmark,
        "metrics": {
            "strategy": performance_metrics(strategy["returns"]),
            "benchmark": performance_metrics(benchmark["returns"]),
        },
        "current_weights": current_weights,
        "current_risk": current_risk,
        "drawdown": pd.DataFrame({
            "strategy": strategy_drawdown,
            "benchmark": benchmark_drawdown,
        }),
        "start_date": strategy["returns"].index[0],
        "end_date": strategy["returns"].index[-1],
        "observations": len(strategy["returns"]),
        "lookback": lookback,
        "cost_bps": cost_bps,
        "ewm_lambda": ewm_lambda,
        "max_turnover": max_turnover,
    }
