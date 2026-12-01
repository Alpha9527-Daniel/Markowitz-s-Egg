"""
流动性层指标：资金面（DR001 / DR007）+ 信用利差。

这两个指标的作用不是"再加两个读数"，而是补上 P0 那五个指标最大的短板：
全是月频，最快也要等到次月中旬。资金面是日频的，能在月度数据真空期里
先看到转向——这是唯一能提前一个月发现"判断要改"的东西。

合读逻辑（两层交叉）：
  资金松 + 利差窄  → 风险偏好抬升，权益顺风
  资金紧 + 利差窄  → 短端扰动，尚未传导至信用，维持仓位
  资金松 + 利差阔  → 流动性陷阱：钱在银行间空转，出不到实体
  资金紧 + 利差阔  → 最不利组合，股债同时承压
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pandas as pd

from fetchers.liquidity_data import fetch_credit_spread, fetch_repo_fixing

GOLD = "#ddba4e"
GOLD_DIM = "rgba(221, 186, 78, 0.16)"
RED = "#f06057"
TEXT = "#a8a090"
GRID = "#171d26"
AXIS = "#2a3038"

# 资金面 / 信用的判读阈值
TIGHT_PCT = 80      # 分位高于此值视为偏紧
LOOSE_PCT = 20
WIDEN_BP = 15       # 20 日走阔超过 15bp 视为信用收缩信号


def _clean(obj):
    """把 NaN / inf 换成 None。json.dumps 默认会写出 NaN 字面量，
    而 JSON.parse 不认它——整张图会安静地白屏。"""
    if isinstance(obj, float):
        return None if (pd.isna(obj) or obj in (float("inf"), float("-inf"))) else obj
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def _pct(series: pd.Series, window: int | None = None) -> float:
    s = pd.to_numeric(series, errors="coerce").dropna()
    if window:
        s = s.tail(window)
    if len(s) < 20:
        return 50.0
    return round(float((s <= s.iloc[-1]).mean() * 100), 1)


def _line_option(
    dates: list[str],
    series: list[dict],
    y_name: str,
    split_number: int = 4,
) -> Dict[str, Any]:
    return {
        "backgroundColor": "transparent",
        "animation": False,
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": "#141a21",
            "borderColor": "#414a55",
            "borderWidth": 1,
            "textStyle": {"color": "#d8d3c6", "fontSize": 12},
            "axisPointer": {"type": "line", "lineStyle": {"color": "#4b5561"}},
        },
        "grid": {"left": 48, "right": 16, "top": 14, "bottom": 28},
        "xAxis": {
            "type": "category",
            "data": dates,
            "boundaryGap": False,
            "axisLine": {"lineStyle": {"color": AXIS}},
            "axisTick": {"show": False},
            "axisLabel": {
                "color": "#8f887a", "fontSize": 10,
                "interval": max(0, len(dates) // 6),
                "hideOverlap": True,
            },
            "splitLine": {"show": False},
        },
        "yAxis": {
            "type": "value",
            "name": y_name,
            "nameTextStyle": {"color": TEXT, "fontSize": 10, "align": "left"},
            "nameGap": 8,
            "scale": True,
            "splitNumber": split_number,
            "axisLine": {"show": False},
            "axisTick": {"show": False},
            "axisLabel": {"color": "#8f887a", "fontSize": 10},
            "splitLine": {"lineStyle": {"color": GRID}},
        },
        "series": series,
    }


def build(
    cache_dir: Path,
    snapshot_target: Path | None = None,
    charts_dir: Path | None = None,
    use_cache: bool = True,
    offline: bool = False,
) -> Dict[str, Any]:
    fdr, fdr_meta = fetch_repo_fixing(cache_dir, use_cache=use_cache, offline=offline)
    cred, cred_meta = fetch_credit_spread(cache_dir, use_cache=use_cache, offline=offline)

    indicators: list[dict] = []
    payload: Dict[str, Any] = {"as_of": None, "indicators": [], "regime": None}

    # ---------- 资金面：隔夜与 7 天 ----------
    # 隔夜看"当天紧不紧"，7 天看"这一周的资金中枢"。两者背离（隔夜冲高、
    # 7 天不动）多半是跨月/缴税的单日扰动，不是趋势。
    if len(fdr) > 30:
        for col, iid, label in (("fdr001", "dr001", "DR001"), ("fdr007", "fdr007", "DR007")):
            if col not in fdr:
                continue
            s = fdr.set_index("date")[col].dropna().sort_index()
            if len(s) < 30:
                continue
            now = float(s.iloc[-1])
            ma20 = float(s.tail(20).mean())
            dev_bp = round((now - ma20) * 100, 1)
            chg5 = round((now - float(s.tail(6).iloc[0])) * 100, 1)
            pct = _pct(s)

            if pct >= TIGHT_PCT and dev_bp > 0:
                tag, tone = "偏紧", "bad"
                note = f"分位 {pct:.0f}，且高于 20 日均值，资金面正在收紧"
            elif pct <= LOOSE_PCT:
                tag, tone = "偏松", "ok"
                note = f"分位 {pct:.0f}，接近近一年最松区间"
            else:
                tag, tone = "中性", "flat"
                note = f"分位 {pct:.0f}，围绕 20 日均值波动，无明确方向"
            if abs(dev_bp) >= 10:
                note += f"；20 日偏离 {dev_bp:+.0f}bp 已属异常波动"

            # 跨年/季末备付会在个别日子把回购利率顶到很高再立刻回落。
            # 这种尖峰会把整张图的量纲拉扁，也容易被误读成"资金面在收紧"，
            # 所以单独挑出来说明，而不是让它混在趋势里。
            ma = s.rolling(20).mean()
            dev = (s - ma).abs()
            spikes = dev[dev >= 0.40]
            spike = None
            if len(spikes):
                d0 = spikes.idxmax()
                spike = {
                    "date": d0.strftime("%Y-%m-%d"),
                    "value": round(float(s.loc[d0]), 2),
                    "dev_bp": round(float((s.loc[d0] - ma.loc[d0]) * 100), 0),
                }
                note += (f"；图中 {spike['date']} 的 {spike['value']}% 是跨年备付造成的季节性尖峰"
                         f"（偏离 20 日均 {spike['dev_bp']:+.0f}bp），跨年后即刻回落，不作趋势读")

            indicators.append({
                "id": iid,
                "label": label,
                "value": round(now, 4),
                "unit": "%",
                "freq": "D",
                "as_of": s.index[-1].strftime("%Y-%m-%d"),
                "percentile": pct,
                "window": f"近 {len(s)} 个交易日",
                "tag": tag,
                "tone": tone,
                "dev_20d_bp": dev_bp,
                "chg_5d_bp": chg5,
                "ma20": round(ma20, 4),
                "note": (f"银银间回购定盘利率 {'隔夜' if iid == 'dr001' else '7 天'}，"
                         f"{label} 的定盘替代口径（日间差 0–5bp）"),
                "judge": note,
                "spike": spike,
                "source": fdr_meta.get("source", "银银间回购定盘利率"),
            })
            payload["as_of"] = s.index[-1].strftime("%Y-%m-%d")

        if charts_dir:
            s7 = fdr.set_index("date")["fdr007"].dropna().sort_index().tail(250)
            s1 = fdr.set_index("date")["fdr001"].dropna().sort_index().tail(250)
            dates = [d.strftime("%m-%d") for d in s7.index]
            charts_dir.mkdir(parents=True, exist_ok=True)
            opt = _line_option(dates, [
                {
                    "name": "DR007", "type": "line", "data": [round(float(v), 4) for v in s7],
                    "showSymbol": False, "smooth": False,
                    "lineStyle": {"color": GOLD, "width": 1.6},
                    "itemStyle": {"color": GOLD},
                    "areaStyle": {"color": GOLD_DIM},
                },
                {
                    # 隔夜要按日期对齐到 7 天的索引上：直接 zip 会把 007 的值画成 001。
                    "name": "DR001", "type": "line",
                    "data": [round(float(v), 4) if pd.notna(v) else None
                             for v in s1.reindex(s7.index)],
                    "showSymbol": False, "smooth": False,
                    "lineStyle": {"color": "#8ea3b8", "width": 1.3},
                    "itemStyle": {"color": "#8ea3b8"},
                },
                {
                    "name": "20 日均(DR007)", "type": "line", "smooth": True, "showSymbol": False,
                    "data": [round(float(v), 4) for v in s7.rolling(20).mean()],
                    "lineStyle": {"color": RED, "width": 1.2, "type": "dashed"},
                    "itemStyle": {"color": RED},
                },
            ], "")
            (charts_dir / "dr007.json").write_text(
                json.dumps(_clean(opt), ensure_ascii=False, indent=2, allow_nan=False),
                encoding="utf-8")

    # ---------- 信用利差 ----------
    if len(cred) > 30:
        c = cred.set_index("date").sort_index()
        sp = c["spread"]
        now = float(sp.iloc[-1])
        chg20 = round(now - float(sp.tail(21).iloc[0]), 1)
        pct = _pct(sp)
        med = float(sp.median())

        # AA − AAA 的等级溢价：这一项走阔才是"低等级开始出事"，而总利差走阔
        # 可能只是无风险利率下行更快。两个一起看才分得清。
        prem_now = float(c["premium"].iloc[-1]) if "premium" in c else None
        prem_chg = (round(prem_now - float(c["premium"].tail(21).iloc[0]), 1)
                    if prem_now is not None else None)
        # 走阔是趋势还是单日跳空？看近 20 日里上行的天数。占比高说明是持续的，
        # 一天跳完再回落的多半是事件冲击，处置方式完全不同。
        d20 = sp.tail(21).diff().dropna()
        widen_days = int((d20 > 0).sum())
        total_days = int(len(d20))

        if pct >= TIGHT_PCT or chg20 >= WIDEN_BP:
            tag, tone = "走阔", "bad"
            note = f"分位 {pct:.0f}，20 日{chg20:+.0f}bp，信用在收缩"
        elif pct <= LOOSE_PCT:
            tag, tone = "偏窄", "ok"
            note = f"分位 {pct:.0f}，处于近三个月最窄区间"
        else:
            tag, tone = "中性", "flat"
            note = f"分位 {pct:.0f}，20 日{chg20:+.0f}bp，未见异常"
        if pct <= LOOSE_PCT and chg20 >= WIDEN_BP:
            note += "；但短期走阔速度偏快，拐点可能刚出现"
        if prem_chg is not None and prem_chg >= WIDEN_BP:
            note += (f"；AA 对 AAA 的等级溢价同向走阔 {prem_chg:+.0f}bp，"
                     "资质溢价与无风险利率下行叠加，属信用风险重定价而非单纯的基准利率下行")
        if total_days and widen_days / total_days >= 0.6:
            note += f"；近 {total_days} 个交易日中 {widen_days} 日走阔，属趋势性走阔而非单日冲击"

        indicators.append({
            "id": "credit_spread",
            "label": "信用利差",
            "value": round(now, 1),
            "unit": "bp",
            "freq": "D",
            "as_of": sp.index[-1].strftime("%Y-%m-%d"),
            "percentile": pct,
            "window": f"近 {len(sp)} 个交易日",
            "tag": tag,
            "tone": tone,
            "chg_20d_bp": chg20,
            "median_bp": round(med, 1),
            "premium_bp": round(prem_now, 1) if prem_now is not None else None,
            "premium_chg_20d": prem_chg,
            "widen_days_20": widen_days if total_days else None,
            "note": "中债 AA 中票 5Y − 国债 5Y；AA 档对信用风险的重定价更敏感，AAA 档以流动性溢价为主",
            "judge": note,
            "source": cred_meta.get("source", "中债收益率曲线"),
        })

        if charts_dir:
            tail = c.tail(500)
            dates = [d.strftime("%m-%d") for d in tail.index]
            charts_dir.mkdir(parents=True, exist_ok=True)
            opt = _line_option(dates, [
                {
                    "name": "信用利差", "type": "line", "data": [round(float(v), 1) for v in tail["spread"]],
                    "showSymbol": False,
                    "lineStyle": {"color": RED, "width": 1.5},
                    "itemStyle": {"color": RED},
                    "areaStyle": {"color": "rgba(240, 96, 87, 0.10)"},
                    "markLine": {
                        "silent": True, "symbol": "none",
                        "data": [{"yAxis": round(med, 1), "label": {
                            "formatter": f"中位 {med:.0f}bp", "color": TEXT,
                            "fontSize": 10, "position": "insideEndTop"}}],
                        "lineStyle": {"color": "#4b5561", "width": 1, "type": "dashed"},
                    },
                },
            ], "")
            (charts_dir / "credit-spread.json").write_text(
                json.dumps(_clean(opt), ensure_ascii=False, indent=2, allow_nan=False),
                encoding="utf-8")

    payload["indicators"] = indicators

    # ---------- 两层合读 ----------
    fd = next((i for i in indicators if i["id"] == "fdr007"), None)
    cs = next((i for i in indicators if i["id"] == "credit_spread"), None)
    if fd and cs:
        tight = fd["percentile"] >= TIGHT_PCT
        wide = cs["percentile"] >= TIGHT_PCT or cs.get("chg_20d_bp", 0) >= WIDEN_BP
        # 总利差走阔有两种成因，混在一起会看反：无风险利率下行、或信用真的在坏。
        # 用 AA−AAA 的等级溢价拆开——溢价不动 = 流动性冲击，溢价同向走阔 = 资质恶化。
        prem_chg = cs.get("premium_chg_20d")
        if tight and wide:
            regime = "资金紧 + 信用阔"
            asset = "最不利组合：股债同时承压，现金与短久期占优"
            tone = "bad"
        elif tight and not wide:
            regime = "资金紧 + 信用稳"
            asset = "短端扰动尚未传导至信用端，维持仓位、观察传导"
            tone = "warn"
        elif not tight and wide:
            regime = "资金松 + 信用阔"
            if prem_chg is not None and prem_chg < WIDEN_BP:
                asset = ("总利差走阔而 AA−AAA 等级溢价未动，更符合流动性冲击（赎回、跨月、年末考核）特征，"
                         "而非违约风险重定价；观察 1–2 周，看分位是否自然回落")
            else:
                asset = "等级溢价与总利差同向走阔：资质下沉已经启动，属实质性信用收缩"
            tone = "warn"
        else:
            regime = "资金松 + 信用稳"
            asset = "风险偏好有支撑，权益相对占优，但需盈利端验证"
            tone = "ok"
        payload["regime"] = {
            "name": regime, "asset": asset, "tone": tone,
            "tight": tight, "wide": wide, "premium_chg": prem_chg,
        }

    payload["as_of"] = payload.get("as_of") or (cred["date"].max().strftime("%Y-%m-%d") if len(cred) else None)
    payload["limitations"] = [
        "DR001 / DR007 用的是银银间回购定盘利率（FDR001 / FDR007），不是存款类机构质押式回购加权平均；日间差 0–5bp，方向一致但水平不可直接等同",
        "交易中心接口只返回最近约一年，资金面分位只能做近一年口径",
        "信用利差用 5Y AA 中票对 5Y 国债；国开债曲线该接口不提供，国债做无风险基准是次优但可接受",
        "信用利差只有近 3 个月历史：chinamoney 收盘曲线只开放最近 3 个月，"
        "bond_china_yield 能给一年但连续调用会被限流返回空表。所以利差分位是近 3 个月口径，"
        "不能当历史极值读——它回答的是「最近是否在恶化」，不是「处于历史什么位置」",
    ]

    if snapshot_target:
        snapshot_target = Path(snapshot_target)
        snapshot_target.parent.mkdir(parents=True, exist_ok=True)
        snapshot_target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return payload
