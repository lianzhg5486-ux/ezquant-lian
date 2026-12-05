"""
#指数估值历史抓取（PE / PB / 10 年百分位）
========================================

#数据源：韭圈儿 funddb 公开接口
    https://funddb.cn/site/index
    https://ai2.jiucaishuo.com/api/index-valuation/history

#与 ezquant.valuation 的区别：
    valuation.py     —— 蛋卷基金，只有当前估值快照，数据源自带的百分位
    index_valuation  —— 韭圈儿，可取近 N 年每日 PE/PB 序列，
                        25% / 75% 分位由本地按序列计算

默认指数：
    沪深300  000300.SH
    创业板指  399006.SZ
    中证1000  000852.SH

默认窗口：近 10 年（接口参数 years2=10）。

输出中的“当前百分位”与该数据源口径一致：
    历史值中严格小于当前值的比例 × 100
"""
#唯一的外部依赖是韭圈儿这个公开接口，如果它以后改版，调整 VALUATION_API_URL 和请求参数即可
import time
from functools import lru_cache

import numpy as np
import pandas as pd
import requests


# ============================================================
# 配置
# ============================================================

VALUATION_API_URL = (
    "https://ai2.jiucaishuo.com/api/index-valuation/history"
)

DEFAULT_YEARS = 10
DEFAULT_TIMEOUT = 20
MAX_RETRIES = 3

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://funddb.cn/",
    "Accept": "application/json, text/plain, */*",
}

INDEX_POOL = {
    "沪深300": "000300.SH",
    "创业板指": "399006.SZ",
    "中证1000": "000852.SH",
}

# 项目中常见的简称 / 代码写法 -> 标准名称
INDEX_ALIASES = {
    "沪深300": "沪深300",
    "沪深300指数": "沪深300",
    "000300": "沪深300",
    "SH000300": "沪深300",
    "000300.SH": "沪深300",

    "创业板": "创业板指",
    "创业板指": "创业板指",
    "创业板指数": "创业板指",
    "399006": "创业板指",
    "SZ399006": "创业板指",
    "399006.SZ": "创业板指",

    "中证1000": "中证1000",
    "中证1000指数": "中证1000",
    "000852": "中证1000",
    "SH000852": "中证1000",
    "000852.SH": "中证1000",
}

METRIC_MAP = {
    "PE": "pe",
    "PB": "pb",
}

SUMMARY_COLUMNS = [
    "name",
    "index_code",
    "valuation_date",
    "PE",
    "PE_p25",
    "PE_p75",
    "PE_percentile",
    "PE_avg",
    "PB",
    "PB_p25",
    "PB_p75",
    "PB_percentile",
    "PB_avg",
    "history_start",
    "history_end",
    "samples",
]


# ============================================================
# 基础工具
# ============================================================

def _normalize_key(value):
    """去掉空格、点号并统一大小写，用于名称/代码匹配。"""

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
    将指数名称或代码解析为 (标准名称, 标准代码)。

    支持：
        "沪深300" / "沪深300指数" / "000300" / "SH000300" / "000300.SH"
        "创业板" / "创业板指" / "399006" / "SZ399006" / "399006.SZ"
        "中证1000" / "000852" / "SH000852" / "000852.SH"

    未知指数直接抛 KeyError，避免静默抓错数据。
    """

    query = str(name_or_code).strip()

    if not query:
        raise ValueError("指数名称或代码不能为空")

    key = _normalize_key(query)

    # 1. 别名精确匹配
    name = INDEX_ALIASES.get(key)

    # 2. 标准名称匹配
    if name is None:
        for index_name in INDEX_POOL:
            if _normalize_key(index_name) == key:
                name = index_name
                break

    # 3. 标准代码匹配（兼容不带后缀的写法）
    if name is None:
        for index_name, index_code in INDEX_POOL.items():
            if _normalize_key(index_code) == key:
                name = index_name
                break

    if name is None:
        supported = "、".join(INDEX_POOL)
        raise KeyError(
            f"暂不支持指数：{name_or_code}；当前支持 {supported}"
        )

    return name, INDEX_POOL[name]


def _normalize_metric(metric):
    """统一 PE / PB 指标名称。"""

    key = str(metric).strip().upper()

    if key not in METRIC_MAP:
        raise ValueError(
            f"不支持的估值指标：{metric}；可选 PE、PB"
        )

    return key


def _to_float(value, default=np.nan):
    """安全转换数值。"""

    try:
        if value is None or value == "":
            return float(default)
        return float(value)
    except (ValueError, TypeError):
        return float(default)


# ============================================================
# 请求接口
# ============================================================

@lru_cache(maxsize=64)
def _fetch_history_raw(code, metric_key, years, timeout):
    """
    请求原始历史数据，并做进程内缓存。

    返回接口原始 dict；网络失败时重试。
    """

    params = {
        "code": code,
        "metric": metric_key,
        "years2": str(years),
    }

    last_error = None

    for attempt in range(MAX_RETRIES):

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
                raise ValueError("接口返回结构异常：根节点不是字典")

            if not isinstance(result.get("series"), list):
                raise ValueError(
                    f"接口未返回历史序列：{result.get('message', result)}"
                )

            return result

        except (requests.RequestException, ValueError) as e:
            last_error = e
            if attempt < MAX_RETRIES - 1:
                time.sleep(attempt + 1)

    raise RuntimeError(
        f"指数估值接口请求失败（{code} {metric_key}）：{last_error}"
    )


# ============================================================
# 历史序列
# ============================================================

def get_index_valuation_history(
    name_or_code,
    metric="PE",
    years=DEFAULT_YEARS,
    timeout=DEFAULT_TIMEOUT,
):
    """
    获取单个指数的每日估值历史。

    参数：
        name_or_code:
            指数名称或代码，见 resolve_index。
        metric:
            "PE" 或 "PB"。
        years:
            回溯年数，默认 10。
        timeout:
            请求超时时间（秒）。

    返回：
        pandas.DataFrame，列：
            name        指数名称
            index_code  指数代码
            date        日期
            metric      指标（PE / PB）
            value       当日估值
            close       当日指数收盘价
            p25         区间 25% 分位（每行相同）
            p75         区间 75% 分位（每行相同）
    """

    name, code = resolve_index(name_or_code)
    metric_name = _normalize_metric(metric)
    metric_key = METRIC_MAP[metric_name]

    raw = _fetch_history_raw(code, metric_key, years, timeout)

    rows = []

    for item in raw["series"]:

        if not isinstance(item, dict):
            continue

        date = pd.to_datetime(item.get("date"), errors="coerce")
        value = _to_float(item.get("value"))

        if pd.isna(date) or np.isnan(value):
            continue

        rows.append({
            "date": date,
            "value": value,
            "close": _to_float(item.get("close")),
        })

    if not rows:
        raise ValueError(f"{name} 的 {metric_name} 历史数据为空")

    history = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)

    values = history["value"].to_numpy(dtype=float)
    p25, p75 = np.percentile(values, [25, 75])

    history.insert(0, "metric", metric_name)
    history.insert(0, "index_code", code)
    history.insert(0, "name", name)
    history["p25"] = float(p25)
    history["p75"] = float(p75)

    return history[
        ["name", "index_code", "date", "metric", "value", "close", "p25", "p75"]
    ]


# ============================================================
# 单个指数估值汇总
# ============================================================

def get_index_valuation(
    name_or_code,
    years=DEFAULT_YEARS,
    timeout=DEFAULT_TIMEOUT,
):
    """
    获取单个指数的 PE / PB 当前值与近 N 年分位。

    返回：
        pandas.DataFrame（单行），列：
            name              指数名称
            index_code        指数代码
            valuation_date    估值日期
            PE / PB           当前市盈率 / 市净率
            PE_p25 / PB_p25   25% 分位
            PE_p75 / PB_p75   75% 分位
            PE_percentile     当前 PE 所处百分位（%）
            PB_percentile     当前 PB 所处百分位（%）
            PE_avg / PB_avg   区间均值
            history_start     历史起始日期
            history_end       历史结束日期
            samples           历史样本数
    """

    name, code = resolve_index(name_or_code)

    row = {
        "name": name,
        "index_code": code,
    }

    for metric in ("PE", "PB"):

        history = get_index_valuation_history(
            code,
            metric=metric,
            years=years,
            timeout=timeout,
        )

        values = history["value"].to_numpy(dtype=float)
        current = float(values[-1])

        p25, p75 = np.percentile(values, [25, 75])
        percentile = float((values < current).mean() * 100)

        row[metric] = round(current, 4)
        row[f"{metric}_p25"] = round(float(p25), 4)
        row[f"{metric}_p75"] = round(float(p75), 4)
        row[f"{metric}_percentile"] = round(percentile, 2)
        row[f"{metric}_avg"] = round(float(values.mean()), 4)

        row["valuation_date"] = history["date"].iloc[-1].date()
        row["history_start"] = history["date"].iloc[0].date()
        row["history_end"] = history["date"].iloc[-1].date()
        row["samples"] = int(len(values))

    return pd.DataFrame([row], columns=SUMMARY_COLUMNS)


# ============================================================
# 批量获取
# ============================================================

def get_all_index_valuations(
    years=DEFAULT_YEARS,
    timeout=DEFAULT_TIMEOUT,
):
    """
    批量获取沪深300、创业板指、中证1000 的估值汇总。

    返回：
        pandas.DataFrame，结构与 get_index_valuation 相同。
    """

    frames = [
        get_index_valuation(
            name,
            years=years,
            timeout=timeout,
        )
        for name in INDEX_POOL
    ]

    return pd.concat(frames, ignore_index=True)
