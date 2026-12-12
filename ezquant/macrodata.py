"""宏观收益率与融资融券统一数据模块。"""

from datetime import datetime, timedelta
from pathlib import Path
import json

import pandas as pd
import requests


TARGET_MACRO_URL = "https://etf.whatsid.me/api/macro/history"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = PROJECT_ROOT / "output" / "macro_cache"
CACHE_PATH = CACHE_DIR / "yield_history.json"
MARGIN_CACHE_PATH = CACHE_DIR / "margin_history.json"
CACHE_TTL = timedelta(hours=12)

# 交易所接口金额单位为元，展示统一换算为亿元。
YUAN_PER_YI = 1e8

MARGIN_SERIES = (
    ("融资余额（亿元）", "margin_balance"),
    ("融券余额（亿元）", "securities_balance"),
    ("融资额占流通市值（%）", "margin_to_mcap"),
)


def _read_json_cache(path, ttl=CACHE_TTL):
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(payload["fetched_at"])
        if datetime.now() - fetched_at >= ttl:
            return None
        return payload.get("data")
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, OSError):
        return None


def read_json_cache_local(path):
    """纯本地读取缓存，忽略 TTL。

    供 Streamlit 看板使用：缓存过期也照常返回，由调用方自行标注数据日期。
    只读，不触发任何网络请求，也不写文件。
    """
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return {
            "fetched_at": payload.get("fetched_at"),
            "data": payload.get("data"),
        }
    except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}", "path": str(path)}


def get_macro_yield_data_local():
    """纯本地读取国债收益率缓存；不联网。返回 (data, meta)。"""
    cached = read_json_cache_local(CACHE_PATH)
    if cached is None:
        return None, {"status": "missing", "path": str(CACHE_PATH)}
    if "error" in cached:
        return None, {"status": "corrupt", **cached}
    return cached["data"], {
        "status": "ok",
        "path": str(CACHE_PATH),
        "fetched_at": cached.get("fetched_at"),
    }


def get_macro_margin_data_local():
    """纯本地读取融资融券缓存；不联网。返回 (data, meta)。"""
    cached = read_json_cache_local(MARGIN_CACHE_PATH)
    if cached is None:
        return None, {"status": "missing", "path": str(MARGIN_CACHE_PATH)}
    if "error" in cached:
        return None, {"status": "corrupt", **cached}
    return cached["data"], {
        "status": "ok",
        "path": str(MARGIN_CACHE_PATH),
        "fetched_at": cached.get("fetched_at"),
    }


def _write_json_cache(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "data": payload,
    }
    temp_path = path.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(record, ensure_ascii=False),
        encoding="utf-8",
    )
    temp_path.replace(path)


def _points_from_section(macro, key):
    """从宏观接口的指标段中取出 [[日期, 数值], ...]。"""
    section = macro.get(key)
    if not isinstance(section, dict):
        return []
    points = section.get("points")
    return points if isinstance(points, list) else []


def _series_to_points(series):
    if series is None or len(series) == 0:
        return []
    return [
        [date.strftime("%Y-%m-%d"), float(value)]
        for date, value in series.items()
        if pd.notna(value)
    ]


def fetch_target_macro_history(timeout=20):
    """获取目标站公开宏观聚合接口；返回收益率与融资融券常用序列。"""
    response = requests.get(TARGET_MACRO_URL, timeout=timeout)
    response.raise_for_status()
    payload = response.json()

    if not payload.get("success"):
        raise RuntimeError("目标站宏观接口未返回 success=true")

    macro = payload.get("macro_history")
    if not isinstance(macro, dict):
        raise ValueError("目标站宏观接口缺少 macro_history")

    return {
        "treasury_10y": _points_from_section(macro, "treasury_10y"),
        "us_treasury": {
            "ten_year": macro.get("us_treasury", {})
            .get("ten_year", {})
            .get("points", []),
            "thirty_year": macro.get("us_treasury", {})
            .get("thirty_year", {})
            .get("points", []),
        },
        "margin_to_mcap": _points_from_section(macro, "margin_to_mcap"),
        "margin_balance": _points_from_section(macro, "margin_balance"),
        "securities_balance": _points_from_section(
            macro, "securities_balance"
        ),
    }


def fetch_akshare_yields(timeout=20):
    """使用 AKShare 中美国债接口作为回退数据源。"""
    del timeout
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("未安装 AKShare") from exc

    raw = ak.bond_zh_us_yield_em(start_date="20161201")
    raw = raw.copy()
    raw.columns = [str(column) for column in raw.columns]

    date_column = str(raw.columns[0])
    cn_column = next(
        (
            column
            for column in raw.columns
            if "中国" in column and "10年" in column
        ),
        None,
    )
    us_column = next(
        (
            column
            for column in raw.columns
            if "美国" in column and "10年" in column
        ),
        None,
    )
    us30_column = next(
        (
            column
            for column in raw.columns
            if "美国" in column and "30年" in column
        ),
        None,
    )
    if not cn_column or not us_column:
        raise RuntimeError("AKShare 中美国债接口未返回中美10年期字段")

    frame = raw[[date_column, cn_column, us_column] + (
        [us30_column] if us30_column else []
    )].copy()
    frame.columns = (
        ["date", "china_10y", "us_10y"]
        + (["us_30y"] if us30_column else [])
    )
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")

    for column in frame.columns:
        if column != "date":
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

    china_points = [
        [date.strftime("%Y-%m-%d"), float(value)]
        for date, value in zip(
            frame["date"],
            frame["china_10y"],
        )
        if pd.notna(date) and pd.notna(value)
    ]
    us_points = [
        [date.strftime("%Y-%m-%d"), float(value)]
        for date, value in zip(
            frame["date"],
            frame["us_10y"],
        )
        if pd.notna(date) and pd.notna(value)
    ]
    us30_points = []
    if "us_30y" in frame.columns:
        us30_points = [
            [date.strftime("%Y-%m-%d"), float(value)]
            for date, value in zip(
                frame["date"],
                frame["us_30y"],
            )
            if pd.notna(date) and pd.notna(value)
        ]

    return {
        "treasury_10y": china_points,
        "us_treasury": {
            "ten_year": us_points,
            "thirty_year": us30_points,
        },
    }


def get_macro_yield_data(force_refresh=False):
    """优先目标站，失败时回退 AKShare，并保留本地缓存。"""
    cached = None if force_refresh else _read_json_cache(CACHE_PATH)
    if cached:
        return cached

    try:
        data = fetch_target_macro_history()
        source = "etf.whatsid.me"
    except (requests.RequestException, RuntimeError, ValueError):
        data = fetch_akshare_yields()
        source = "AKShare"

    normalized = {
        "treasury_10y": data.get("treasury_10y", []),
        "us_treasury": data.get("us_treasury", {}),
        "source": source,
    }
    _write_json_cache(CACHE_PATH, normalized)
    return normalized


def points_to_series(points, name):
    if not points:
        return pd.Series(dtype=float, name=name)
    frame = pd.DataFrame(points, columns=["date", name])
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame[name] = pd.to_numeric(frame[name], errors="coerce")
    frame = (
        frame.dropna(subset=["date", name])
        .sort_values("date")
        .drop_duplicates("date", keep="last")
        .set_index("date")
    )
    return frame[name].astype(float)


def treasury_pe_from_yield(yield_series):
    """国债市盈率 = 100 ÷ 十年期国债收益率（收益率按百分点计）。"""
    if yield_series is None or len(yield_series) == 0:
        return pd.Series(dtype=float, name="国债市盈率")

    numeric = pd.to_numeric(yield_series, errors="coerce").astype(float)
    return (100.0 / numeric.where(numeric > 0)).rename("国债市盈率")


def series_percentile(series):
    """当前值在样本中的历史分位（0–100）。"""
    values = (
        pd.to_numeric(series, errors="coerce")
        .dropna()
        .astype(float)
        .sort_index()
    )
    if values.empty:
        return float("nan")
    return float((values <= values.iloc[-1]).mean() * 100)


def get_ten_year_yield_frame(years=10, force_refresh=False, local_only=False):
    """返回统一索引的中国和美国10年期收益率及利差。

    local_only=True 时只读本地缓存，绝不联网；缓存缺失返回空表。
    """
    if local_only:
        data, meta = get_macro_yield_data_local()
        if data is None:
            raise LookupError(
                f"本地暂无国债收益率缓存（{meta.get('path')}）"
            )
    else:
        data = get_macro_yield_data(force_refresh=force_refresh)

    china = points_to_series(
        data.get("treasury_10y", []),
        "中国10年期",
    )
    us = points_to_series(
        data.get("us_treasury", {}).get("ten_year", []),
        "美国10年期",
    )

    if years:
        available_dates = [
            date
            for date in (china.index.max(), us.index.max())
            if pd.notna(date)
        ]
        if not available_dates:
            end = pd.Timestamp.today().normalize()
        else:
            end = max(available_dates)
        start = end - pd.DateOffset(years=int(years))
        china = china.loc[(china.index >= start) & (china.index <= end)]
        us = us.loc[(us.index >= start) & (us.index <= end)]

    frame = pd.concat(
        [china.rename("中国10年期"), us.rename("美国10年期")],
        axis=1,
    ).sort_index()
    frame["国债市盈率"] = treasury_pe_from_yield(frame["中国10年期"])
    frame["中美国债利差"] = frame["美国10年期"] - frame["中国10年期"]
    return frame, data.get("source", "未知")


# ============================================================
# 融资融券
# ============================================================

MARGIN_EXCHANGE_FETCHERS = ("stock_margin_sse_js", "stock_margin_szse_js")


def margin_frame_to_series(frame, column="融资余额"):
    """把交易所融资融券汇总表转换为按日期索引的亿元序列。"""
    if frame is None or getattr(frame, "empty", True):
        return pd.Series(dtype=float, name=column)

    missing = [
        name for name in ("日期", column) if name not in frame.columns
    ]
    if missing:
        raise ValueError(
            "交易所融资融券表缺少列：" + "、".join(missing)
        )

    index = pd.to_datetime(frame["日期"], errors="coerce")
    values = pd.to_numeric(frame[column], errors="coerce")
    series = pd.Series(values.to_numpy(dtype=float), index=index)
    series = series.loc[series.index.notna()].dropna()
    series = series.sort_index().groupby(level=0).last() / YUAN_PER_YI
    return series.rename(column)


def fetch_akshare_margin():
    """用 AKShare 沪深交易所汇总接口作为融资融券回退数据源。

    只提供融资余额和融券余额；融资额占流通市值缺少已验证的公开分母，
    不在本地推算，返回空序列交由调用方处理。
    """
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("未安装 AKShare") from exc

    balances = []
    securities = []
    for fetcher_name in MARGIN_EXCHANGE_FETCHERS:
        fetcher = getattr(ak, fetcher_name, None)
        if fetcher is None:
            raise RuntimeError(f"AKShare 缺少接口：{fetcher_name}")
        frame = fetcher()
        balances.append(margin_frame_to_series(frame, "融资余额"))
        securities.append(margin_frame_to_series(frame, "融券余额"))

    # min_count=2：只有沪深两市同日都有数据时才汇总，避免口径不完整的单边值。
    margin_balance = (
        pd.concat(balances, axis=1).sum(axis=1, min_count=2).dropna()
    )
    securities_balance = (
        pd.concat(securities, axis=1).sum(axis=1, min_count=2).dropna()
    )

    return {
        "margin_to_mcap": [],
        "margin_balance": _series_to_points(margin_balance),
        "securities_balance": _series_to_points(securities_balance),
    }


def get_macro_margin_data(force_refresh=False):
    """优先目标站，失败时用交易所汇总回退，并保留本地缓存。"""
    cached = None if force_refresh else _read_json_cache(
        MARGIN_CACHE_PATH
    )
    if cached:
        return cached

    try:
        data = fetch_target_macro_history()
        if not data.get("margin_balance"):
            raise ValueError("目标站宏观接口未返回融资融券序列")
        source = "etf.whatsid.me"
    except (requests.RequestException, RuntimeError, ValueError):
        data = fetch_akshare_margin()
        source = "AKShare 沪深交易所汇总"

    normalized = {
        "margin_to_mcap": data.get("margin_to_mcap", []),
        "margin_balance": data.get("margin_balance", []),
        "securities_balance": data.get("securities_balance", []),
        "source": source,
    }
    _write_json_cache(MARGIN_CACHE_PATH, normalized)
    return normalized


def get_margin_frame(years=10, force_refresh=False, local_only=False):
    """返回统一索引的融资余额、融券余额和融资额占流通市值。

    local_only=True 时只读本地缓存，绝不联网；缓存缺失抛出 LookupError。
    """
    if local_only:
        data, meta = get_macro_margin_data_local()
        if data is None:
            raise LookupError(
                f"本地暂无融资融券缓存（{meta.get('path')}）"
            )
    else:
        data = get_macro_margin_data(force_refresh=force_refresh)

    frame = pd.DataFrame(
        {
            column: points_to_series(data.get(key, []), column)
            for column, key in MARGIN_SERIES
        }
    ).sort_index()

    if years and not frame.empty:
        end = frame.index.max()
        start = end - pd.DateOffset(years=int(years))
        frame = frame.loc[frame.index >= start]

    return frame, data.get("source", "未知")

