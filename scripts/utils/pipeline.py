"""数据管线的缓存策略与执行报告。

此前每个 fetcher 各写一套「先缓存还是先网络、失败怎么办」，结果有些模块
在 `--skip-network` 下仍然联网，接口失败也只是 print 一行就继续。这里把三件事统一：

1. `cached_table` / `cached_frames`：在线时优先读新鲜缓存，离线时只读缓存；
   网络失败自动回退旧缓存，并留下一条可汇总的「降级」记录。
2. `PipelineReport`：记录实时、缓存、降级与失败，末尾打印完整清单。
3. `exit_code()`：默认严格模式，任何降级 / 缺失都以非 0 退出；
   `--allow-stale` 才允许带着旧缓存继续部署。

所有 record 都放在这里，避免各模块直接改 stdout 格式。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

import pandas as pd

LIVE = "live"
CACHE = "cache"
OFFLINE = "offline"
FALLBACK = "fallback"
MISSING = "missing"
ERROR = "error"

GOOD = {LIVE, CACHE, OFFLINE}
DEGRADED = {FALLBACK, MISSING, ERROR}


@dataclass(frozen=True)
class Event:
    group: str
    name: str
    level: str
    detail: str = ""


class PipelineReport:
    """一次 `update.py` 运行的全局状态。"""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.offline = False
        self.strict = True

    def configure(self, offline: bool = False, strict: bool = True) -> None:
        self.events.clear()
        self.offline = offline
        self.strict = strict

    def record(self, group: str, name: str, level: str, detail: str = "") -> None:
        self.events.append(Event(str(group), str(name), level, str(detail)))

    def live(self, group: str, name: str, detail: str = "") -> None:
        self.record(group, name, LIVE, detail or "实时数据")

    def cache(self, group: str, name: str, detail: str = "", offline: bool = False) -> None:
        self.record(group, name, OFFLINE if offline else CACHE, detail or "命中本地缓存")

    def fallback(self, group: str, name: str, detail: str) -> None:
        self.record(group, name, FALLBACK, detail)

    def missing(self, group: str, name: str, detail: str = "无可用数据") -> None:
        self.record(group, name, MISSING, detail)

    def error(self, group: str, name: str, detail: str) -> None:
        self.record(group, name, ERROR, detail)

    def counts(self) -> Counter:
        return Counter(e.level for e in self.events)

    def problems(self) -> list[Event]:
        return [e for e in self.events if e.level in DEGRADED]

    def summary(self) -> str:
        c = self.counts()
        lines = [
            "[管线汇总] "
            f"实时 {c[LIVE]} · 缓存 {c[CACHE] + c[OFFLINE]} · "
            f"降级 {c[FALLBACK]} · 缺失/失败 {c[MISSING] + c[ERROR]} · "
            f"模式 {'离线' if self.offline else '在线'} / {'严格' if self.strict else '允许旧数据'}"
        ]
        for level, label in ((ERROR, "失败"), (MISSING, "缺失"), (FALLBACK, "降级")):
            rows = [e for e in self.events if e.level == level]
            for e in rows[:20]:
                lines.append(f"  [{label}] {e.group}.{e.name}：{e.detail}")
            if len(rows) > 20:
                lines.append(f"  [{label}] 另有 {len(rows) - 20} 条，见上方各模块日志")
        return "\n".join(lines)

    def exit_code(self) -> int:
        problems = self.problems()
        if not problems:
            return 0
        if any(e.level in {MISSING, ERROR} for e in problems):
            return 1
        return 1 if self.strict else 0


report = PipelineReport()


def _read_csv(path: Path, date_cols: Iterable[str] = ()) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    for col in date_cols:
        if col in df.columns and not pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


def _write_csv(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(path)


def _fresh(path: Path, max_age_hours: float) -> bool:
    if max_age_hours <= 0 or not path.exists():
        return False
    age = datetime.now().timestamp() - path.stat().st_mtime
    return age <= max_age_hours * 3600


def _valid(df: Optional[pd.DataFrame], validate: Optional[Callable[[pd.DataFrame], bool]]) -> bool:
    if df is None or df.empty:
        return False
    return bool(validate(df)) if validate else True


def cached_table(
    group: str,
    name: str,
    fetcher: Callable[[], pd.DataFrame],
    cache_path: Path,
    *,
    use_cache: bool = True,
    offline: bool = False,
    max_age_hours: float = 12,
    date_cols: Iterable[str] = ("日期",),
    validate: Optional[Callable[[pd.DataFrame], bool]] = None,
) -> pd.DataFrame:
    """带缓存 / 离线 / 失败回退的单表采集，失败时返回空 DataFrame。

    在线严格模式下，网络失败但缓存可用记录 `fallback`，最终退出码非 0；
    同时仍返回缓存，保证本次生成的图表不会开天窗。离线无缓存记录 `missing`。
    """
    cache_path = Path(cache_path)
    cached: Optional[pd.DataFrame] = None
    if cache_path.exists():
        try:
            cached = _read_csv(cache_path, date_cols)
        except Exception as exc:  # noqa: BLE001
            cached = None
            report.record(group, name, FALLBACK, f"缓存损坏，将重新抓取：{exc}")
        else:
            if not _valid(cached, validate):
                cached = None

    if offline:
        if cached is not None:
            report.cache(group, name, f"离线读取 {cache_path.name}", offline=True)
            return cached
        report.missing(group, name, f"离线模式下缺少 {cache_path}")
        return pd.DataFrame()

    if use_cache and cached is not None and _fresh(cache_path, max_age_hours):
        report.cache(group, name, f"新鲜缓存 {cache_path.name}")
        return cached

    try:
        df = fetcher()
        if not _valid(df, validate):
            raise ValueError("接口返回空表或未通过校验")
        _write_csv(cache_path, df)
        report.live(group, name, f"写入 {cache_path.name}（{len(df)} 行）")
        return df
    except Exception as exc:  # noqa: BLE001
        if cached is not None:
            report.fallback(group, name, f"{type(exc).__name__}: {exc}；沿用旧缓存")
            return cached
        report.error(group, name, f"{type(exc).__name__}: {exc}；无缓存可回退")
        return pd.DataFrame()


def cached_frames(
    group: str,
    fetchers: Mapping[str, Callable[[], pd.DataFrame]],
    cache_dir: str | Path,
    *,
    use_cache: bool = True,
    offline: bool = False,
    max_age_hours: float = 12,
    cache_names: Optional[Mapping[str, str]] = None,
    date_cols: Optional[Mapping[str, Iterable[str]]] = None,
    validators: Optional[Mapping[str, Callable[[pd.DataFrame], bool]]] = None,
    validator: Optional[Callable[[pd.DataFrame], bool]] = None,
) -> dict[str, pd.DataFrame]:
    """批量版 `cached_table`：单个接口失败不影响其他指标。"""
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    out: dict[str, pd.DataFrame] = {}
    for name, fetcher in fetchers.items():
        filename = (cache_names or {}).get(name, f"{name}.csv")
        cols = (date_cols or {}).get(name, ("日期",))
        validator = (validators or {}).get(name, validator)
        out[name] = cached_table(
            group, name, fetcher, cache / filename,
            use_cache=use_cache, offline=offline,
            max_age_hours=max_age_hours, date_cols=cols, validate=validator,
        )
    return out


def record_step(group: str, name: str, ok: bool, detail: str = "") -> None:
    """给「读本地 JSON 再派生」这类无网络步骤补一条状态。"""
    report.record(group, name, CACHE if ok else ERROR,
                  detail or ("本地数据完整" if ok else "派生所需数据缺失"))


def tag_meta(group: str, name: str, value: Any, meta: Mapping[str, Any]) -> tuple[Any, Mapping[str, Any]]:
    """返回 `(value, meta)` 前顺手登记一次，减少各 fetcher 的重复样板。"""
    record_meta(group, name, meta)
    return value, meta


def record_meta(group: str, name: str, meta: Mapping[str, Any]) -> None:
    """把各 fetcher 的 `{source, cache, stale, warning}` 统一翻译成管线事件。"""
    source = str(meta.get("source", ""))
    warning = str(meta.get("warning", ""))
    stale = bool(meta.get("stale", False))
    cached = bool(meta.get("cache", False))
    if source in {"", "none"}:
        report.missing(group, name, "无可用数据，且未命中缓存")
    elif warning or stale:
        report.fallback(group, name, warning or "沿用过期缓存")
    elif cached:
        report.cache(group, name, source, offline=source.endswith("本地缓存）"))
    else:
        report.live(group, name, source)
