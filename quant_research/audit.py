"""本地行情缓存数据审计。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant_research.config import CACHE_FILE, OUTPUT_DIR, REQUIRED_COLUMNS


def audit_cache(path: Path = CACHE_FILE) -> dict:
    """只读审计缓存，输出字段、日期范围、缺失及Amount可用性。"""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"创业板指数缓存不存在：{path}")

    raw = pd.read_csv(path)
    missing_fields = [c for c in REQUIRED_COLUMNS if c not in raw.columns]
    date = pd.to_datetime(raw.get("date"), errors="coerce") if "date" in raw else pd.Series(dtype="datetime64[ns]")

    info = {
        "symbol": "sz399006",
        "cache_path": str(path),
        "file_size_bytes": path.stat().st_size,
        "rows": int(len(raw)),
        "columns": list(raw.columns),
        "missing_required_fields": missing_fields,
        "date_min": None if date.dropna().empty else str(date.min().date()),
        "date_max": None if date.dropna().empty else str(date.max().date()),
        "invalid_dates": int(date.isna().sum()),
        "duplicate_dates": int(date.dropna().duplicated().sum()),
        "monotonic_dates": bool(date.dropna().is_monotonic_increasing),
        "numeric_quality": {},
    }

    for column in ("open", "high", "low", "close", "volume", "amount", "turnover", "cci"):
        if column not in raw.columns:
            continue
        series = pd.to_numeric(raw[column], errors="coerce")
        info["numeric_quality"][column] = {
            "finite": int(np.isfinite(series).sum()),
            "nan": int(series.isna().sum()),
            "inf": int(np.isinf(series).sum()),
            "nonpositive": int((series <= 0).sum()),
        }

    amount = info["numeric_quality"].get("amount", {})
    info["amount_available"] = bool(amount.get("finite", 0) > 0)
    info["usable_for_research"] = bool(
        not missing_fields
        and info["amount_available"]
        and info["invalid_dates"] == 0
        and info["duplicate_dates"] == 0
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUTPUT_DIR / "data_audit.json").open("w", encoding="utf-8") as handle:
        json.dump(info, handle, ensure_ascii=False, indent=2)
    return info
