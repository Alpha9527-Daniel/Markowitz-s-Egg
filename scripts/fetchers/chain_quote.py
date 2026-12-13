"""产业链：清单内公司的当日快照（价格、涨跌、成交额）。

为什么不用东财：`stock_zh_a_spot_em` 是 push2 接口，本项目已被限流过一次
（见 stock_diagnosis.py 的接口契约），调用一次就可能封 IP 五分钟以上。这里统一
走新浪全市场快照 `stock_zh_a_spot_sina`：一次调用分 70 页、约 8 秒拿全 5500 只，
字段有最新价、涨跌幅、成交额。

为什么用成交额而不是市值：快照接口不返回股本，算市值要逐只再取一次日线（52 次
接口），和「一次快照」的采集方式冲突。而且清单只挑了每个环节 2–4 家代表公司，
本来就不是全口径，市值合计会系统性低估。成交额同样是清单内口径，但它是同一个
横截面的数，不会把不同日期的行情混在一起。

日期口径：快照只给「15:30:02」这种时间戳，不给日期。真实交易日从
data/index-quotes.json 里读（指数采集器已经算过了），读不到再退回「最近的工作日」。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

CACHE_FILE = "spot.json"
CACHE_HOURS = 6


def _last_weekday(today: date) -> str:
    d = today
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def _quote_date(index_payload: Path) -> str:
    """真实交易日：优先取指数快照里记录的日期。"""
    try:
        data = json.loads(index_payload.read_text(encoding="utf-8"))
        dates = [v.get("date") for v in data.get("indices", {}).values() if v.get("date")]
        if dates:
            return max(dates)
    except Exception:
        pass
    return _last_weekday(datetime.now().astimezone().date())


def _load_cache(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        fetched = datetime.fromisoformat(payload["fetched_at"])
        age = (datetime.now().astimezone() - fetched).total_seconds() / 3600
        payload["age_hours"] = age
        return payload
    except Exception:
        return None


def fetch_chain_quotes(codes: list[str], cache_dir: Path, index_payload: Path,
                       use_cache: bool = True, offline: bool = False) -> tuple[dict, dict]:
    """返回 ({code: {price, chg_pct, amount_yi}}, meta)。"""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / CACHE_FILE
    cached = _load_cache(cache_path)
    want = set(codes)

    def pick(rows: dict) -> dict:
        return {c: rows[c] for c in want if c in rows}

    if cached and cached["age_hours"] < CACHE_HOURS and want <= set(cached.get("rows", {})):
        rows = pick(cached["rows"])
        return rows, {"status": "ok", "source": "cache", "fetched_at": cached["fetched_at"],
                      "quote_date": cached.get("quote_date"), "missing": sorted(want - set(rows))}

    if offline:
        if cached:
            rows = pick(cached.get("rows", {}))
            return rows, {"status": "stale", "source": "cache", "fetched_at": cached["fetched_at"],
                          "quote_date": cached.get("quote_date"),
                          "missing": sorted(want - set(rows)),
                          "note": "离线模式：使用旧快照"}
        return {}, {"status": "degraded", "source": "none", "missing": sorted(want),
                    "note": "离线且无缓存"}

    import akshare as ak

    try:
        df = ak.stock_zh_a_spot_sina()
    except Exception as exc:  # 快照失败：能退则退，不能退就降级
        if cached:
            rows = pick(cached.get("rows", {}))
            return rows, {"status": "stale", "source": "cache", "fetched_at": cached["fetched_at"],
                          "quote_date": cached.get("quote_date"),
                          "missing": sorted(want - set(rows)),
                          "note": f"快照失败，沿用旧缓存：{type(exc).__name__}"}
        return {}, {"status": "degraded", "source": "none", "missing": sorted(want),
                    "note": f"快照失败：{type(exc).__name__}"}

    rows: dict[str, dict] = {}
    for rec in df.to_dict("records"):
        raw = str(rec.get("代码", ""))
        code = raw[2:] if len(raw) == 8 and raw[:2] in ("sh", "sz", "bj") else raw
        if code not in want:
            continue
        try:
            price = float(rec.get("最新价"))
            chg = float(rec.get("涨跌幅"))
            amount = float(rec.get("成交额"))
        except (TypeError, ValueError):
            continue
        rows[code] = {
            "price": round(price, 3),
            "chg_pct": round(chg, 2),
            "amount_yi": round(amount / 1e8, 2),
        }

    quote_date = _quote_date(index_payload)
    fetched_at = datetime.now().astimezone().replace(microsecond=0).isoformat()
    cache_path.write_text(
        json.dumps({"fetched_at": fetched_at, "quote_date": quote_date, "rows": rows},
                   ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return rows, {"status": "ok" if rows else "degraded", "source": "sina_spot",
                  "fetched_at": fetched_at, "quote_date": quote_date,
                  "missing": sorted(want - set(rows))}
