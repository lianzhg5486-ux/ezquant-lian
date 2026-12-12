
"""
指数估值历史模块（GPT 独立优化版）
==================================

数据源：
    韭圈儿公开历史估值接口
    https://ai2.jiucaishuo.com/api/index-valuation/history

覆盖指数：
    沪深300、中证A500、创业板、创业板50、
    科创50、上证50、中证500、中证1000

指标：
    PE、PB

缓存：
    output/index_valuation_cache/history/

设计：
    1. 与原 index_valuation.py 完全独立。
    2. PE/PB 分开缓存，互不影响。
    3. 缓存有效期默认 20 小时。
    4. 缓存过期后请求接口，成功后与旧数据合并。
    5. 请求失败时回退到本地旧缓存。
    6. 清洗无效值、重复日期，并按日期排序。
    7. 分别统计 PE/PB 的日期范围和样本数。
    8. 当前百分位、25/75 分位由本地历史序列计算。

注意：
    years 参数为兼容旧接口而保留。
    当前接口实测 years2=10/11/15 返回相同历史范围，
    因此本模块暂时使用接口返回的全部历史数据。
"""

from datetime import datetime, timedelta
from pathlib import Path
import json
import os
import time

import numpy as np
import pandas as pd
import requests


# ============================================================
# 一、基础配置
# ============================================================

VALUATION_API_URL = (
    "https://ai2.jiucaishuo.com/api/index-valuation/history"
)

DEFAULT_YEARS = 10
DEFAULT_TIMEOUT = 20
MAX_RETRIES = 3

# 缓存有效期：20小时。
# 避免同一天反复请求，也允许跨日自动刷新。
CACHE_TTL_HOURS = 20

# 当前接口的 years2 参数经实测不影响返回范围。
# 固定使用 10，避免产生多份内容完全相同的请求缓存。
API_YEARS = 10

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://funddb.cn/",
    "Accept": "application/json, text/plain, */*",
}

# ============================================================
# 二、八大指数池
# 与 fundflow.py 中 FLOW_ETF_POOLS 的分类对应
# ============================================================

INDEX_POOL = {
    "沪深300": "000300.SH",
    "中证A500": "000510.SH",
    "创业板": "399006.SZ",
    "创业板50": "399673.SZ",
    "科创50": "000688.SH",
    "上证50": "000016.SH",
    "中证500": "000905.SH",
    "中证1000": "000852.SH",
}

# ============================================================
# 指数基础信息
# ============================================================

INDEX_METADATA = {
    "000510.SH": {
        "official_date": "2024-09-23",
        "description": "中证A500指数正式发布日期之前的数据属于历史回溯数据",
    },
}

INDEX_ALIASES = {
    # 沪深300
    "沪深300": "沪深300",
    "沪深300指数": "沪深300",
    "000300": "沪深300",
    "000300.SH": "沪深300",
    "SH000300": "沪深300",

    # 中证A500
    "中证A500": "中证A500",
    "A500": "中证A500",
    "000510": "中证A500",
    "000510.SH": "中证A500",
    "SH000510": "中证A500",

    # 创业板
    "创业板": "创业板",
    "创业板指": "创业板",
    "创业板指数": "创业板",
    "399006": "创业板",
    "399006.SZ": "创业板",
    "SZ399006": "创业板",

    # 创业板50
    "创业板50": "创业板50",
    "创业板50指数": "创业板50",
    "399673": "创业板50",
    "399673.SZ": "创业板50",
    "SZ399673": "创业板50",

    # 科创50
    "科创50": "科创50",
    "科创50指数": "科创50",
    "000688": "科创50",
    "000688.SH": "科创50",
    "SH000688": "科创50",

    # 上证50
    "上证50": "上证50",
    "上证50指数": "上证50",
    "000016": "上证50",
    "000016.SH": "上证50",
    "SH000016": "上证50",

    # 中证500
    "中证500": "中证500",
    "中证500指数": "中证500",
    "000905": "中证500",
    "000905.SH": "中证500",
    "SH000905": "中证500",

    # 中证1000
    "中证1000": "中证1000",
    "中证1000指数": "中证1000",
    "000852": "中证1000",
    "000852.SH": "中证1000",
    "SH000852": "中证1000",
}

METRIC_MAP = {
    "PE": "pe",
    "PB": "pb",
}

SUMMARY_COLUMNS = [
    "name",
    "index_code",
    "valuation_date",

    # 完整历史统计
    "PE",
    "PE_p25",
    "PE_p50",
    "PE_p75",
    "PE_percentile",
    "PE_avg",

    "PB",
    "PB_p25",
    "PB_p50",
    "PB_p75",
    "PB_percentile",
    "PB_avg",

    "history_start",
    "history_end",
    "samples",

    # 正式发布后统计（目前仅中证A500使用）
    "official_date",
    "official_history_start",
    "official_history_end",
    "official_samples",

    "PE_official",
    "PE_official_p25",
    "PE_official_p50",
    "PE_official_p75",
    "PE_official_percentile",
    "PE_official_avg",

    "PB_official",
    "PB_official_p25",
    "PB_official_p50",
    "PB_official_p75",
    "PB_official_percentile",
    "PB_official_avg",
]


# ============================================================
# 三、缓存目录
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_CACHE_DIR = (
    PROJECT_ROOT
    / "output"
    / "index_valuation_cache"
)

HISTORY_CACHE_DIR = DEFAULT_CACHE_DIR / "history"


def _ensure_cache_dir():
    """确保估值缓存目录存在。"""
    HISTORY_CACHE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )


def _cache_path(code, metric):
    """返回某个指数、某个指标的独立缓存路径。"""
    _ensure_cache_dir()

    metric = _normalize_metric(metric)

    return HISTORY_CACHE_DIR / f"{code}_{metric}.pkl"


def _read_cache(path):
    """读取本地缓存，缓存损坏时返回 None。"""
    try:
        if path.exists():
            data = pd.read_pickle(path)

            if isinstance(data, pd.DataFrame) and not data.empty:
                return data

    except Exception as exc:
        print(f"[指数估值缓存] 读取失败 {path.name}：{exc}")

    return None


def _write_cache(path, history, fetched_at=None):
    """原子写入缓存，避免中断产生不完整文件。"""
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    data = history.copy()

    data.attrs["fetched_at"] = (
        fetched_at
        or datetime.now().isoformat(timespec="seconds")
    )

    temp_path = path.with_suffix(
        path.suffix + ".tmp"
    )

    data.to_pickle(temp_path)

    os.replace(temp_path, path)


def get_index_valuation_history_local(name_or_code, metric="PE"):
    """纯本地读取单指数 PE/PB 历史缓存；缓存过期也返回，绝不联网。

    返回 (history, meta)：
        history 为 DataFrame 或 None
        meta = {"status": "ok"|"missing"|"corrupt", "path": str,
                "fetched_at": str|None}
    """
    name, code = resolve_index(name_or_code)
    metric = _normalize_metric(metric)
    path = _cache_path(code, metric)

    if not path.exists():
        return None, {"status": "missing", "path": str(path)}

    try:
        history = pd.read_pickle(path)
    except Exception as exc:
        return None, {
            "status": "corrupt",
            "path": str(path),
            "error": f"{type(exc).__name__}: {exc}",
        }

    if not isinstance(history, pd.DataFrame) or history.empty:
        return None, {
            "status": "corrupt",
            "path": str(path),
            "error": "缓存内容不是有效的历史表",
        }

    return history, {
        "status": "ok",
        "path": str(path),
        "fetched_at": history.attrs.get("fetched_at"),
        "fresh": bool(_cache_is_fresh(history)),
    }


def _cache_is_fresh(history):
    """判断缓存是否仍在有效期内。"""
    if history is None or history.empty:
        return False

    fetched_at = history.attrs.get("fetched_at")

    if not fetched_at:
        return False

    try:
        fetched_time = datetime.fromisoformat(
            str(fetched_at)
        )
    except (ValueError, TypeError):
        return False

    return (
        datetime.now() - fetched_time
    ) < timedelta(hours=CACHE_TTL_HOURS)


# ============================================================
# 四、基础工具
# ============================================================

def _normalize_key(value):
    """统一名称和代码格式。"""
    return (
        str(value)
        .strip()
        .upper()
        .replace(" ", "")
        .replace("　", "")
        .replace(".", "")
    )



def resolve_index(name_or_code):
    """
    将指数名称或代码解析为：
        (标准名称, 标准代码)
    """
    query = str(name_or_code).strip()

    if not query:
        raise ValueError("指数名称或代码不能为空")

    key = _normalize_key(query)

    # 别名统一规范化后匹配，兼容带点号的代码。
    name = next(
        (
            alias_name
            for alias, alias_name in INDEX_ALIASES.items()
            if _normalize_key(alias) == key
        ),
        None,
    )

    if name is None:
        for index_name, index_code in INDEX_POOL.items():
            if _normalize_key(index_name) == key:
                name = index_name
                break

            if _normalize_key(index_code) == key:
                name = index_name
                break

    if name is None:
        supported = "、".join(INDEX_POOL)

        raise KeyError(
            f"暂不支持指数：{name_or_code}；"
            f"当前支持：{supported}"
        )

    return name, INDEX_POOL[name]



def _normalize_metric(metric):
    """统一 PE/PB 指标名称。"""
    key = str(metric).strip().upper()

    if key not in METRIC_MAP:
        raise ValueError(
            f"不支持的估值指标：{metric}；"
            "可选 PE、PB"
        )

    return key


def _to_float(value, default=np.nan):
    """安全转换浮点数。"""
    try:
        if value is None or value == "":
            return float(default)

        result = float(value)

        if not np.isfinite(result):
            return float(default)

        return result

    except (ValueError, TypeError):
        return float(default)


# ============================================================
# 五、接口请求
# ============================================================

def _request_history(code, metric, timeout=DEFAULT_TIMEOUT):
    """
    请求韭圈儿历史估值接口。

    返回接口原始 JSON。
    """
    metric = _normalize_metric(metric)

    params = {
        "code": code,
        "metric": METRIC_MAP[metric],
        "years2": str(API_YEARS),
    }

    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):

        try:
            response = requests.get(
                VALUATION_API_URL,
                params=params,
                headers=HEADERS,
                timeout=timeout,
            )

            response.raise_for_status()

            result = response.json()

            if not isinstance(result, dict):
                raise ValueError(
                    "接口返回结构异常：根节点不是字典"
                )

            series = result.get("series")

            if not isinstance(series, list):
                raise ValueError(
                    "接口未返回有效历史序列："
                    f"{result.get('message', result)}"
                )

            if not series:
                raise ValueError("接口返回空历史序列")

            return result

        except (
            requests.RequestException,
            ValueError,
            json.JSONDecodeError,
        ) as exc:

            last_error = exc

            if attempt < MAX_RETRIES:
                wait_seconds = attempt * 2

                print(
                    f"[指数估值] {code} {metric} "
                    f"请求第 {attempt} 次失败：{exc}；"
                    f"{wait_seconds} 秒后重试"
                )

                time.sleep(wait_seconds)

    raise RuntimeError(
        f"{code} {metric} 历史估值请求失败：{last_error}"
    )


# ============================================================
# 六、数据清洗与标准化
# ============================================================

def _normalize_history(raw, name, code, metric):
    """
    将接口返回的 series 转换为统一 DataFrame。

    必需字段：
        date
        value

    可选字段：
        close

    清洗规则：
        1. 日期无法识别的记录删除。
        2. 估值无法转换的记录删除。
        3. PE/PB 小于等于 0 的记录删除。
        4. 重复日期保留最后一条。
        5. 按日期升序排列。
    """
    metric = _normalize_metric(metric)

    rows = []

    for item in raw.get("series", []):

        if not isinstance(item, dict):
            continue

        date = pd.to_datetime(
            item.get("date"),
            errors="coerce",
        )

        value = _to_float(
            item.get("value")
        )

        close = _to_float(
            item.get("close")
        )

        if pd.isna(date):
            continue

        if not np.isfinite(value) or value <= 0:
            continue

        rows.append({
            "date": pd.Timestamp(date).normalize(),
            "value": value,
            "close": close,
        })

    if not rows:
        raise ValueError(
            f"{name} {metric} 清洗后没有有效记录"
        )

    history = pd.DataFrame(rows)

    history = history.sort_values(
        "date"
    )

    history = history.drop_duplicates(
        subset=["date"],
        keep="last",
    )

    history = history.reset_index(
        drop=True
    )

    history.insert(0, "metric", metric)
    history.insert(0, "index_code", code)
    history.insert(0, "name", name)

    return history[
        [
            "name",
            "index_code",
            "date",
            "metric",
            "value",
            "close",
        ]
    ]

def _calculate_valuation_stats(history):
    """
    统一计算历史估值统计指标。

    百分位口径：
        当前估值百分位 = 历史估值中小于等于当前值的比例 × 100

    分位数：
        P25、P50、P75 均使用同一批有效历史样本计算。
    """
    if history is None or history.empty:
        raise ValueError("历史估值数据为空")

    df = history.copy()

    df["date"] = pd.to_datetime(
        df["date"], errors="coerce"
    )
    df["value"] = pd.to_numeric(
        df["value"], errors="coerce"
    )

    df = (
        df.dropna(subset=["date", "value"])
        .sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )

    values = df["value"].to_numpy(dtype=float)

    if len(values) == 0:
        raise ValueError("没有有效估值样本")

    current = float(values[-1])

    return {
        "current": current,
        "p25": float(np.percentile(values, 25)),
        "p50": float(np.percentile(values, 50)),
        "p75": float(np.percentile(values, 75)),
        "percentile": float((values <= current).mean() * 100),
        "avg": float(values.mean()),
        "samples": int(len(values)),
        "start": df["date"].iloc[0],
        "end": df["date"].iloc[-1],
        "history": df,
    }

def _merge_history(old_history, new_history):
    """
    合并旧缓存和新历史数据。

    新数据优先，重复日期以新数据为准。
    """
    if old_history is None or old_history.empty:
        return new_history.copy()

    merged = pd.concat(
        [old_history, new_history],
        ignore_index=True,
    )

    merged["date"] = pd.to_datetime(
        merged["date"],
        errors="coerce",
    )

    merged["value"] = pd.to_numeric(
        merged["value"],
        errors="coerce",
    )

    merged["close"] = pd.to_numeric(
        merged["close"],
        errors="coerce",
    )

    merged = merged.dropna(
        subset=["date", "value"]
    )

    merged = merged[
        merged["value"] > 0
    ]

    merged = merged.sort_values(
        "date"
    )

    merged = merged.drop_duplicates(
        subset=["date"],
        keep="last",
    )

    merged = merged.reset_index(
        drop=True
    )

    return merged[
        [
            "name",
            "index_code",
            "date",
            "metric",
            "value",
            "close",
        ]
    ]


# ============================================================
# 七、获取历史数据：缓存优先 + 失败回退
# ============================================================

def get_index_valuation_history(
    name_or_code,
    metric="PE",
    years=DEFAULT_YEARS,
    timeout=DEFAULT_TIMEOUT,
    force_refresh=False,
    allow_stale=True,
):
    """
    获取单个指数的每日 PE/PB 历史序列。

    参数：
        name_or_code:
            指数名称或代码。

        metric:
            PE 或 PB。

        years:
            为兼容原模块保留。
            当前接口实际返回范围不受 years 控制。

        timeout:
            请求超时时间。

        force_refresh:
            True 时强制请求接口。

        allow_stale:
            接口失败时是否允许使用旧缓存。

    返回字段：
        name
        index_code
        date
        metric
        value
        close
        p25
        p75
    """
    name, code = resolve_index(
        name_or_code
    )

    metric = _normalize_metric(metric)

    path = _cache_path(
        code,
        metric,
    )

    cached = _read_cache(path)

    # 1. 缓存有效且不要求强制刷新，直接使用。
    if (
        cached is not None
        and not force_refresh
        and _cache_is_fresh(cached)
    ):
        history = cached.copy()

        print(
            f"[指数估值缓存] {name} {metric}："
            f"命中缓存 {len(history)} 条"
        )

    else:
        # 2. 缓存过期或不存在，请求接口。
        try:
            print(
                f"[指数估值] 正在更新 "
                f"{name} {metric} 历史数据..."
            )

            raw = _request_history(
                code,
                metric,
                timeout=timeout,
            )

            new_history = _normalize_history(
                raw,
                name,
                code,
                metric,
            )

            # 合并历史缓存与本轮新数据。
            history = _merge_history(
                cached,
                new_history,
            )

            # 只有接口成功且清洗后有数据才写缓存。
            _write_cache(
                path,
                history,
            )

            print(
                f"[指数估值] {name} {metric} 更新成功："
                f"本轮 {len(new_history)} 条，"
                f"缓存合并后 {len(history)} 条，"
                f"范围 {history['date'].min():%Y-%m-%d} "
                f"至 {history['date'].max():%Y-%m-%d}"
            )

        except Exception as exc:

            if (
                allow_stale
                and cached is not None
                and not cached.empty
            ):
                history = cached.copy()

                print(
                    f"[指数估值] {name} {metric} 更新失败，"
                    f"回退到本地缓存：{exc}"
                )

            else:
                raise RuntimeError(
                    f"{name} {metric} 获取失败，"
                    f"且没有可用缓存：{exc}"
                ) from exc

    # 3. 统一日期和数值格式。
    history = history.copy()

    history["date"] = pd.to_datetime(
        history["date"],
        errors="coerce",
    )

    history["value"] = pd.to_numeric(
        history["value"],
        errors="coerce",
    )

    history["close"] = pd.to_numeric(
        history["close"],
        errors="coerce",
    )

    history = history.dropna(
        subset=["date", "value"]
    )

    history = history[
        history["value"] > 0
    ]

    history = history.sort_values(
        "date"
    )

    history = history.drop_duplicates(
        subset=["date"],
        keep="last",
    ).reset_index(drop=True)

    if history.empty:
        raise ValueError(
            f"{name} {metric} 没有可用历史数据"
        )

    # 4. 本地计算历史25%、75%分位。
    values = history["value"].to_numpy(
        dtype=float
    )

    p25, p75 = np.percentile(
        values,
        [25, 75],
    )

    history["p25"] = float(p25)
    history["p75"] = float(p75)

    # ========================================================
    # 标记历史回溯数据
    # ========================================================

    official_date = INDEX_METADATA.get(
        code, {}
    ).get("official_date")

    if official_date:
        official_date = pd.Timestamp(official_date)

        history["official_date"] = official_date

        history["is_backfilled"] = (
            pd.to_datetime(history["date"]) < official_date
        )
    else:
        history["official_date"] = pd.NaT
        history["is_backfilled"] = False
        
    return history[
        [
            "name",
            "index_code",
            "date",
            "metric",
            "value",
            "close",
            "p25",
            "p75",
            "official_date",
            "is_backfilled",
        ]
    ]


# ============================================================
# 八、单个指数估值汇总
# ============================================================

def get_index_valuation(
    name_or_code,
    years=DEFAULT_YEARS,
    timeout=DEFAULT_TIMEOUT,
    force_refresh=False,
    allow_stale=True,
):
    """
    获取单个指数 PE/PB 汇总。

    PE/PB 分别统计样本数和历史日期，
    不再共用一个 samples 字段覆盖彼此。
    """
    name, code = resolve_index(name_or_code)

    row = {
        "name": name,
        "index_code": code,
    }

    official_date_str = INDEX_METADATA.get(
        code, {}
    ).get("official_date")

    official_date = (
        pd.Timestamp(official_date_str)
        if official_date_str else None
    )

    full_stats = {}
    official_stats = {}
    full_date_sets = []
    official_date_sets = []

    # ========================================================
    # 分别计算 PE / PB
    # ========================================================

    for metric in ("PE", "PB"):

        history = get_index_valuation_history(
    code,
    metric=metric,
    years=years,
    timeout=timeout,
    force_refresh=force_refresh,
    allow_stale=allow_stale,
)

        stats = _calculate_valuation_stats(history)

        full_stats[metric] = stats
        full_date_sets.append(
            set(stats["history"]["date"])
        )

        row[metric] = round(stats["current"], 4)
        row[f"{metric}_p25"] = round(stats["p25"], 4)
        row[f"{metric}_p50"] = round(stats["p50"], 4)
        row[f"{metric}_p75"] = round(stats["p75"], 4)
        row[f"{metric}_percentile"] = round(
            stats["percentile"], 2
        )
        row[f"{metric}_avg"] = round(stats["avg"], 4)

        # ----------------------------------------------------
        # 正式发布后历史统计
        # ----------------------------------------------------

        if official_date is not None:

            official_history = history[
                pd.to_datetime(history["date"]) >= official_date
            ].copy()

            if official_history.empty:
                raise ValueError(
                    f"{name} {metric} 在正式发布日期 "
                    f"{official_date.date()} 之后没有有效数据"
                )

            official = _calculate_valuation_stats(
                official_history
            )

            official_stats[metric] = official
            official_date_sets.append(
                set(official["history"]["date"])
            )

            row[f"{metric}_official"] = round(
                official["current"], 4
            )
            row[f"{metric}_official_p25"] = round(
                official["p25"], 4
            )
            row[f"{metric}_official_p50"] = round(
                official["p50"], 4
            )
            row[f"{metric}_official_p75"] = round(
                official["p75"], 4
            )
            row[f"{metric}_official_percentile"] = round(
                official["percentile"], 2
            )
            row[f"{metric}_official_avg"] = round(
                official["avg"], 4
            )

        else:
            official_stats[metric] = None

            for suffix in (
                "official",
                "official_p25",
                "official_p50",
                "official_p75",
                "official_percentile",
                "official_avg",
            ):
                row[f"{metric}_{suffix}"] = np.nan

    # ========================================================
    # 完整历史日期范围：使用 PE/PB 实际交集
    # ========================================================

    common_dates = (
        set.intersection(*full_date_sets)
        if full_date_sets else set()
    )

    if common_dates:
        common_dates = sorted(common_dates)

        row["history_start"] = common_dates[0].date()
        row["history_end"] = common_dates[-1].date()
        row["samples"] = len(common_dates)
    else:
        row["history_start"] = None
        row["history_end"] = None
        row["samples"] = 0

    row["valuation_date"] = min(
        full_stats["PE"]["end"],
        full_stats["PB"]["end"],
    ).date()

    # ========================================================
    # 正式发布后日期范围：使用 PE/PB 实际交集
    # ========================================================

    row["official_date"] = (
        official_date.date() if official_date is not None else None
    )

    if official_date is not None and official_date_sets:

        common_official_dates = set.intersection(
            *official_date_sets
        )

        if common_official_dates:
            common_official_dates = sorted(
                common_official_dates
            )

            row["official_history_start"] = (
                common_official_dates[0].date()
            )
            row["official_history_end"] = (
                common_official_dates[-1].date()
            )
            row["official_samples"] = len(
                common_official_dates
            )
        else:
            row["official_history_start"] = None
            row["official_history_end"] = None
            row["official_samples"] = 0

    else:
        row["official_history_start"] = None
        row["official_history_end"] = None
        row["official_samples"] = np.nan

    return pd.DataFrame(
        [row],
        columns=SUMMARY_COLUMNS,
    )


# ============================================================
# 九、批量获取八大指数
# ============================================================

def get_all_index_valuations(
    years=DEFAULT_YEARS,
    timeout=DEFAULT_TIMEOUT,
    force_refresh=False,
    allow_stale=True,
    continue_on_error=True,
):
    """
    批量获取八大指数估值。

    默认某个指数失败时继续处理其他指数，
    避免单个指数接口异常导致整个看板无法使用。

    continue_on_error=False 时，遇到错误直接抛出异常。
    """
    frames = []

    for index_name in INDEX_POOL:

        print(
            f"\n[指数估值] "
            f"开始处理 {index_name}"
        )

        try:
            result = get_index_valuation(
                index_name,
                years=years,
                timeout=timeout,
                force_refresh=force_refresh,
                allow_stale=allow_stale,
            )

            frames.append(result)

        except Exception as exc:

            print(
                f"[指数估值] {index_name} 处理失败：{exc}"
            )

            if not continue_on_error:
                raise

    if not frames:
        return pd.DataFrame(
            columns=SUMMARY_COLUMNS
        )

    return pd.concat(
        frames,
        ignore_index=True,
    )


# ============================================================
# 十、批量获取全部历史序列
# ============================================================

def get_all_index_valuation_histories(
    metrics=("PE", "PB"),
    timeout=DEFAULT_TIMEOUT,
    force_refresh=False,
    allow_stale=True,
    continue_on_error=True,
):
    """
    批量获取八个指数的 PE/PB 历史序列。

    返回：
        dict

    示例：
        {
            "沪深300_PE": DataFrame,
            "沪深300_PB": DataFrame,
            ...
        }
    """
    result = {}

    for index_name in INDEX_POOL:

        for metric in metrics:

            metric = _normalize_metric(
                metric
            )

            key = f"{index_name}_{metric}"

            try:
                result[key] = (
                    get_index_valuation_history(
                        index_name,
                        metric=metric,
                        timeout=timeout,
                        force_refresh=force_refresh,
                        allow_stale=allow_stale,
                    )
                )

            except Exception as exc:

                print(
                    f"[指数估值] {key} 获取失败：{exc}"
                )

                if not continue_on_error:
                    raise

    return result


# ============================================================
# 十一、缓存管理
# ============================================================

def clear_index_valuation_cache(
    name_or_code=None,
    metric=None,
):
    """
    清理估值缓存。

    用法：
        clear_index_valuation_cache()
            清理全部指数全部指标缓存。

        clear_index_valuation_cache("沪深300")
            清理沪深300 PE/PB。

        clear_index_valuation_cache("沪深300", "PE")
            只清理沪深300 PE。
    """
    _ensure_cache_dir()

    if name_or_code is None:
        targets = list(
            HISTORY_CACHE_DIR.glob("*.pkl")
        )

    else:
        _, code = resolve_index(
            name_or_code
        )

        if metric is None:
            targets = [
                _cache_path(code, "PE"),
                _cache_path(code, "PB"),
            ]
        else:
            targets = [
                _cache_path(
                    code,
                    _normalize_metric(metric),
                )
            ]

    deleted = 0

    for path in targets:
        if path.exists():
            path.unlink()
            deleted += 1

    print(
        f"[指数估值缓存] 已清理 {deleted} 个缓存文件"
    )

    return deleted


def get_index_valuation_cache_info():
    """
    查看本地估值缓存情况。

    返回：
        pandas.DataFrame
    """
    _ensure_cache_dir()

    rows = []

    for path in sorted(
        HISTORY_CACHE_DIR.glob("*.pkl")
    ):
        try:
            history = pd.read_pickle(path)

            if history is None or history.empty:
                continue

            rows.append({
                "cache_file": path.name,
                "records": len(history),
                "start_date": pd.to_datetime(
                    history["date"]
                ).min().date(),
                "end_date": pd.to_datetime(
                    history["date"]
                ).max().date(),
                "fetched_at": history.attrs.get(
                    "fetched_at"
                ),
                "size_kb": round(
                    path.stat().st_size / 1024,
                    2,
                ),
            })

        except Exception as exc:
            print(
                f"[指数估值缓存] 检查失败 "
                f"{path.name}：{exc}"
            )

    return pd.DataFrame(rows)


# ============================================================
# 十二、命令行测试入口
# ============================================================

if __name__ == "__main__":

    print("=" * 65)
    print("八大指数 PE/PB 历史估值测试")
    print("=" * 65)

    summary = get_all_index_valuations(
        force_refresh=False,
        allow_stale=True,
        continue_on_error=True,
    )

    if not summary.empty:
        print("\n估值汇总：")
        print(
            summary.to_string(
                index=False
            )
        )

        output_dir = (
            PROJECT_ROOT
            / "output"
            / "index_valuation_test"
        )

        output_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        summary.to_csv(
            output_dir / "valuation_summary.csv",
            index=False,
            encoding="utf-8-sig",
        )

        print(
            f"\n汇总文件已保存："
            f"{output_dir / 'valuation_summary.csv'}"
        )

    print("\n缓存情况：")

    cache_info = get_index_valuation_cache_info()

    if not cache_info.empty:
        print(
            cache_info.to_string(
                index=False
            )
        )
    else:
        print("当前没有可用缓存。")
