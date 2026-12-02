"""政策利率阶跃序列：7 天逆回购操作利率，以及 2026-11 起的隔夜品种。

为什么是一张手写表：人民银行公开市场业务公告没有可批量回溯的接口
（chinamoney 的 OMO 接口要逆向参数、且随时可能改版），而 7 天逆回购利率
一年只动几次——按公告的调整生效日拼成阶跃序列，比逐篇抓几千条公告稳得多。

维护方式：央行调整 7 天逆回购利率时，在 POLICY_7D_STEPS 末尾追加一行
（生效日, 利率）。只在末尾加，别插中间——中间插入会让区间切片看起来
像自洽的，实际上很容易和已有行冲突。改完跑 `--policy` 重出走廊图。

口径变化（写进页面图注，读者要能自己核对）：
  · 2016–2026.10 是 7 天期逆回购操作利率，2024-07 起被明确为唯一主政策利率；
  · 2026-11 起公开市场操作改为隔夜品种，图中在该月切换到隔夜利率（取自
    policy-rates.json 的 omo_1d），所以这条线在切换点是断口径的，不能当作
    「降息 15bp」来读——这也是图上把切换之后的线段单独标出来的原因。
"""
from __future__ import annotations

from typing import Iterable, Optional, Sequence, Tuple

import pandas as pd

# (生效日, 7 天逆回购操作利率 %)——按人民银行公开市场业务公告整理
POLICY_7D_STEPS: Sequence[Tuple[str, float]] = (
    ("2015-10-27", 2.25),
    ("2017-02-03", 2.35),
    ("2017-03-16", 2.45),
    ("2017-12-14", 2.50),
    ("2018-03-22", 2.55),
    ("2019-11-18", 2.50),
    ("2020-02-03", 2.40),
    ("2020-03-30", 2.20),
    ("2022-01-17", 2.10),
    ("2022-08-15", 2.00),
    ("2023-06-13", 1.90),
    ("2023-08-15", 1.80),
    ("2024-07-22", 1.70),
    ("2024-09-27", 1.50),
    ("2025-05-08", 1.40),
)

# 公开市场操作改为隔夜品种的时点。央行从 2026-11 起只做 1D 逆回购，
# 7 天品种停做——不是降息，是期限换了，图上用竖线标出来。
OVERNIGHT_FROM = "2026-11-01"


def step_series(
    index: Iterable,
    overnight_rate: Optional[float] = None,
    overnight_from: str = OVERNIGHT_FROM,
) -> pd.Series:
    """把调整表铺成按日期的阶跃序列；overnight_rate 给定时，切换日之后改用它。"""
    idx = pd.DatetimeIndex(pd.to_datetime(list(index)))
    out = pd.Series(index=idx, dtype="float64")
    for day, rate in POLICY_7D_STEPS:
        out[idx >= pd.Timestamp(day)] = float(rate)
    if overnight_rate is not None:
        out[idx >= pd.Timestamp(overnight_from)] = float(overnight_rate)
    return out


def last_7d_step(before: Optional[str] = None) -> Tuple[str, float]:
    """切换日之前最后一次 7 天操作利率，给图注用。"""
    steps = list(POLICY_7D_STEPS)
    if before:
        steps = [s for s in steps if s[0] <= before] or steps
    return steps[-1]
