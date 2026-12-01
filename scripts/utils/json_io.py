"""统一的 JSON 落盘工具：图表配置压缩、数值定点、临时文件原子替换。

ECharts option 里常有上千个浮点读数，`indent=2` 会让 CDN/浏览器多传几十万空格；
这里把数值统一保留 4 位小数并用紧凑分隔符，`None` 保持原位以维持数组对齐。
原子替换避免更新中断时留下半个 JSON，前端 fetch 拿到解析错误。
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

DECIMALS = 4


def compact_numbers(value: Any, decimals: int = DECIMALS) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, decimals)
    if isinstance(value, dict):
        return {k: compact_numbers(v, decimals) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [compact_numbers(v, decimals) for v in value]
    try:
        import numpy as np

        if isinstance(value, np.generic):
            return compact_numbers(value.item(), decimals)
    except ImportError:
        pass
    return value


def dumps(payload: Any, *, pretty: bool = False, decimals: int = DECIMALS) -> str:
    clean = compact_numbers(payload, decimals)
    if pretty:
        return json.dumps(clean, ensure_ascii=False, indent=2, allow_nan=False)
    return json.dumps(clean, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def write_json(path: str | Path, payload: Any, *, pretty: bool = False,
               decimals: int = DECIMALS) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(dumps(payload, pretty=pretty, decimals=decimals) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)
    return path
