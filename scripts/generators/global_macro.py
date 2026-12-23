"""全球宏观：美国就业/通胀、欧日央行、美元与人民币。

数据：
  FRED  UNRATE（美国失业率）、PAYEMS（非农就业）、CPIAUCSL（美国 CPI）、
        DFEDTARU / DFEDTARL（联邦基金目标区间）、ECBDFR（欧央行存款便利利率）、
        IR3TIB01JPM156N（日本 3 个月银行间利率，作为政策利率的代理）、
        DTWEXBGS（美元广义贸易加权指数）、DEXUSEU / DEXJPUS（美元兑欧元 / 日元）
  本地  data/fx.json（人民币中间价、CNH、欧元/日元兑人民币）
        data/fed-dots.json（点阵图目标区间）
        data/real-rates.json（美债 10Y 名义 / 实际）

边界：CFETS 人民币汇率指数（一篮子）没有稳定免费接口，这里不编造，
用美元、欧元、日元三条汇率与美元指数替代观察，页面上写明缺失。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from fetchers.rates_data import fetch_fred
from utils.json_io import write_json


def _load(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _last(s: pd.Series) -> tuple[Optional[float], Optional[pd.Timestamp]]:
    s = s.dropna()
    if s.empty:
        return None, None
    return round(float(s.iloc[-1]), 2), s.index[-1]


def _chg(s: pd.Series, periods: int) -> Optional[float]:
    s = s.dropna()
    if len(s) <= periods:
        return None
    return round(float(s.iloc[-1] - s.iloc[-1 - periods]), 2)


def _item(label: str, value: Optional[float], unit: str, note: str,
          delta: Optional[str] = None) -> Dict[str, Any]:
    return {
        "label": label,
        "value": value,
        "unit": unit,
        "delta": delta or "",
        "note": note,
    }


def _yoy(s: pd.Series, months: int = 12) -> pd.Series:
    s = s.dropna()
    if len(s) <= months:
        return pd.Series(dtype=float)
    return (s / s.shift(months) - 1) * 100


def build(cache_dir: Path, data_dir: Path, target_path: Path,
          use_cache: bool = True, offline: bool = False) -> Dict[str, Any]:
    cache_dir = Path(cache_dir)
    data_dir = Path(data_dir)

    unrate = fetch_fred("UNRATE", cache_dir, use_cache=use_cache, offline=offline)
    payems = fetch_fred("PAYEMS", cache_dir, use_cache=use_cache, offline=offline)
    cpi = fetch_fred("CPIAUCSL", cache_dir, use_cache=use_cache, offline=offline)
    ecb = fetch_fred("ECBDFR", cache_dir, use_cache=use_cache, offline=offline)
    jp = fetch_fred("IR3TIB01JPM156N", cache_dir, use_cache=use_cache, offline=offline)
    dxy = fetch_fred("DTWEXBGS", cache_dir, use_cache=use_cache, offline=offline)
    usdeur = fetch_fred("DEXUSEU", cache_dir, use_cache=use_cache, offline=offline)
    usdjpy = fetch_fred("DEXJPUS", cache_dir, use_cache=use_cache, offline=offline)

    fx = _load(data_dir / "fx.json")
    dots = _load(data_dir / "fed-dots.json")
    rr = _load(data_dir / "real-rates.json")

    blocks: List[Dict[str, Any]] = []
    dates: List[pd.Timestamp] = []

    # ---------- 美国就业 ----------
    u_val, u_date = _last(unrate)
    u_chg = _chg(unrate, 12)
    p_val, p_date = _last(payems)
    p_3m = None
    if not payems.dropna().empty and len(payems.dropna()) > 4:
        s = payems.dropna()
        p_3m = round(float((s.iloc[-1] - s.iloc[-4]) / 3), 1)  # 千人/月
    if u_date is not None:
        dates.append(u_date)
    if p_date is not None:
        dates.append(p_date)
    labor_items = []
    if u_val is not None:
        labor_items.append(_item("美国失业率", u_val, "%",
                                 f"较一年前 {u_chg:+.1f} 个百分点" if u_chg is not None else "同比变化缺失",
                                 f"12 个月 {u_chg:+.1f}pp" if u_chg is not None else ""))
    if p_3m is not None:
        labor_items.append(_item("非农就业（3 个月均值）", p_3m, "千人/月",
                                 "非农就业总人数 3 个月平均月度增量，趋势指标；单月数据波动大",
                                 f"截至 {p_date.strftime('%Y-%m') if p_date is not None else '—'}"))
    if labor_items:
        judge = ("失业率上行 + 就业增量放缓 → 劳动力市场降温，支持美联储降息；反之则限制宽松空间。"
                 if (u_chg is not None and u_chg > 0) else
                 "失业率未明显上行，就业市场仍有韧性，降息必要性下降。")
        blocks.append({"key": "us_labor", "title": "美国就业", "items": labor_items, "judge": judge})

    # ---------- 美国通胀 ----------
    cpi_yoy = _yoy(cpi, 12)
    c_val, c_date = _last(cpi_yoy)
    c_chg = _chg(cpi_yoy, 6)
    if c_date is not None:
        dates.append(c_date)
    if c_val is not None:
        blocks.append({
            "key": "us_inflation", "title": "美国通胀",
            "items": [_item("美国 CPI 同比", c_val, "%",
                            f"CPI 总指数（FRED: CPIAUCSL）同比，截至 {c_date.strftime('%Y-%m')}",
                            f"6 个月 {c_chg:+.2f}pp" if c_chg is not None else "")],
            "judge": ("通胀同比高于 3% 且黏性未消 → 美联储降息受掣肘，实际利率维持高位。"
                      if c_val is not None and c_val > 3 else
                      "通胀同比回落至 3% 以下 → 为政策宽松留出空间；需结合核心通胀与房租滞后项判断。"),
        })

    # ---------- 欧日央行 ----------
    e_val, e_date = _last(ecb)
    e_chg = _chg(ecb, 126)  # 约 6 个月交易日
    j_val, j_date = _last(jp)
    j_chg = _chg(jp, 6)  # 月度序列 6 个月
    if e_date is not None:
        dates.append(e_date)
    if j_date is not None:
        dates.append(j_date)
    cb_items = []
    if e_val is not None:
        cb_items.append(_item("欧央行存款便利利率", e_val, "%",
                              f"ECBDFR，截至 {e_date.strftime('%Y-%m-%d')}",
                              f"6 个月 {e_chg:+.2f}pp" if e_chg is not None else ""))
    if j_val is not None:
        cb_items.append(_item("日本 3 个月银行间利率", j_val, "%",
                              f"FRED: IR3TIB01JPM156N，作为日本政策利率的代理，截至 {j_date.strftime('%Y-%m')}",
                              f"6 个月 {j_chg:+.2f}pp" if j_chg is not None else ""))
    with_target = (dots.get("target") or {})
    if with_target.get("lower") is not None:
        cb_items.append(_item("美联储目标区间（上限）", with_target.get("upper", None), "%",
                              f"截至 {with_target.get('as_of', '—')}，见美联储点阵图页",
                              f"{with_target.get('lower_text', '')} – {with_target.get('upper_text', '')}"))
    if cb_items:
        blocks.append({
            "key": "central_banks", "title": "欧日央行与美联储区间",
            "items": cb_items,
            "judge": ("欧日短端利率是美元指数的镜子：欧日短端越高，美元相对融资成本优势越小；"
                      "日本短端上行还会通过套息交易影响全球风险偏好。"),
        })

    # ---------- 美元与人民币 ----------
    d_val, d_date = _last(dxy)
    d_1m = _chg(dxy, 21)
    d_ytd = None
    if not dxy.dropna().empty:
        s = dxy.dropna()
        year = s.index[-1].year
        base = s[s.index.year < year]
        if not base.empty:
            d_ytd = round((s.iloc[-1] / base.iloc[-1] - 1) * 100, 2)
    if d_date is not None:
        dates.append(d_date)
    fx_items = []
    if d_val is not None:
        fx_items.append(_item("美元广义贸易加权指数", d_val, "",
                              f"FRED: DTWEXBGS，截至 {d_date.strftime('%Y-%m-%d')}；越高美元越强",
                              f"1 个月 {d_1m:+.2f}" if d_1m is not None else ""))
    if fx.get("value") is not None:
        fx_items.append(_item("美元兑人民币中间价", fx.get("value"), "",
                              f"截至 {fx.get('as_of', '—')}；离岸 CNH {fx.get('cnh', '—')}",
                              f"年初至今 {fx.get('ytd', '—')}%"))
    if (fx.get("eur") or {}).get("cny"):
        eur = fx["eur"]["cny"]
        fx_items.append(_item("欧元兑人民币", eur.get("value"), "",
                              f"截至 {eur.get('date', '—')}",
                              f"一年 {eur.get('chg_1y', '—')}%"))
    if (fx.get("jpy") or {}).get("cny_per_100"):
        jpy = fx["jpy"]["cny_per_100"]
        fx_items.append(_item("100 日元兑人民币", jpy.get("value"), "",
                              f"截至 {jpy.get('date', '—')}",
                              f"一年 {jpy.get('chg_1y', '—')}%"))
    if fx_items:
        blocks.append({
            "key": "dollar", "title": "美元与人民币",
            "items": fx_items,
            "judge": ("美元走强 + 人民币中间价偏稳 → 对出口与外部流动性是双刃剑；"
                      "观察一篮子汇率应看美元、欧元、日元三条交叉盘的加权变化。"
                      "CFETS 一篮子指数暂未接入，见下方边界说明。"),
        })

    as_of = max(dates).strftime("%Y-%m-%d") if dates else None
    payload = {
        "as_of": as_of,
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "source": "FRED（UNRATE/PAYEMS/CPIAUCSL/ECBDFR/IR3TIB01JPM156N/DTWEXBGS/DEXUSEU/DEXJPUS）+ 本地汇率/点阵图",
        "blocks": blocks,
        "missing": [s for s, v in (
            ("美国就业", unrate), ("美国通胀", cpi), ("欧央行", ecb),
            ("日本短端", jp), ("美元指数", dxy)) if v.dropna().empty],
        "limitations": [
            "美国 CPI 为总指数同比，未做核心通胀与房租滞后项拆分",
            "日本用 3 个月银行间利率代理政策利率（FRED: IR3TIB01JPM156N），可能滞后于日本央行决议",
            "CFETS 人民币汇率指数（一篮子）无稳定免费接口，本页未接入；用美元/欧元/日元三条汇率替代观察，这不是 CFETS 篮子",
            "美元指数 DTWEXBGS 为广义贸易加权、日频，非 ICE DXY",
        ],
        "note": ("美国就业与通胀决定美联储反应函数，欧日短端决定美元与套息交易的成本，"
                 "人民币汇率是外部约束落到国内资产价格的通道。这里只做事实读数，不合成交易信号。"),
    }
    write_json(Path(target_path), payload)
    return payload
