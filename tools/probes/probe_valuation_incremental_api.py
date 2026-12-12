"""
探测韭圈儿指数估值接口是否支持日期范围参数。

用途：
1. 请求一次完整历史数据作为基准。
2. 尝试不同的起止日期参数名称。
3. 比较返回条数、起止日期和数据内容。
4. 不修改正式缓存，不修改生产模块。
"""

import requests
import pandas as pd

URL = "https://ai2.jiucaishuo.com/api/index-valuation/history"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://funddb.cn/",
}

BASE_PARAMS = {
    "code": "000300.SH",
    "metric": "pe",
    "years2": "10",
}

# 测试区间：只取最近一个多月
START_DATE = "2026-11-01"
END_DATE = "2026-12-04"

# 不同接口可能使用的参数命名
PARAM_CANDIDATES = [
    ("start_date", "end_date"),
    ("start", "end"),
    ("from", "to"),
    ("from_date", "to_date"),
    ("date_start", "date_end"),
    ("begin_date", "end_date"),
    ("startDate", "endDate"),
    ("begin", "end"),
]


def request_data(params):
    response = requests.get(
        URL,
        params=params,
        headers=HEADERS,
        timeout=20,
    )
    response.raise_for_status()

    result = response.json()

    if not isinstance(result, dict):
        raise ValueError("返回结果不是字典")

    series = result.get("series")

    if not isinstance(series, list):
        raise ValueError(f"没有找到 series：{result}")

    return series


def summarize(series):
    dates = []
    values = {}

    for item in series:
        date = pd.to_datetime(
            item.get("date"),
            errors="coerce",
        )

        if pd.isna(date):
            continue

        date = date.strftime("%Y-%m-%d")
        dates.append(date)
        values[date] = item.get("value")

    if not dates:
        return {
            "records": 0,
            "start": None,
            "end": None,
            "values": values,
        }

    return {
        "records": len(values),
        "start": min(values),
        "end": max(values),
        "values": values,
    }


def main():
    print("=" * 70)
    print("韭圈儿指数估值接口：增量参数探测")
    print("=" * 70)

    print("\n[1] 请求完整历史作为基准")

    base_series = request_data(BASE_PARAMS)
    base = summarize(base_series)

    print(f"基准数据条数：{base['records']}")
    print(f"基准日期范围：{base['start']} 至 {base['end']}")

    print("\n[2] 测试日期参数")

    results = []

    for start_key, end_key in PARAM_CANDIDATES:

        params = {
            **BASE_PARAMS,
            start_key: START_DATE,
            end_key: END_DATE,
        }

        try:
            series = request_data(params)
            current = summarize(series)

            same_data = (
                current["values"] == base["values"]
            )

            filtered = (
                current["records"] < base["records"]
                and current["start"] is not None
                and current["start"] >= START_DATE
                and current["end"] is not None
                and current["end"] <= END_DATE
            )

            result = {
                "params": f"{start_key}/{end_key}",
                "records": current["records"],
                "start": current["start"],
                "end": current["end"],
                "same_as_full": same_data,
                "looks_filtered": filtered,
            }

            results.append(result)

            print(
                f"\n参数：{start_key} / {end_key}"
                f"\n返回条数：{current['records']}"
                f"\n日期范围：{current['start']} 至 {current['end']}"
                f"\n与完整数据完全相同：{same_data}"
                f"\n疑似按日期过滤：{filtered}"
            )

        except Exception as exc:
            print(
                f"\n参数：{start_key} / {end_key}"
                f"\n请求失败：{exc}"
            )

    print("\n" + "=" * 70)
    print("探测结论")
    print("=" * 70)

    supported = [
        item for item in results
        if item["looks_filtered"]
    ]

    if supported:
        print("发现疑似有效的日期参数：")

        for item in supported:
            print(item["params"])
    else:
        print("暂未发现有效的日期范围参数。")
        print("当前不能确认接口支持真正的增量更新。")


if __name__ == "__main__":
    main()