"""Black-Litterman 配置器：风险平价先验 + 用户观点 → 后验权重。

这套算法是页面的全部逻辑，前端 JavaScript 只是同一套算式的镜像；
两侧必须给出同一个结果，所以「观点强度全为 0 时必须还原风险平价」写成测试。

口径（页面脚注同步展示，避免方法论与图示两张皮）：

- 资产：沪深300ETF(510300) / 科创50ETF(588000) / 5年国债ETF(511010) / 黄金ETF(518880)
- 协方差：近 500 个交易日日收益，EWMA λ=0.99，年化 ×252
- 先验：4 资产风险平价（等风险贡献），单资产约束 5%–70%
- 隐含收益：Π = δ·Σ·w_rp（δ=2.5），风险平价的权重反过来就是市场出清收益
- 观点：一行是「某类资产相对先验组合」，权益内部再加一行「沪深300 − 科创50」；
  Q = P·Π + tilt·σ_view，tilt 以 σ 为单位。tilt=0 表示没有信息（不是"看平"），
  后验必须精确回到先验——这是整套东西可解释的前提。
- 不确定度：Ω = τ·diag(PΣPᵀ)，τ=0.05
- 后验：μ = Π + ΣPᵀ(PΣPᵀ+Ω)⁻¹(Q−PΠ)
- 权重：max wᵀμ − δ/2·wᵀΣw − κ/2·‖w−w_rp‖²，s.t. Σw=1，lo ≤ w ≤ hi
  （不加杠杆、不做空）。κ 是「偏离先验的惩罚」：不加它，协方差估计误差会被
  优化器放大，0.25σ 的观点就能把权重推到角点；κ=1.5 时 1σ 观点约动 4–5 个百分点。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from utils.json_io import write_json
except ImportError:  # pragma: no cover
    from scripts.utils.json_io import write_json


ASSET_ORDER = ["equity", "growth", "bond", "gold"]

CLASSES = [
    {"key": "equity", "label": "权益", "members": ["equity", "growth"]},
    {"key": "bond", "label": "固收", "members": ["bond"]},
    {"key": "commodity", "label": "商品", "members": ["gold"]},
]

PAIR = {"label": "沪深300 vs 科创50", "long": "equity", "short": "growth"}

DEFAULTS = {
    "window": 500,
    "lam": 0.99,
    "annualize": 252,
    "lo": 0.05,
    "hi": 0.70,
    "delta": 2.5,
    "tau": 0.05,
    "cap": 0.105,
    "kappa": 1.5,
}


def ewma_cov(returns: pd.DataFrame, lam: float = 0.99, window: int = 500,
             annualize: int = 252) -> np.ndarray:
    """EWMA 加权协方差（年化）。窗口只取最近 window 行，权重按 λ 指数衰减。"""
    r = returns.iloc[-window:].to_numpy(dtype=float)
    if len(r) < 60:
        raise ValueError(f"有效样本仅 {len(r)} 天，无法估计协方差")
    demeaned = r - r.mean(axis=0, keepdims=True)
    decay = lam ** np.arange(len(r) - 1, -1, -1)
    decay = decay / decay.sum()
    cov = (demeaned * decay[:, None]).T @ demeaned
    # 有偏权重下的一致性修正：加权协方差的期望是 (1-Σw²)σ²
    cov = cov / max(1.0 - float((decay ** 2).sum()), 1e-12)
    return cov * annualize


def risk_parity(cov: np.ndarray, lo: float = 0.05, hi: float = 0.70,
                iters: int = 4000, tol: float = 1e-12) -> np.ndarray:
    """等风险贡献权重：每项资产对组合风险的贡献相等，带上下界。

    乘性更新 w ∝ w·sqrt(target/rc)，再投影回 {Σw=1, lo≤w≤hi}；
    边界把某些资产钉住时，剩余权重在自由资产间重新分摊。
    """
    n = cov.shape[0]
    if lo * n > 1 or hi * n < 1:
        raise ValueError("权重上下界与资产数量不相容")
    w = np.full(n, 1.0 / n)
    for _ in range(iters):
        rc = w * (cov @ w)
        total = rc.sum()
        if total <= 0:
            break
        target = total / n
        w = w * np.sqrt(target / np.maximum(rc, 1e-18))
        w = _project(w, lo, hi)
        if np.max(np.abs(rc / total - 1.0 / n)) < tol:
            break
    return _project(w, lo, hi)


def _project(v: np.ndarray, lo: float, hi: float, iters: int = 100) -> np.ndarray:
    """投影到 {Σx=1, lo≤x≤hi}：对 clip(v-c) 求 c，使和为 1（二分）。"""
    a, b = v.min() - 2.0, v.max() + 2.0
    for _ in range(iters):
        c = 0.5 * (a + b)
        if np.clip(v - c, lo, hi).sum() > 1.0:
            a = c
        else:
            b = c
    x = np.clip(v - 0.5 * (a + b), lo, hi)
    return x / x.sum()


def clip_returns(returns: pd.DataFrame, cap: float = 0.105) -> tuple[pd.DataFrame, int]:
    """单日收益按涨跌幅上限截尾。

    A 股 ETF 单日涨跌幅上限 10%，超出多半是复权/拆分口径错位（例如 588000 在
    2026-11-27 出现 +17.4% 的跳空）。这类点会把波动与相关性一起抬起来，
    截尾比直接删行更稳，数量写进 payload 供页面脚注说明。
    """
    clipped = (returns.abs() > cap).to_numpy().sum()
    return returns.clip(lower=-cap, upper=cap), int(clipped)


def implied_returns(cov: np.ndarray, weights: np.ndarray, delta: float = 2.5) -> np.ndarray:
    """反推隐含均衡收益：风险平价的权重意味着市场对各类资产的定价。"""
    return delta * (cov @ weights)


def views_matrix(w_rp: np.ndarray, classes: list[dict] | None = None,
                 pair: dict | None = None) -> tuple[np.ndarray, list[str], list[str]]:
    """构造 P 矩阵：每行一个观点，扣掉先验权重后即「相对组合的超额」。"""
    classes = CLASSES if classes is None else classes
    pair = PAIR if pair is None else pair
    idx = {k: i for i, k in enumerate(ASSET_ORDER)}
    n = len(ASSET_ORDER)
    rows, keys, labels = [], [], []

    for cls in classes:
        members = [idx[m] for m in cls["members"] if m in idx]
        if not members:
            continue
        c = np.zeros(n)
        sub = w_rp[members]
        c[members] = sub / sub.sum() if sub.sum() > 0 else 1.0 / len(members)
        rows.append(c - w_rp)
        keys.append(cls["key"])
        labels.append(cls["label"])

    if pair:
        row = np.zeros(n)
        row[idx[pair["long"]]] = 1.0
        row[idx[pair["short"]]] = -1.0
        rows.append(row)
        keys.append("pair")
        labels.append(pair["label"])

    return np.array(rows), keys, labels


def view_uncertainty(cov: np.ndarray, P: np.ndarray, tau: float = 0.05) -> np.ndarray:
    return np.diag(tau * np.diag(P @ cov @ P.T))


def posterior_returns(pi: np.ndarray, cov: np.ndarray, P: np.ndarray, Q: np.ndarray,
                      tau: float = 0.05) -> np.ndarray:
    """Black-Litterman 后验：先验 + 观点带来的修正项。"""
    omega = view_uncertainty(cov, P, tau)
    A = P @ cov @ P.T + omega
    adj = cov @ P.T @ np.linalg.solve(A, Q - P @ pi)
    return pi + adj


def optimize_weights(mu: np.ndarray, cov: np.ndarray, delta: float = 2.5,
                     lo: float = 0.05, hi: float = 0.70, prior: np.ndarray | None = None,
                     kappa: float = 1.5, iters: int = 8000) -> np.ndarray:
    """带上下界的均值-方差最优权重（投影梯度上升）。

    末项 −κ/2·‖w−prior‖² 是偏离惩罚：没有它，债券波动只有 0.8%，
    优化器会把任何一点收益差放大成角点解（要么 5% 要么 70%），滑块就没法用。
    μ=Π 且 views 为空时，w=prior 处梯度恒为 0，解仍是风险平价。
    """
    n = len(mu)
    w = np.array(prior, dtype=float) if prior is not None else np.full(n, 1.0 / n)
    lipschitz = delta * float(np.linalg.eigvalsh(cov).max()) + kappa
    step = 1.0 / max(lipschitz, 1e-12)
    for _ in range(iters):
        grad = mu - delta * (cov @ w)
        if prior is not None:
            grad = grad - kappa * (w - prior)
        nxt = _project(w + step * grad, lo, hi)
        if np.max(np.abs(nxt - w)) < 1e-14:
            return nxt
        w = nxt
    return w


def solve_views(cfg: dict, tilts: list[float]) -> dict:
    """给定配置（cov/pi/w_rp）与观点强度，返回后验权重与诊断量。

    前后端共用同一接口，tilts 顺序与 cfg["views"] 一致。
    """
    cov = np.array(cfg["cov"], dtype=float)
    pi = np.array(cfg["pi"], dtype=float)
    w_rp = np.array(cfg["weight_rp"], dtype=float)
    lo = cfg["constraints"]["lo"]
    hi = cfg["constraints"]["hi"]
    delta = cfg["constraints"]["delta"]
    tau = cfg["constraints"]["tau"]
    kappa = cfg["constraints"].get("kappa", 1.5)

    if max(abs(float(t)) for t in tilts) < 1e-12:
        vol0 = float(np.sqrt(max(w_rp @ cov @ w_rp, 0.0)))
        return {"weights": w_rp, "mu": pi, "vol": vol0, "ret": float(w_rp @ pi),
                "Q": np.array(cfg["P"], dtype=float) @ pi,
                "sigma_view": np.sqrt(np.maximum(np.diag(np.array(cfg["P"], dtype=float) @ cov @ np.array(cfg["P"], dtype=float).T), 0.0))}

    P = np.array(cfg["P"], dtype=float)
    sigma_view = np.sqrt(np.maximum(np.diag(P @ cov @ P.T), 0.0))
    q_base = P @ pi
    Q = q_base + np.array(tilts, dtype=float) * sigma_view
    mu = posterior_returns(pi, cov, P, Q, tau)
    w = optimize_weights(mu, cov, delta, lo, hi, prior=w_rp, kappa=kappa)
    vol = float(np.sqrt(max(w @ cov @ w, 0.0)))
    return {
        "weights": w,
        "mu": mu,
        "vol": vol,
        "ret": float(w @ mu),
        "Q": Q,
        "sigma_view": sigma_view,
    }


def build(prices: pd.DataFrame, sources: list[dict], window: int = 500,
          lam: float = 0.99, updated: str | None = None) -> dict:
    """由四资产价格面板生成页面所需的全部静态参数。"""
    assets = [c for c in ASSET_ORDER if c in prices.columns]
    if len(assets) < 4:
        raise ValueError(f"资产不足：{assets}")
    returns = prices[assets].pct_change().dropna()
    returns, clipped = clip_returns(returns, DEFAULTS["cap"])
    cov = ewma_cov(returns, lam=lam, window=window)
    w_rp = risk_parity(cov, DEFAULTS["lo"], DEFAULTS["hi"])
    pi = implied_returns(cov, w_rp, DEFAULTS["delta"])
    P, keys, labels = views_matrix(w_rp)

    vol = np.sqrt(np.diag(cov))
    corr = cov / np.outer(vol, vol)
    meta = {s["key"]: s for s in sources}

    order = ASSET_ORDER
    payload = {
        "status": "ok",
        "as_of": prices.index.max().strftime("%Y-%m-%d"),
        "updated": updated or datetime.now().strftime("%Y-%m-%d"),
        "window": {
            "days": int(min(window, len(returns))),
            "observations": int(len(returns)),
            "lam": lam,
            "annualize": DEFAULTS["annualize"],
            "basis": "近 500 个交易日日收益 · EWMA λ=0.99 · 年化 ×252",
        },
        "constraints": {k: DEFAULTS[k] for k in ("lo", "hi", "delta", "tau", "kappa")},
        "hygiene": {
            "cap": DEFAULTS["cap"],
            "clipped": clipped,
            "note": ("单日收益超过 ±10.5% 的按上限截尾：ETF 涨跌幅限制 10%，"
                     f"超出视为复权口径异常，本次截尾 {clipped} 个点。"),
        },
        "assets": [
            {
                "key": k,
                "name": meta.get(k, {}).get("name", k),
                "code": meta.get(k, {}).get("symbol", ""),
                "asset_class": meta.get(k, {}).get("asset_class", ""),
                "color": meta.get(k, {}).get("color", "#a9a190"),
                "vol": round(float(vol[i]), 6),
                "weight_rp": round(float(w_rp[i]), 10),
                "pi": round(float(pi[i]), 10),
                "last_close": round(float(prices[k].iloc[-1]), 4),
                "last_date": prices[k].dropna().index.max().strftime("%Y-%m-%d"),
            }
            for i, k in enumerate(order)
        ],
        "order": order,
        "weight_rp": [round(float(x), 10) for x in w_rp],
        "pi": [round(float(x), 10) for x in pi],
        "cov": [[round(float(x), 12) for x in row] for row in cov],
        "corr": [[round(float(x), 4) for x in row] for row in corr],
        "P": [[round(float(x), 10) for x in row] for row in P],
        "views": [
            {"key": keys[i], "label": labels[i]}
            for i in range(len(labels))
        ],
        "classes": CLASSES,
        "pair": PAIR,
        "sources": sources,
        "note": (
            "观点强度以 σ 为单位：0 表示没有观点，后验等于风险平价先验；"
            "±1 表示认为该观点能实现约 1 个标准差。权重不加杠杆、不做空，单资产 5%–70%。"
        ),
    }
    return payload


def write_outputs(payload: dict, data_dir: Path, web_path: Path) -> list[Path]:
    """写站点数据（data/）与前端 fetch 的副本（static/，Hugo 不发布 data/）。"""
    paths = [data_dir / "bl-config.json", web_path]
    for p in paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json(p, payload)
    return paths
