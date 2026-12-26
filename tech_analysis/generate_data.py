"""Generate and incrementally update local Tencent index-data CSV caches."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path
import sys

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ezquant.data import ETF_POOL as LEGACY_ETF_POOL  # noqa: E402
from ezquant.fundflow import ALL_FLOW_ETF_POOL  # noqa: E402
from tech_analysis.index_data import (
    DEFAULT_INDEX_POOL,
    ETF_TECH_POOL,
    INDEX_COLUMNS,
    etf_symbol_from_code,
    get_etf_daily,
    get_etf_daily_qfq,
    get_index_daily,
)

OUTPUT_DIR = (
    Path(__file__).resolve().parents[1] / "output" / "index_data_tech_analysis"
)
QFQ_OUTPUT_DIR = (
    Path(__file__).resolve().parents[1] / "output" / "index_data_tech_analysis_qfq"
)
CCI_PERIOD = 60
# 一键更新默认只处理最近 20 个自然日；历史区间之外不检查、不拉取、不重建。
DEFAULT_RECENT_DAYS = 20
# 历史前段探测边界：从尽可能早的日期请求，取数据源实际拥有的最早有效交易日。
# 仅作为补数探测的下界，不是各指数的展示起点；不伪造早于上市日的数据。
HISTORY_START = date(1990, 1, 1)
CACHE_COLUMNS = [*INDEX_COLUMNS, "cci"]
# 项目内全部 ETF：资金流池 + 旧行情池 + 技术分析池，去重后按代码命名。
_ETF_CODES = sorted(
    set(ALL_FLOW_ETF_POOL.values())
    | set(LEGACY_ETF_POOL.values())
    | {symbol[2:] for symbol in ETF_TECH_POOL.values()}
)
ETF_ALL_POOL = {code: etf_symbol_from_code(code) for code in _ETF_CODES}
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
    cache: pd.DataFrame,
    known_dates: set[date],
    today: date,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[date]:
    """计算需要补齐的交易日。

    指定 start_date/end_date 时，严格限定在 [start_date, end_date] 区间内，
    不再扫描区间之外的历史日期；区间外已有缓存保持原样。
    两者均省略时沿用原有全量增量口径（保持既有调用与测试兼容）。
    """
    cached_dates = {pd.Timestamp(value).date() for value in cache["date"]}
    last_cached = max(cached_dates)
    bounded = start_date is not None or end_date is not None
    lower = start_date if start_date is not None else min(cached_dates)
    upper = end_date if end_date is not None else today

    expected = {
        value
        for value in known_dates
        if lower <= value <= upper
    }
    # 仅补齐缓存末端之后、且落在目标区间内的新交易日。
    tail_start = max(last_cached, lower)
    if tail_start < upper:
        expected.update(
            timestamp.date()
            for timestamp in pd.bdate_range(
                start=pd.Timestamp(tail_start) + pd.Timedelta(days=1),
                end=pd.Timestamp(upper),
            )
        )
    return sorted(expected - cached_dates)


def _prepend_history(symbol: str, cache: pd.DataFrame, fetcher=None) -> tuple[pd.DataFrame, bool]:
    """一次性补齐探测边界到缓存起点之前的历史行情。

    自动识别缓存起点：只要缓存起点晚于探测边界就尝试一次区间请求，取回该指数
    真实拥有的最早有效交易日；绝不逐日请求，也不为数据源不支持的时段伪造数据。
    返回 (合并后的缓存, 是否有新增)。
    """
    fetcher = fetcher or get_index_daily
    cached_dates = {pd.Timestamp(value).date() for value in cache["date"]}
    first_cached = min(cached_dates)
    if first_cached <= HISTORY_START:
        return cache, False

    end = first_cached - timedelta(days=1)
    try:
        frame = fetcher(symbol, start=HISTORY_START, end=end)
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


def generate_data(
    today: date | None = None,
    backfill_history: bool = False,
    *,
    pool: dict[str, str] | None = None,
    fetcher=None,
    output_dir: Path | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> None:
    """Create missing caches and fill dates missing from existing caches.

    backfill_history=True 时，自动识别各缓存起点并一次性补齐数据源实际拥有的
    更早历史（默认关闭，避免日常更新重复请求历史）。
    pool/fetcher/output_dir 用于复用同一套缓存与指标逻辑处理 ETF 等扩展标的。
    start_date/end_date 指定更新区间：只检查、获取并写入该区间内的数据，
    区间之外已有历史缓存原样保留；两者均省略时沿用既有全量增量口径。
    """
    pool = DEFAULT_INDEX_POOL if pool is None else pool
    fetcher = get_index_daily if fetcher is None else fetcher
    output_dir = OUTPUT_DIR if output_dir is None else output_dir
    today = today or date.today()
    bounded = start_date is not None or end_date is not None
    if bounded:
        upper = end_date or today
        lower = start_date or upper
        if lower > upper:
            raise ValueError("开始日期不能晚于结束日期")
    output_dir.mkdir(parents=True, exist_ok=True)

    cache_paths = {
        symbol: output_dir / f"{symbol}.csv" for symbol in pool.values()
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

    for name, symbol in pool.items():
        path = cache_paths[symbol]
        cache = caches[symbol]
        if cache is None or cache.empty:
            print(f"初始化 {name} ({symbol})...")
            # 有界更新时只初始化区间内数据，避免顺带扫描区间之外的历史。
            cache = _as_cache_frame(
                fetcher(symbol, start=start_date, end=end_date)
                if bounded
                else fetcher(symbol)
            )
            _write_cache(path, cache)
            known_dates.update(pd.Timestamp(value).date() for value in cache["date"])
            continue

        # 有界更新不扫描区间之前的任意历史，故跳过历史前段探测。
        # 自动探测并补齐各指数真实历史前段（默认关闭；开启时先于常规增量执行）。
        if backfill_history and not bounded:
            cache, history_added = _prepend_history(symbol, cache, fetcher)
            if history_added:
                known_dates.update(
                    pd.Timestamp(value).date() for value in cache["date"]
                )
                caches_have_cci[symbol] = False  # 合并历史后需要重算 CCI

        missing_dates = _missing_dates(
            cache, known_dates, today, start_date=start_date, end_date=end_date
        )
        if not missing_dates:
            if not caches_have_cci[symbol]:
                _write_cache(path, cache)
            print(f"{name} ({symbol}) 已是最新")
            continue

        additions = []
        for missing_date in missing_dates:
            try:
                daily = fetcher(
                    symbol, start=missing_date, end=missing_date
                )
            except ValueError as exc:
                message = str(exc)
                if (
                    "接口未返回" in message
                    or "没有获取到 ETF 行情" in message
                    or "在指定日期范围内没有有效行情" in message
                ):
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


def generate_etf_data(
    today: date | None = None,
    backfill_history: bool = False,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> None:
    """复用指数缓存链路，使用新浪 ETF 行情增量更新 ETF 技术分析缓存。"""
    generate_data(
        today=today,
        backfill_history=backfill_history,
        pool=ETF_TECH_POOL,
        fetcher=get_etf_daily,
        start_date=start_date,
        end_date=end_date,
    )


def generate_all_etf_raw_data(
    today: date | None = None,
    backfill_history: bool = False,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> None:
    """用新浪不复权行情增量更新项目内全部 ETF 的原始行情缓存。"""
    generate_data(
        today=today,
        backfill_history=backfill_history,
        pool=ETF_ALL_POOL,
        fetcher=get_etf_daily,
        output_dir=OUTPUT_DIR,
        start_date=start_date,
        end_date=end_date,
    )


def generate_all_etf_qfq_data(
    today: date | None = None,
    backfill_history: bool = False,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> None:
    """用腾讯前复权行情增量更新项目内全部 ETF 的 QFQ 缓存。"""
    generate_data(
        today=today,
        backfill_history=backfill_history,
        pool=ETF_ALL_POOL,
        fetcher=get_etf_daily_qfq,
        output_dir=QFQ_OUTPUT_DIR,
        start_date=start_date,
        end_date=end_date,
    )


def _parse_cli_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"日期格式应为 YYYY-MM-DD，实际为 {value!r}"
        ) from exc


def _resolve_date_window(
    start: date | None, end: date | None, today: date
) -> tuple[date, date]:
    """确定更新区间：默认最近 DEFAULT_RECENT_DAYS 天。"""
    if start is None and end is None:
        return today - timedelta(days=DEFAULT_RECENT_DAYS - 1), today
    upper = end or today
    lower = start or (upper - timedelta(days=DEFAULT_RECENT_DAYS - 1))
    if lower > upper:
        raise ValueError("开始日期不能晚于结束日期")
    return lower, upper


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="增量更新指数与 ETF 技术分析行情缓存（默认最近 20 天）"
    )
    parser.add_argument("--start", type=_parse_cli_date, default=None, help="开始日期 YYYY-MM-DD")
    parser.add_argument("--end", type=_parse_cli_date, default=None, help="结束日期 YYYY-MM-DD")
    args = parser.parse_args([] if argv is None else argv)

    start_date, end_date = _resolve_date_window(args.start, args.end, date.today())
    print(
        f"[技术分析] 更新区间：{start_date} ~ {end_date}（区间外历史缓存保持不变）",
        flush=True,
    )
    generate_data(start_date=start_date, end_date=end_date)
    generate_all_etf_raw_data(start_date=start_date, end_date=end_date)
    generate_all_etf_qfq_data(start_date=start_date, end_date=end_date)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))