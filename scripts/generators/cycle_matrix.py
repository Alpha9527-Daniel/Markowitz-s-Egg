"""
周期矩阵分析：货币-信用周期 / 普林格周期 / 宏观因子周期

基于已采集的宏观指标（PMI/PPI/M2/工业增加值等），
实现周期划分 + 四类资产（现金/权益/固收/商品）区间收益统计。

这是「马科维兹的鸡蛋」分析框架的核心模块。
"""
import json
from pathlib import Path

import pandas as pd
import numpy as np


# ============ 周期划分逻辑 ============

STAGE_NAMES = {
    1: "萧条期", 2: "复苏前期", 3: "复苏后期",
    4: "过热期", 5: "滞胀期", 6: "衰退期",
}

# (先行, 同步, 滞后) → 阶段号
STAGE_MAP = {
    ("↑", "↓", "↓"): 1,
    ("↑", "↑", "↓"): 2,
    ("↑", "↑", "↑"): 3,
    ("↓", "↑", "↑"): 4,
    ("↓", "↓", "↑"): 5,
    ("↓", "↓", "↓"): 6,
}


def _confirm_stage(raw: list, confirm: int = 2) -> list:
    """阶段确认：新阶段需连续 confirm 个月出现才生效，抑制贴边抖动

    组合落在框架外（如 先行↑/同步↓/滞后↑）时沿用上一阶段，不当成新阶段。
    """
    out: list = []
    current = None
    pending = None
    count = 0
    for value in raw:
        if value is None or pd.isna(value):
            out.append(current)
            continue
        if current is None:
            current = int(value)
            out.append(current)
            continue
        if int(value) == current:
            pending, count = None, 0
            out.append(current)
            continue
        if pending == int(value):
            count += 1
        else:
            pending, count = int(value), 1
        if count >= confirm:
            current, pending, count = int(value), None, 0
        out.append(current)
    return out


def judge_pringle(pmi_series: pd.Series, ppi_series: pd.Series,
                  m1_series: pd.Series = None, confirm: int = 2) -> pd.DataFrame:
    """
    普林格六阶段划分（先行/同步/滞后三指标）

    先行指标：M1（或 M2）方向；无 M1 时用 PMI 3 个月均线方向
    同步指标：PMI 相对荣枯线
    滞后指标：PPI 3 个月均线方向

    六阶段：
      1 萧条   ↑ ↓ ↓   债券牛，股市企稳
      2 复苏前 ↑ ↑ ↓   股债双牛
      3 复苏后 ↑ ↑ ↑   股商双牛
      4 过热   ↓ ↑ ↑   商品最优
      5 滞胀   ↓ ↓ ↑   现金为王
      6 衰退   ↓ ↓ ↓   债券最优
    """
    # 对齐时间
    df = pd.DataFrame({
        "pmi": pmi_series,
        "ppi": ppi_series,
    })
    if m1_series is not None:
        df["m1"] = m1_series

    df = df.dropna(subset=["pmi", "ppi"]).sort_index()
    if df.empty:
        return pd.DataFrame()

    # 计算方向（先行/同步/滞后）
    df["同步"] = np.where(df["pmi"] >= 50, "↑", "↓")
    df["ppi_ma3"] = df["ppi"].rolling(3).mean()
    df["滞后"] = np.where(df["ppi_ma3"] > df["ppi_ma3"].shift(3), "↑", "↓")
    # 先行同样用 3 个月均线，避免单月 PMI 零点几个点的波动直接翻转方向
    df["pmi_ma3"] = df["pmi"].rolling(3).mean()
    if "m1" in df.columns:
        df["m1_ma3"] = df["m1"].rolling(3).mean()
        df["先行"] = np.where(df["m1_ma3"] > df["m1_ma3"].shift(3), "↑", "↓")
    else:
        df["先行"] = np.where(df["pmi_ma3"] > df["pmi_ma3"].shift(3), "↑", "↓")

    # 六阶段映射：只接受框架内的 6 种组合
    raw_stage = [
        STAGE_MAP.get((x, y, z))
        for x, y, z in zip(df["先行"], df["同步"], df["滞后"])
    ]
    df["组合有效"] = [s is not None for s in raw_stage]
    df["原始阶段号"] = raw_stage

    # 无效组合沿用上一阶段；再做确认期平滑
    carried = pd.Series(raw_stage, index=df.index, dtype="float")
    carried = carried.ffill()
    confirmed = _confirm_stage(carried.tolist(), confirm=confirm)

    df["阶段号"] = pd.Series(confirmed, index=df.index).ffill().fillna(
        pd.Series(carried).bfill()).astype(int)
    df["阶段名"] = df["阶段号"].map(STAGE_NAMES)


    # 识别阶段切换点
    df["阶段切换"] = df["阶段号"].diff().fillna(1).ne(0)
    return df


def judge_money_credit(m2_series: pd.Series, credit_series: pd.Series) -> pd.DataFrame:
    """
    货币-信用周期四象限：
      货币松紧：M2 增速方向（或用政策利率，这里简化为 M2 方向）
      信用松紧：信贷/社融增速方向
    """
    df = pd.DataFrame({"m2": m2_series, "credit": credit_series}).dropna()
    if df.empty:
        return pd.DataFrame()

    df["货币"] = np.where(df["m2"] > df["m2"].shift(6), "宽", "紧")
    df["信用"] = np.where(df["credit"] > df["credit"].shift(6), "宽", "紧")
    df["象限"] = df["货币"] + df["信用"]
    df["阶段切换"] = df["象限"].ne(df["象限"].shift()).fillna(True)
    return df


# ============ 资产区间收益统计 ============

ASSET_PHASE_SUGGESTION = {
    1: {"name": "萧条期", "best": "债券", "logic": "债券牛市，股市企稳反弹"},
    2: {"name": "复苏前期", "best": "股票", "logic": "股债双牛，商品仍弱"},
    3: {"name": "复苏后期", "best": "股票/商品", "logic": "股商双牛，债券转熊"},
    4: {"name": "过热期", "best": "商品", "logic": "商品最优，股票分化"},
    5: {"name": "滞胀期", "best": "现金", "logic": "现金为王，商品见顶"},
    6: {"name": "衰退期", "best": "债券", "logic": "债券最优，权益承压"},
}


def compute_asset_returns(asset_dfs: dict, stage_df: pd.DataFrame) -> dict:
    """
    计算每个周期阶段内四类资产的累计收益、年化收益、年化波动、夏普。

    asset_dfs: {"现金": df, "权益": df, "固收": df, "商品": df}
               每个 df 有 日期 和 收盘/净值 列
    """
    result = {}
    for stage_no in sorted(stage_df["阶段号"].dropna().unique()):
        stage_mask = stage_df["阶段号"] == stage_no
        stage_dates = stage_df[stage_mask].index
        if len(stage_dates) < 2:
            continue
        start, end = stage_dates[0], stage_dates[-1]

        stage_name = ASSET_PHASE_SUGGESTION.get(int(stage_no), {}).get("name", f"阶段{stage_no}")
        row = {"阶段": stage_name, "阶段号": int(stage_no), "起始": str(start)[:7], "结束": str(end)[:7]}
        for asset_name, adf in asset_dfs.items():
            seg = adf[(adf["日期"] >= start) & (adf["日期"] <= end)]
            if len(seg) < 2:
                row[asset_name + "_累计"] = None
                row[asset_name + "_年化"] = None
                row[asset_name + "_夏普"] = None
                continue
            rets = seg["收盘"].pct_change().dropna()
            cum = (1 + rets).prod() - 1
            ann = (1 + cum) ** (252 / max(len(rets), 1)) - 1
            vol = rets.std() * np.sqrt(252)
            sharpe = (ann - 0.02) / vol if vol > 0 else None
            row[asset_name + "_累计"] = round(cum * 100, 2)
            row[asset_name + "_年化"] = round(ann * 100, 2) if ann is not None else None
            row[asset_name + "_夏普"] = round(sharpe, 2) if sharpe is not None else None
        result[int(stage_no)] = row
    return result


if __name__ == "__main__":
    # 简单自测：用模拟数据验证周期划分逻辑
    np.random.seed(0)
    n = 120
    dates = pd.date_range("2016-01-01", periods=n, freq="MS")
    pmi = pd.Series(np.random.uniform(48, 53, n), index=dates)
    ppi = pd.Series(np.cumsum(np.random.normal(0, 0.3, n)), index=dates)
    stage = judge_pringle(pmi, ppi)
    print("普林格六阶段划分结果（最近10期）:")
    print(stage[["同步", "滞后", "先行", "阶段号", "阶段名"]].tail(10).to_string())
    print("\n阶段切换次数:", stage["阶段切换"].sum())
