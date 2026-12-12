"""行业指数估值：本地缓存优先的数据层。

数据源：
    - https://etf.whatsid.me/api/valuation/history
    - https://etf.whatsid.me/indices/valuation

接口返回 PE/PB 日频历史；估值页服务端还给出各指数的中位数、等权和
市值加权汇总及分位。本模块把两部分合并成一份 JSON 快照，默认缓存
20 小时，并始终先读本地缓存。缓存过期但联网失败时回退旧快照。
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import time
from typing import Any

import numpy as np
import pandas as pd
import requests


VALUATION_API_URL = "https://etf.whatsid.me/api/valuation/history"
VALUATION_PAGE_URL = "https://etf.whatsid.me/indices/valuation"

DEFAULT_TIMEOUT = 30
MAX_RETRIES = 3
CACHE_TTL_HOURS = 20

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
}

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = PROJECT_ROOT / "output" / "industry_valuation_cache"
CACHE_PATH = CACHE_DIR / "snapshot.json"

# 与目标站“行业指数估值”页面的 13 个指数及展示顺序一致。
INDUSTRY_INDEX_POOL: dict[str, dict[str, str]] = {
    "全指医药": {
        "code": "000991",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2011-08-02",
    },
    "中证医疗": {
        "code": "399989",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2014-10-31",
    },
    "消费50": {
        "code": "931139",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2019-03-20",
    },
    "全指消费": {
        "code": "000990",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2011-08-02",
    },
    "全指信息": {
        "code": "000993",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2011-08-02",
    },
    "中证消费": {
        "code": "000932",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2009-07-03",
    },
    "食品饮料": {
        "code": "000807",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2012-02-17",
    },
    "中证环保": {
        "code": "000827",
        "weighting": "自由流通市值加权",
        "launch_date": "2012-09-25",
    },
    "中证传媒": {
        "code": "399971",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2014-04-15",
    },
    "全指金融": {
        "code": "000992",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2011-08-02",
    },
    "证券公司": {
        "code": "399975",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2013-07-15",
    },
    "中证军工": {
        "code": "399967",
        "weighting": "自由流通市值 · 分级靠档",
        "launch_date": "2013-12-26",
    },
    "养老产业": {
        "code": "399812",
        "weighting": "等权",
        "launch_date": "2014-06-06",
    },
}

INDUSTRY_ORDER = list(INDUSTRY_INDEX_POOL)
INDUSTRY_CODE_MAP = {
    meta["code"]: name for name, meta in INDUSTRY_INDEX_POOL.items()
}
INDUSTRY_ALIAS_MAP = {
    **{name: code for name, code in (
        (name, meta["code"]) for name, meta in INDUSTRY_INDEX_POOL.items()
    )},
    **{meta["code"]: meta["code"] for meta in INDUSTRY_INDEX_POOL.values()},
}
METRICS = ("PE", "PB")
CALIBERS = ("median", "mcw", "ew", "ewpvo")

_NEXT_PUSH_RE = re.compile(
    r'self\.__next_f\.push\(\[1,("(?:\\.|[^"\\])*")\]\)',
    re.DOTALL,
)
_INDUSTRY_MARKER = '"title":"行业指数估值图","indices":'


def _ensure_cache_dir() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _read_cache() -> dict[str, Any] | None:
    if not CACHE_PATH.exists():
        return None

    try:
        payload = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and payload.get("indices"):
            return payload
    except (OSError, ValueError, TypeError) as exc:
        print(f"[行业估值缓存] 读取失败 {CACHE_PATH.name}：{exc}")

    return None


def _write_cache(payload: dict[str, Any]) -> None:
    _ensure_cache_dir()
    temp_path = CACHE_PATH.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    os.replace(temp_path, CACHE_PATH)


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None

    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None

    if parsed.tzinfo is None:
        return parsed.astimezone()
    return parsed


def _cache_is_fresh(payload: dict[str, Any] | None) -> bool:
    if not payload:
        return False

    fetched_at = _parse_time(payload.get("fetched_at"))
    if fetched_at is None:
        return False

    return datetime.now().astimezone() - fetched_at < timedelta(
        hours=CACHE_TTL_HOURS
    )


def _request_json(url: str, timeout: int) -> dict[str, Any]:
    last_error: Exception | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.get(
                url,
                headers=HEADERS,
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("根节点不是对象")
            return payload
        except (
            requests.RequestException,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(attempt)

    raise RuntimeError(f"请求失败：{url}；{last_error}")


def _request_text(url: str, timeout: int) -> str:
    last_error: Exception | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.get(
                url,
                headers=HEADERS,
                timeout=timeout,
            )
            response.raise_for_status()
            return response.text
        except requests.RequestException as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(attempt)

    raise RuntimeError(f"请求失败：{url}；{last_error}")


def _extract_next_flight(html: str) -> str:
    chunks = []
    for encoded in _NEXT_PUSH_RE.findall(html):
        try:
            chunks.append(json.loads(encoded))
        except json.JSONDecodeError:
            continue

    if not chunks:
        raise ValueError("估值页未找到 Next.js 服务端数据")
    return "".join(chunks)


def _extract_industry_indices(html: str) -> list[dict[str, Any]]:
    flight = _extract_next_flight(html)
    marker_index = flight.find(_INDUSTRY_MARKER)
    if marker_index < 0:
        raise ValueError("估值页未找到行业指数估值数据")

    start = marker_index + len(_INDUSTRY_MARKER)
    indices, _ = json.JSONDecoder().raw_decode(flight[start:])
    if not isinstance(indices, list):
        raise ValueError("行业指数估值数据结构异常")

    by_code = {
        str(item.get("code")): item
        for item in indices
        if isinstance(item, dict) and item.get("code")
    }
    missing = [
        code for code in INDUSTRY_CODE_MAP if code not in by_code
    ]
    if missing:
        raise ValueError(f"行业指数汇总缺少代码：{', '.join(missing)}")

    order_index = {
        meta["code"]: index
        for index, meta in enumerate(INDUSTRY_INDEX_POOL.values())
    }
    result = []
    for code, item in by_code.items():
        if code not in INDUSTRY_CODE_MAP:
            continue
        normalized = dict(item)
        normalized["code"] = code
        normalized["name"] = INDUSTRY_CODE_MAP[code]
        normalized["category"] = "industry"
        result.append(normalized)

    return sorted(result, key=lambda item: order_index[item["code"]])


def _snapshot_api(api: dict[str, Any]) -> dict[str, Any]:
    calendar = api.get("calendar")
    index_history = api.get("index_history")
    if not isinstance(calendar, list) or not isinstance(index_history, dict):
        raise ValueError("估值接口缺少 calendar 或 index_history")

    histories: dict[str, Any] = {}
    for code in INDUSTRY_CODE_MAP:
        series = index_history.get(code)
        if not isinstance(series, dict):
            raise ValueError(f"估值接口缺少行业序列：{code}")

        dates = series.get("d")
        values = series.get("v")
        if (
            not isinstance(dates, list)
            or not isinstance(values, list)
            or len(values) < 2
            or len(dates) != len(values[0])
            or len(dates) != len(values[1])
        ):
            raise ValueError(f"行业序列结构异常：{code}")

        histories[code] = {
            "d": dates,
            "v": [values[0], values[1]],
        }

    return {
        "data_version": api.get("dataVersion"),
        "data_as_of": api.get("dataAsOf"),
        "calendar": calendar,
        "index_history": histories,
    }


def _fetch_snapshot(timeout: int) -> dict[str, Any]:
    api = _request_json(VALUATION_API_URL, timeout)
    page = _request_text(VALUATION_PAGE_URL, timeout)
    return {
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": {
            "api": VALUATION_API_URL,
            "page": VALUATION_PAGE_URL,
        },
        "api": _snapshot_api(api),
        "indices": _extract_industry_indices(page),
    }


def _with_cache_status(
    payload: dict[str, Any],
    cache_hit: bool,
) -> dict[str, Any]:
    result = dict(payload)
    result["cache_hit"] = cache_hit
    return result


def get_industry_valuation_data_local() -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """纯本地读取行业估值快照；缓存过期也返回，绝不联网。

    返回 (payload, meta)。payload 为 None 时 meta["status"] 说明原因：
        missing / corrupt
    """
    if not CACHE_PATH.exists():
        return None, {"status": "missing", "path": str(CACHE_PATH)}

    try:
        payload = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        return None, {
            "status": "corrupt",
            "path": str(CACHE_PATH),
            "error": f"{type(exc).__name__}: {exc}",
        }

    if not isinstance(payload, dict) or not payload.get("indices"):
        return None, {
            "status": "corrupt",
            "path": str(CACHE_PATH),
            "error": "缓存结构不完整（缺少 indices）",
        }

    result = _with_cache_status(payload, cache_hit=True)
    return result, {
        "status": "ok",
        "path": str(CACHE_PATH),
        "fetched_at": payload.get("fetched_at"),
        "data_as_of": payload.get("api", {}).get("data_as_of"),
        "fresh": bool(_cache_is_fresh(payload)),
    }


def get_industry_valuation_data(
    *,
    force_refresh: bool = False,
    allow_stale: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """返回行业估值快照，优先使用本地缓存。

    Parameters
    ----------
    force_refresh:
        True 时跳过新鲜缓存，直接联网更新。
    allow_stale:
        联网更新失败时，是否允许使用过期缓存。
    """

    cached = _read_cache()
    if cached is not None and not force_refresh and _cache_is_fresh(cached):
        print(
            f"[行业估值缓存] 命中缓存：{len(cached['indices'])} 个指数，"
            f"截至 {cached.get('api', {}).get('data_as_of', '未知')}"
        )
        return _with_cache_status(cached, cache_hit=True)

    try:
        print("[行业估值] 正在更新目标站行业指数估值...")
        fresh = _fetch_snapshot(timeout=timeout)
        _write_cache(fresh)
        print(
            f"[行业估值] 更新成功：{len(fresh['indices'])} 个指数，"
            f"截至 {fresh['api'].get('data_as_of', '未知')}"
        )
        return _with_cache_status(fresh, cache_hit=False)
    except Exception as exc:
        if allow_stale and cached is not None:
            print(f"[行业估值] 更新失败，回退本地缓存：{exc}")
            return _with_cache_status(cached, cache_hit=True)
        raise RuntimeError(
            f"行业指数估值获取失败，且没有可用缓存：{exc}"
        ) from exc


def resolve_industry_index(name_or_code: str) -> tuple[str, str]:
    """把行业指数名称或代码解析为 ``(名称, 代码)``。"""

    key = str(name_or_code).strip().upper()
    code = INDUSTRY_ALIAS_MAP.get(name_or_code, INDUSTRY_ALIAS_MAP.get(key))
    if code is None:
        raise KeyError(
            f"暂不支持行业指数：{name_or_code}；"
            f"当前支持：{'、'.join(INDUSTRY_ORDER)}"
        )
    return INDUSTRY_CODE_MAP[code], code


def get_industry_history(
    index: str,
    metric: str = "PE",
    *,
    years: int | None = None,
    data: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """返回单个行业指数的估值历史。

    返回列：``date``、``value``、``p25``、``p50``、``p75``。
    """

    metric = str(metric).strip().upper()
    if metric not in METRICS:
        raise ValueError(f"不支持的估值指标：{metric}")

    name, code = resolve_industry_index(index)
    payload = data or get_industry_valuation_data()
    api = payload.get("api", {})
    calendar = api.get("calendar") or []
    series = (api.get("index_history") or {}).get(code)
    if not isinstance(series, dict):
        raise ValueError(f"{name} 缺少 {metric} 历史数据")

    dates = []
    values = []
    metric_index = METRICS.index(metric)
    for date_index, value in zip(
        series.get("d", []),
        series.get("v", [[], []])[metric_index],
    ):
        try:
            calendar_index = int(date_index)
        except (TypeError, ValueError):
            continue
        if calendar_index < 0 or calendar_index >= len(calendar):
            continue

        date = pd.to_datetime(calendar[calendar_index], errors="coerce")
        number = pd.to_numeric(value, errors="coerce")
        if pd.isna(date) or pd.isna(number) or float(number) <= 0:
            continue
        dates.append(pd.Timestamp(date).normalize())
        values.append(float(number))

    frame = pd.DataFrame({"date": dates, "value": values})
    if frame.empty:
        return frame.assign(p25=np.nan, p50=np.nan, p75=np.nan)

    frame = (
        frame.sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )

    if years is not None and int(years) > 0:
        cutoff = frame["date"].max() - pd.DateOffset(years=int(years))
        frame = frame[frame["date"] >= cutoff].reset_index(drop=True)

    if frame.empty:
        return frame.assign(p25=np.nan, p50=np.nan, p75=np.nan)

    p25, p50, p75 = np.percentile(
        frame["value"].to_numpy(dtype=float),
        [25, 50, 75],
    )
    frame["p25"] = float(p25)
    frame["p50"] = float(p50)
    frame["p75"] = float(p75)
    return frame


def _value_and_percentiles(
    item: dict[str, Any],
    metric: str,
    caliber: str,
) -> tuple[float | None, dict[str, float | None]]:
    metric = metric.upper()
    value_key = "pe_ttm" if metric == "PE" else "pb"
    percentile_key = (
        "pe_percentile_lxr" if metric == "PE" else "pb_percentile_lxr"
    )

    values = item.get(value_key) or {}
    percentiles = (
        (item.get(percentile_key) or {}).get(caliber) or {}
    )
    if caliber == "median" and not percentiles:
        percentiles = (
            item.get(
                "pe_percentile" if metric == "PE" else "pb_percentile"
            )
            or {}
        )

    value = pd.to_numeric(values.get(caliber), errors="coerce")
    return (
        None if pd.isna(value) else float(value),
        {
            key: (
                None
                if pd.isna(pd.to_numeric(percentiles.get(key), errors="coerce"))
                else float(percentiles[key])
            )
            for key in ("3y", "5y", "10y")
        },
    )


def get_industry_summary(
    data: dict[str, Any] | None = None,
    caliber: str = "median",
) -> pd.DataFrame:
    """返回行业估值表。

    ``caliber`` 支持中位数、市值加权、等权和等权排负，分别对应
    ``median``、``mcw``、``ew``、``ewpvo``。
    """

    caliber = str(caliber).strip().lower()
    if caliber not in CALIBERS:
        raise ValueError(
            f"不支持的估值口径：{caliber}；可选 {', '.join(CALIBERS)}"
        )

    payload = data or get_industry_valuation_data()
    indices = {
        str(item.get("code")): item
        for item in payload.get("indices", [])
        if isinstance(item, dict)
    }
    rows = []

    for name in INDUSTRY_ORDER:
        meta = INDUSTRY_INDEX_POOL[name]
        code = meta["code"]
        item = indices.get(code, {})
        pe, pe_pct = _value_and_percentiles(item, "PE", caliber)
        pb, pb_pct = _value_and_percentiles(item, "PB", caliber)
        coverage = item.get("percentile_coverage") or {}
        history_years = pd.to_numeric(
            coverage.get("years"),
            errors="coerce",
        )

        rows.append(
            {
                "name": name,
                "index_code": code,
                "weighting": meta["weighting"],
                "launch_date": meta["launch_date"],
                "history_start": coverage.get("start_date"),
                "history_years": (
                    None if pd.isna(history_years) else float(history_years)
                ),
                "PE": pe,
                "PE_percentile_3y": pe_pct["3y"],
                "PE_percentile_5y": pe_pct["5y"],
                "PE_percentile_10y": pe_pct["10y"],
                "PB": pb,
                "PB_percentile_3y": pb_pct["3y"],
                "PB_percentile_5y": pb_pct["5y"],
                "PB_percentile_10y": pb_pct["10y"],
                "valuation_date": payload.get("api", {}).get("data_as_of"),
            }
        )

    return pd.DataFrame(rows)


def get_industry_cache_info() -> pd.DataFrame:
    """返回本地行业估值缓存摘要。"""

    payload = _read_cache()
    if payload is None:
        return pd.DataFrame()

    return pd.DataFrame(
        [
            {
                "cache_file": CACHE_PATH.name,
                "fetched_at": payload.get("fetched_at"),
                "data_as_of": payload.get("api", {}).get("data_as_of"),
                "indices": len(payload.get("indices", [])),
                "size_kb": round(CACHE_PATH.stat().st_size / 1024, 2),
            }
        ]
    )


if __name__ == "__main__":
    snapshot = get_industry_valuation_data(force_refresh=True)
    print(
        get_industry_summary(snapshot, caliber="median").to_string(index=False)
    )
