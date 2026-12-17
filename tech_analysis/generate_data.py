"""Generate and incrementally update local Tencent index-data CSV caches."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sys

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tech_analysis.index_data import DEFAULT_INDEX_POOL, INDEX_COLUMNS, get_index_daily

OUTPUT_DIR = (
    Path(__file__).resolve().parents[1] / "output" / "index_data_tech_analysis"
)
CCI_PERIOD = 60
# 历史前段探测边界：从尽可能早的日期请求，取数据源实际拥有的最早有效交易日。
# 仅作为补数探测的下界，不是各指数的展示起点；不伪造早于上市日的数据。
HISTORY_START = date(1990, 1, 1)
CACHE_COLUMNS = [*INDEX_COLUMNS, "cci"]
_SOURCE_COLUMNS = {
    "open": "Open",
    "close": "Close",
    "high": "High",
    "low": "Low",
    "volume": "Volume",
    "turnover": "Turnover",
    "amount": "Amount",
}


def _as_cache_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Convert the index_data API's frame to the on-disk column contract."""
    cache = frame.rename(
        columns={source: target for target, source in _SOURCE_COLUMNS.items()}
    ).copy()
    dates = pd.to_datetime(cache.index, errors="raise")
    cache.insert(0, "date", dates.strftime("%Y-%m-%d"))
    cache = cache.loc[:, INDEX_COLUMNS]
    for column in INDEX_COLUMNS[1:]:
        cache[column] = pd.to_numeric(cache[column], errors="raise").astype("float64")
    cache["date"] = cache["date"].astype("object")
    return cache.sort_values("date").drop_duplicates("date", keep="last")


def _calculate_cci(cache: pd.DataFrame) -> pd.DataFrame:
    typical_price = (cache["high"] + cache["low"] + cache["close"]) / 3
    moving_average = typical_price.rolling(CCI_PERIOD).mean()
    mean_deviation = typical_price.rolling(CCI_PERIOD).apply(
        lambda values: np.mean(np.abs(values - values.mean())),
        raw=True,
    )
    denominator = (0.015 * mean_deviation).where(mean_deviation != 0)
    result = cache.copy()
    result["cci"] = ((typical_price - moving_average) / denominator).astype("float64")
    return result.loc[:, CACHE_COLUMNS]


def _read_cache(path: Path) -> tuple[pd.DataFrame, bool]:
    cache = pd.read_csv(path, dtype={"date": "object"})
    has_cci = list(cache.columns) == CACHE_COLUMNS
    if list(cache.columns) not in (INDEX_COLUMNS, CACHE_COLUMNS):
        raise ValueError(
            f"缓存文件字段不符合要求：{path}，"
            f"期望 {CACHE_COLUMNS}，实际 {list(cache.columns)}"
        )

    if has_cci:
        pd.to_numeric(cache["cci"], errors="raise")
    cache = cache.loc[:, INDEX_COLUMNS]
    cache["date"] = pd.to_datetime(cache["date"], errors="raise").dt.strftime(
        "%Y-%m-%d"
    )
    for column in INDEX_COLUMNS[1:]:
        cache[column] = pd.to_numeric(cache[column], errors="raise").astype("float64")
    cache["date"] = cache["date"].astype("object")
    cache = cache.sort_values("date").drop_duplicates("date", keep="last")
    return cache, has_cci


def _write_cache(path: Path, cache: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _calculate_cci(cache).to_csv(path, index=False, encoding="utf-8")


def _missing_dates(
    cache: pd.DataFrame, known_dates: set[date], today: date
) -> list[date]:
    cached_dates = {pd.Timestamp(value).date() for value in cache["date"]}
    first_cached = min(cached_dates)
    last_cached = max(cached_dates)

    expected = {
        value
        for value in known_dates
        if first_cached <= value <= today
    }
    if last_cached < today:
        expected.update(
            timestamp.date()
            for timestamp in pd.bdate_range(
                start=pd.Timestamp(last_cached) + pd.Timedelta(days=1),
                end=pd.Timestamp(today),
            )
        )
    return sorted(expected - cached_dates)


def _prepend_history(symbol: str, cache: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """一次性补齐探测边界到缓存起点之前的历史行情。

    自动识别缓存起点：只要缓存起点晚于探测边界就尝试一次区间请求，取回该指数
    真实拥有的最早有效交易日；绝不逐日请求，也不为数据源不支持的时段伪造数据。
    返回 (合并后的缓存, 是否有新增)。
    """
    cached_dates = {pd.Timestamp(value).date() for value in cache["date"]}
    first_cached = min(cached_dates)
    if first_cached <= HISTORY_START:
        return cache, False

    end = first_cached - timedelta(days=1)
    try:
        frame = get_index_daily(symbol, start=HISTORY_START, end=end)
    except ValueError as exc:
        # 数据源在该指数上市前没有行情：明确跳过，不伪造。
        print(f"历史前段跳过 {symbol}（{HISTORY_START} 至 {end}）：{exc}")
        return cache, False

    if frame is None or frame.empty:
        print(f"历史前段跳过 {symbol}（{HISTORY_START} 至 {end}）：接口无数据")
        return cache, False

    history = _as_cache_frame(frame)
    history = history.loc[history["date"] < first_cached.strftime("%Y-%m-%d")]
    if history.empty:
        print(f"历史前段跳过 {symbol}：接口最早数据晚于 {first_cached}")
        return cache, False

    merged = pd.concat([cache, history], ignore_index=True)
    merged = merged.sort_values("date").drop_duplicates("date", keep="last")
    merged = merged.loc[:, INDEX_COLUMNS]
    print(f"历史前段补齐 {symbol}：新增 {len(history)} 天（{history['date'].iloc[0]} 起）")
    return merged, True


def generate_data(today: date | None = None, backfill_history: bool = False) -> None:
    """Create missing index caches and fill dates missing from existing caches.

    backfill_history=True 时，自动识别各缓存起点并一次性补齐数据源实际拥有的
    更早历史（默认关闭，避免日常更新重复请求历史）。
    """
    today = today or date.today()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    cache_paths = {
        symbol: OUTPUT_DIR / f"{symbol}.csv" for symbol in DEFAULT_INDEX_POOL.values()
    }
    caches = {}
    caches_have_cci = {}
    for symbol, path in cache_paths.items():
        if path.exists():
            caches[symbol], caches_have_cci[symbol] = _read_cache(path)
        else:
            caches[symbol] = None
            caches_have_cci[symbol] = False

    known_dates = {
        pd.Timestamp(value).date()
        for cache in caches.values()
        if cache is not None
        for value in cache["date"]
    }

    for name, symbol in DEFAULT_INDEX_POOL.items():
        path = cache_paths[symbol]
        cache = caches[symbol]
        if cache is None or cache.empty:
            print(f"初始化 {name} ({symbol})...")
            cache = _as_cache_frame(get_index_daily(symbol))
            _write_cache(path, cache)
            known_dates.update(pd.Timestamp(value).date() for value in cache["date"])
            continue

        # 自动探测并补齐各指数真实历史前段（默认关闭；开启时先于常规增量执行）。
        if backfill_history:
            cache, history_added = _prepend_history(symbol, cache)
            if history_added:
                known_dates.update(
                    pd.Timestamp(value).date() for value in cache["date"]
                )
                caches_have_cci[symbol] = False  # 合并历史后需要重算 CCI

        missing_dates = _missing_dates(cache, known_dates, today)
        if not missing_dates:
            if not caches_have_cci[symbol]:
                _write_cache(path, cache)
            print(f"{name} ({symbol}) 已是最新")
            continue

        additions = []
        for missing_date in missing_dates:
            try:
                daily = get_index_daily(
                    symbol, start=missing_date, end=missing_date
                )
            except ValueError as exc:
                if str(exc).startswith(f"腾讯接口未返回 {symbol} 的行情数据"):
                    print(f"跳过 {symbol} {missing_date}: 当日无行情数据")
                    continue
                raise

            daily_cache = _as_cache_frame(daily)
            daily_cache = daily_cache.loc[daily_cache["date"] == missing_date.isoformat()]
            if daily_cache.empty:
                print(f"跳过 {symbol} {missing_date}: 接口未返回该日期")
                continue
            additions.append(daily_cache)

        if additions:
            cache = pd.concat([cache, *additions], ignore_index=True)
            cache = cache.sort_values("date").drop_duplicates("date", keep="last")
        if additions or not caches_have_cci[symbol]:
            _write_cache(path, cache)
            known_dates.update(
                pd.Timestamp(value).date() for value in cache["date"]
            )
        if additions:
            print(f"更新 {name} ({symbol}): 新增 {sum(len(df) for df in additions)} 天")
        elif not caches_have_cci[symbol]:
            print(f"{name} ({symbol}) 已补充 CCI 缓存字段")
        else:
            print(f"{name} ({symbol}) 无可补充数据")


if __name__ == "__main__":
    generate_data()