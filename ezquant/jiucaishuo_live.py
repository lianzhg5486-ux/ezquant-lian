"""韭圈儿性价比看板实时估值与回撤数据。"""

import json
import math
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd
import requests


API_BASE_URL = "https://ai2.jiucaishuo.com/api"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://funddb.cn/",
    "Accept": "application/json",
}

# 本地快照缓存：看板只读，采集程序写入。
CACHE_DIR = (
    Path(__file__).resolve().parents[1] / "output" / "jiucaishuo_cache"
)
VALUATION_CACHE_PATH = CACHE_DIR / "valuations.json"


class JiucaishuoCacheError(RuntimeError):
    """本地韭圈儿快照缺失、损坏或不可用。"""


def _performance_cache_path(period):
    return CACHE_DIR / f"performance_{period}.json"


def _read_json_cache(path):
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        data = payload.get("data")
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError) as exc:
        print(f"[韭圈儿缓存] 读取失败 {path.name}：{exc}")
        return None


def _write_json_cache(path, data):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "fetched_at": pd.Timestamp.now().isoformat(timespec="seconds"),
        "data": data,
    }
    temp_path = path.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )
    temp_path.replace(path)

VALUATION_BOARD_COLUMNS = [
    "指数",
    "代码",
    "数据来源",
    "ETF",
    "估值状态",
    "估值区间",
    "估值日期",
    "数据滞后",
    "估值不足10年",
    "PE",
    "PE百分位",
    "PB",
    "PB百分位",
    "股息率",
    "ROE",
    "当前回撤",
    "窗口最大回撤",
    "回撤区间",
    "PE评分",
    "PB评分",
    "估值评分",
    "回撤评分",
    "总评分",
    "评分档位",
]

VALUE_BOARD_ADDITIONAL_INDEXES = {
    "证券公司": "399975.SZ",
    "中概互联50": "H30533.CSI",
    "养老产业": "399812.SZ",
    "新能源车": "399417.SZ",
    "恒生科技": "HSTECH.HI",
    "中证医疗": "399989.SZ",
    "中证全指": "000985.CSI",
    "主要消费": "000932.SH",
    "科技龙头": "931087.CSI",
    "万得全A(除金融、石油石化)": "881003.WI",
}

VALUE_BOARD_DISPLAY_CODES = {
    "证券公司": "SZ399975",
    "中概互联50": "CSIH30533",
    "养老产业": "SZ399812",
    "新能源车": "SZ399417",
    "恒生科技": "HKHSTECH",
    "创业板": "SZ399006",
    "中证医疗": "SZ399989",
    "沪深300": "SH000300",
    "中证全指": "000985",
    "主要消费": "SH000932",
    "科技龙头": "CSI931087",
    "中证1000": "SH000852",
    "万得全A(除金融、石油石化)": "881003.WI",
}


def normalize_index_code(code):
    normalized = str(code).strip().upper().replace(".", "")
    for prefix in ("SH", "SZ", "CSI", "HK"):
        if normalized.startswith(prefix) and len(normalized) > len(prefix):
            return normalized[len(prefix):]
    for suffix in ("SH", "SZ", "CSI", "HI", "WI"):
        if normalized.endswith(suffix) and len(normalized) > len(suffix):
            return normalized[:-len(suffix)]
    return normalized


def _request_json(path, params=None, timeout=15):
    url = f"{API_BASE_URL}/{path}"
    try:
        response = requests.get(
            url,
            params=params,
            headers=HEADERS,
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(
            f"韭圈儿接口请求失败（{path}）：{exc}"
        ) from exc

    if not isinstance(payload, dict):
        raise ValueError(f"韭圈儿接口返回结构异常（{path}）")

    return payload


def get_jiucaishuo_index_valuations(index_codes, timeout=15, local_only=False):
    """获取指定指数的韭圈儿实时估值快照，结果按标准化代码索引。

    local_only=True 时只读本地快照，绝不联网；缓存缺失即报错。
    """
    target_codes = {
        normalize_index_code(code)
        for code in index_codes
    }
    if not target_codes:
        return {}

    if local_only:
        cached = _read_json_cache(VALUATION_CACHE_PATH)
        if cached is None:
            raise JiucaishuoCacheError(
                f"韭圈儿估值本地缓存缺失或已损坏：{VALUATION_CACHE_PATH}。"
                "请先运行数据更新程序补齐缓存。"
            )
        return {
            code: row
            for code, row in cached.items()
            if code in target_codes
        }

    categories_payload = _request_json(
        "index-valuation/categories",
        timeout=timeout,
    )
    categories = categories_payload.get("categories")
    if not isinstance(categories, list) or not categories:
        raise ValueError("韭圈儿未返回有效估值分类")

    valuations = {}
    for category in categories:
        if not isinstance(category, dict) or not category.get("key"):
            raise ValueError("韭圈儿估值分类结构异常")

        payload = _request_json(
            "index-valuation",
            params={"category": category["key"]},
            timeout=timeout,
        )
        rows = payload.get("rows")
        if not isinstance(rows, list):
            raise ValueError(
                f"韭圈儿估值分类 {category['key']} 未返回 rows"
            )

        for row in rows:
            if not isinstance(row, dict):
                continue

            code = normalize_index_code(row.get("code", ""))
            if code not in target_codes:
                continue

            previous = valuations.get(code)
            candidate_rank = (
                not bool(row.get("stale", False)),
                str(row.get("update_time") or ""),
            )
            previous_rank = (
                not bool(previous.get("stale", False)),
                str(previous.get("update_time") or ""),
            ) if previous else None
            if previous is None or candidate_rank > previous_rank:
                valuations[code] = row

        if target_codes.issubset(valuations):
            break

    if valuations:
        merged = dict(_read_json_cache(VALUATION_CACHE_PATH) or {})
        merged.update(valuations)
        _write_json_cache(VALUATION_CACHE_PATH, merged)

    return valuations


def get_jiucaishuo_performance(code, period="y10", timeout=15, local_only=False):
    """获取指定周期的表现序列，并提取最新一日回撤。

    local_only=True 时只读本地快照，绝不联网；缓存缺失即报错。
    """
    cache_path = _performance_cache_path(period)
    normalized = normalize_index_code(code)

    if local_only:
        cached = _read_json_cache(cache_path)
        if not cached or normalized not in cached:
            raise JiucaishuoCacheError(
                f"韭圈儿回撤本地缓存缺少 {code}（周期 {period}）："
                f"{cache_path}。请先运行数据更新程序补齐缓存。"
            )
        payload = cached[normalized]
    else:
        payload = _request_json(
            "index-valuation/performance",
            params={"code": code, "period": period},
            timeout=timeout,
        )

        cached = dict(_read_json_cache(cache_path) or {})
        cached[normalized] = payload
        _write_json_cache(cache_path, cached)

    if payload.get("period") != period:
        raise ValueError(
            f"韭圈儿返回的回撤周期不匹配："
            f"请求 {period}，返回 {payload.get('period')}"
        )

    series = payload.get("series")
    if (
        payload.get("has_data") is False
        or not isinstance(series, list)
        or not series
        or not isinstance(series[-1], dict)
    ):
        raise ValueError(f"韭圈儿未返回 {code} 的回撤序列")

    try:
        current_drawdown = float(series[-1]["drawdown"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"韭圈儿回撤序列缺少有效的当前回撤：{code}"
        ) from exc

    if not math.isfinite(current_drawdown):
        raise ValueError(f"韭圈儿返回了无效的当前回撤：{code}")

    return {
        "current_drawdown": current_drawdown,
        "max_drawdown": payload.get("max_drawdown"),
        "period": payload.get("period"),
        "start": payload.get("start"),
        "end": payload.get("end"),
    }


def _to_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return np.nan
    return number if math.isfinite(number) else np.nan


def _positive_number(value):
    number = _to_number(value)
    return number if pd.notna(number) and number > 0 else np.nan


def _percentile(value, multiplier=1):
    number = _to_number(value)
    if pd.isna(number):
        return np.nan

    number *= multiplier
    return number if 0 <= number <= 100 else np.nan


def _choose_percentile(primary, fallback, primary_source):
    primary = _percentile(primary)
    fallback = _percentile(fallback, multiplier=100)

    if primary_source == "蛋卷":
        if pd.notna(fallback):
            return fallback, "蛋卷"
        if pd.notna(primary):
            return primary, "韭圈儿"
    else:
        if pd.notna(primary):
            return primary, "韭圈儿"
        if pd.notna(fallback):
            return fallback, "蛋卷"

    return np.nan, None


def merge_valuation_sources(
    index_pool,
    jiucaishuo_valuations,
    danjuan_valuations,
    display_codes=None,
):
    """韭圈儿优先，缺少有效指标时按代码用蛋卷快照补齐。"""
    merged = {}
    danjuan = danjuan_valuations
    if not isinstance(danjuan, pd.DataFrame):
        danjuan = pd.DataFrame()

    for name, code in index_pool.items():
        normalized_code = normalize_index_code(code)
        jiucai = dict(jiucaishuo_valuations.get(normalized_code) or {})
        eggroll = {}
        if not danjuan.empty and {"index_code", "PE"}.issubset(danjuan.columns):
            matches = danjuan[
                danjuan["index_code"].map(normalize_index_code)
                == normalized_code
            ]
            if not matches.empty:
                eggroll = matches.iloc[0].to_dict()

        used_sources = set()

        def choose_positive(primary, fallback):
            primary_value = _positive_number(primary)
            if pd.notna(primary_value):
                used_sources.add("韭圈儿")
                return primary_value, "韭圈儿"

            fallback_value = _positive_number(fallback)
            if pd.notna(fallback_value):
                used_sources.add("蛋卷")
                return fallback_value, "蛋卷"

            return np.nan, None

        pe, pe_source = choose_positive(
            jiucai.get("pe"), eggroll.get("PE")
        )
        pb, pb_source = choose_positive(
            jiucai.get("pb"), eggroll.get("PB")
        )
        pe_pct, pe_pct_source = (
            _choose_percentile(
                jiucai.get("pe_pct"),
                eggroll.get("PE_percentile"),
                pe_source,
            )
            if pe_source
            else (np.nan, None)
        )
        pb_pct, pb_pct_source = (
            _choose_percentile(
                jiucai.get("pb_pct"),
                eggroll.get("PB_percentile"),
                pb_source,
            )
            if pb_source
            else (np.nan, None)
        )
        if pe_pct_source:
            used_sources.add(pe_pct_source)
        if pb_pct_source:
            used_sources.add(pb_pct_source)

        dividend_yield, dividend_source = choose_positive(
            jiucai.get("xilv"),
            _to_number(eggroll.get("dividend_yield")) * 100,
        )
        roe, roe_source = choose_positive(
            jiucai.get("roe"), eggroll.get("ROE")
        )
        if dividend_source:
            used_sources.add(dividend_source)
        if roe_source:
            used_sources.add(roe_source)

        if used_sources == {"韭圈儿"}:
            data_source = "韭圈儿"
        elif used_sources == {"蛋卷"}:
            data_source = "蛋卷"
        elif used_sources:
            data_source = "韭圈儿 + 蛋卷补缺"
        else:
            data_source = "—"

        if pe_source == "韭圈儿" or pb_source == "韭圈儿":
            status = jiucai.get("desc")
        else:
            status = {
                "low": "低估",
                "mid": "中性",
                "high": "高估",
            }.get(str(eggroll.get("valuation_status") or "").lower())

        valuation = {
            **jiucai,
            "code": jiucai.get("code") or eggroll.get("index_code") or code,
            "display_code": (display_codes or {}).get(name),
            "data_source": data_source,
            "jiucaishuo_available": bool(jiucai),
            "pe": pe,
            "pe_pct": pe_pct,
            "pb": pb,
            "pb_pct": pb_pct,
            "xilv": dividend_yield,
            "roe": roe,
            "desc": status,
            "update_time": (
                jiucai.get("update_time")
                or eggroll.get("valuation_date")
            ),
        }
        merged[normalized_code] = valuation

    return merged


def build_jiucaishuo_valuation_board(
    index_pool: Mapping[str, str],
    etf_pools: Mapping[str, Mapping[str, str]],
    valuations: Mapping[str, Mapping[str, Any]],
    performances: Mapping[str, Mapping[str, Any]],
):
    """整理韭圈儿估值与回撤快照，百分位和股息率保留接口百分数口径。"""
    rows = []
    for name, code in index_pool.items():
        normalized_code = normalize_index_code(code)
        valuation = valuations.get(normalized_code)
        performance = performances.get(normalized_code)

        insufficient = bool(
            valuation and valuation.get("insufficient") is True
        )
        start_date = (
            str(valuation.get("start_date") or "").strip()
            if valuation
            else ""
        )
        if (
            valuation
            and valuation.get("jiucaishuo_available") is False
            and valuation.get("data_source") == "蛋卷"
        ):
            valuation_period = "蛋卷口径"
        elif insufficient:
            valuation_period = (
                f"自 {start_date}" if start_date else "不足10年"
            )
        else:
            valuation_period = "近10年"

        roe = _to_number(valuation.get("roe")) if valuation else np.nan
        pe_score = _score_percentile(
            valuation.get("pe_pct") if valuation else np.nan
        )
        pb_score = _score_percentile(
            valuation.get("pb_pct") if valuation else np.nan
        )
        drawdown_score = _score_drawdown(
            performance.get("current_drawdown")
            if performance
            else np.nan,
            performance.get("max_drawdown")
            if performance
            else np.nan
        )
        valuation_score = _valuation_score(pe_score, pb_score)
        total_score = _total_score(valuation_score, drawdown_score)
        rows.append({
            "指数": name,
            "代码": (
                valuation.get("display_code")
                or valuation.get("code", code)
                if valuation
                else code
            ),
            "数据来源": (
                valuation.get("data_source", "韭圈儿")
                if valuation
                else "—"
            ),
            "ETF": list(etf_pools.get(name, {}).values()),
            "估值状态": valuation.get("desc") if valuation else None,
            "估值区间": valuation_period if valuation else "—",
            "估值日期": valuation.get("update_time") if valuation else None,
            "数据滞后": (
                valuation.get("stale") is True if valuation else False
            ),
            "估值不足10年": insufficient,
            "PE": _to_number(valuation.get("pe")) if valuation else np.nan,
            "PE百分位": (
                _to_number(valuation.get("pe_pct"))
                if valuation
                else np.nan
            ),
            "PB": _to_number(valuation.get("pb")) if valuation else np.nan,
            "PB百分位": (
                _to_number(valuation.get("pb_pct"))
                if valuation
                else np.nan
            ),
            "股息率": (
                _to_number(valuation.get("xilv"))
                if valuation
                else np.nan
            ),
            "ROE": roe * 100 if pd.notna(roe) else np.nan,
            "当前回撤": (
                _to_number(performance.get("current_drawdown"))
                if performance
                else np.nan
            ),
            "窗口最大回撤": (
                _to_number(performance.get("max_drawdown"))
                if performance
                else np.nan
            ),
            "回撤区间": (
                f"{performance.get('start') or '未知'} 至 "
                f"{performance.get('end') or '未知'}"
                if performance
                else None
            ),
            "PE评分": pe_score,
            "PB评分": pb_score,
            "估值评分": valuation_score,
            "回撤评分": drawdown_score,
            "总评分": total_score,
            "评分档位": _score_tier(total_score),
        })

    return (
        pd.DataFrame(rows, columns=VALUATION_BOARD_COLUMNS)
        .sort_values(
            "总评分",
            ascending=False,
            na_position="last",
            kind="mergesort",
        )
        .reset_index(drop=True)
    )


def _score_percentile(percentile):
    number = _percentile(percentile)
    return 10 * (1 - number / 100) if pd.notna(number) else np.nan


def _score_drawdown(current_drawdown, max_drawdown):
    current = _to_number(current_drawdown)
    maximum = _to_number(max_drawdown)
    if pd.isna(current) or pd.isna(maximum) or maximum == 0:
        return np.nan
    return min(10, max(0, abs(current) / abs(maximum) * 10))


def _valuation_score(pe_score, pb_score):
    """估值评分 = (PE评分 + PB评分) / 2，满分 10。

    PE/PB 各自评分算法不变，仅对两者取平均。
    任一项缺失时返回 NaN（不把缺失当作 0 分参与平均）。
    """
    pe = _to_number(pe_score)
    pb = _to_number(pb_score)
    if pd.isna(pe) or pd.isna(pb):
        return np.nan
    return (pe + pb) / 2


def _total_score(valuation_score, drawdown_score):
    """总评分 = 估值评分 + 回撤评分，满分 20。

    任一分项缺失时返回 NaN，保持"缺失不按 0 分计算"的原有规则。
    """
    scores = [_to_number(score) for score in (
        valuation_score,
        drawdown_score,
    )]
    if any(pd.isna(score) for score in scores):
        return np.nan
    return round(sum(scores), 1)


def _score_tier(total_score):
    """按满分 20 分五等分划档。"""
    score = _to_number(total_score)
    if pd.isna(score):
        return None
    if score < 4:
        return "低性价比"
    if score < 8:
        return "偏低"
    if score < 12:
        return "中等"
    if score < 16:
        return "偏高"
    return "高性价比"
