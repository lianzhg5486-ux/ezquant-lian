"""
ETF 资金流看板模块
==================
估算口径：
    每日净流入（亿元） = (当日基金份额 - 上一交易日基金份额)
                         × 当日原始单位净值 / 1e8

份额数据：
- 上交所：fund_etf_scale_sse，按交易日获取全市场快照
- 深交所：fund_scale_daily_szse，按区间获取日频份额
- 单位净值：fund_exchange_nav_hist_em，不复权
- 交易日历：fund_etf_hist_em

历史数据缓存于 output/fundflow_cache。空数据和失败请求不会写入缓存。
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
import os
import threading
import time

import pandas as pd


# ============================================================
# ETF 池
# ============================================================

HS300_FLOW_ETF_POOL = {
    "300ETF": "510300",
    "HS300ETF": "510310",
    "华夏300": "510330",
    "沪深300ETF嘉实": "159919",
    "天弘300": "515330",
    "广发300": "510360",
}

A500_FLOW_ETF_POOL = {
    f"A500-{code}": code
    for code in [
        "563360", "159352", "159338", "159361",
        "512050", "563800", "159351", "563220",
    ]
}
CHINEXT_FLOW_ETF_POOL = {
    f"创业板-{code}": code
    for code in ["159915", "159952", "159977", "159948", "159957"]
}
CHINEXT50_FLOW_ETF_POOL = {
    f"创业板50-{code}": code for code in ["159949", "159682"]
}
STAR50_FLOW_ETF_POOL = {
    f"科创50-{code}": code
    for code in ["588000", "588080", "588060", "588050", "588090"]
}
SSE50_FLOW_ETF_POOL = {
    f"上证50-{code}": code for code in ["510050", "510100"]
}
CSI500_FLOW_ETF_POOL = {
    f"中证500-{code}": code
    for code in ["510500", "159922", "512500", "510580"]
}
CSI1000_FLOW_ETF_POOL = {
    f"中证1000-{code}": code
    for code in ["512100", "159845", "560010", "159633", "159629"]
}

FLOW_ETF_POOLS = {
    "沪深300": HS300_FLOW_ETF_POOL,
    "中证A500": A500_FLOW_ETF_POOL,
    "创业板": CHINEXT_FLOW_ETF_POOL,
    "创业板50": CHINEXT50_FLOW_ETF_POOL,
    "科创50": STAR50_FLOW_ETF_POOL,
    "上证50": SSE50_FLOW_ETF_POOL,
    "中证500": CSI500_FLOW_ETF_POOL,
    "中证1000": CSI1000_FLOW_ETF_POOL,
}
ALL_FLOW_ETF_POOL = {
    name: code for pool in FLOW_ETF_POOLS.values() for name, code in pool.items()
}

CALENDAR_ETF = "510300"
DEFAULT_WINDOW = 22
DEFAULT_START = "2020-01-01"
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[1] / "output" / "fundflow_cache"

# 上交所接口采用全局串行节流，避免多线程同时发起请求。
_SSE_REQUEST_LOCK = threading.Lock()


# ============================================================
# 基础工具与缓存
# ============================================================

def _get_akshare():
    try:
        import akshare as ak
    except ImportError as exc:
        raise ImportError("本模块需要 AkShare，请运行：pip install akshare") from exc
    return ak


def _date_str(date, compact=False):
    return pd.Timestamp(date).strftime("%Y%m%d" if compact else "%Y-%m-%d")


def _normalize_code(code):
    code = str(code).strip().split(".")[0]
    if not code.isdigit() or len(code) != 6:
        raise ValueError(f"基金代码格式不正确：{code}")
    return code


def _market_of(code):
    code = _normalize_code(code)
    if code.startswith("5"):
        return "SH"
    if code.startswith("1"):
        return "SZ"
    raise ValueError(f"无法识别基金 {code} 所属交易所")


def _cache_root(cache_dir=None):
    root = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def _read_cache(path):
    try:
        if path.exists():
            return pd.read_pickle(path)
    except Exception:
        # 缓存损坏时删除并重新请求
        try:
            path.unlink()
        except OSError:
            pass
    return None


def _write_cache(path, value):
    """先写临时文件再原子替换，避免中断留下半个缓存。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    value.to_pickle(temp)
    os.replace(temp, path)


def _empty_series(index, name):
    return pd.Series(float("nan"), index=index, name=name, dtype=float)


# ============================================================
# 交易日历
# ============================================================

def _get_trading_days_range(start, end=None):
    """
    返回 [目标区间前一个交易日, start 至 end 的全部交易日]。
    前一个交易日用于计算 start 当日的份额变化。
    """
    ak = _get_akshare()
    start = pd.Timestamp(start).normalize()
    end = pd.Timestamp(end).normalize() if end else pd.Timestamp.today().normalize()
    if start > end:
        raise ValueError("start 不能晚于 end")

    query_start = start - pd.Timedelta(days=20)
    try:
        raw = ak.fund_etf_hist_em(
            symbol=CALENDAR_ETF,
            period="daily",
            start_date=query_start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            adjust="",
        )
    except Exception as exc:
        raise RuntimeError(f"获取交易日历失败：{exc}") from exc

    if raw is None or raw.empty or "日期" not in raw.columns:
        raise ValueError("未获取到交易日历数据")

    dates = pd.to_datetime(raw["日期"], errors="coerce").dropna().dt.normalize()
    dates = sorted(set(d for d in dates if d <= end))
    before = [d for d in dates if d < start]
    within = [d for d in dates if start <= d <= end]
    if not before:
        raise ValueError(
            f"交易日历没有找到 {start:%Y-%m-%d} 之前的基准交易日；"
            "请检查数据源历史覆盖范围。"
        )
    if not within:
        raise ValueError(f"{start:%Y-%m-%d} 至 {end:%Y-%m-%d} 没有交易日")
    return [_date_str(before[-1])] + [_date_str(d) for d in within]


def _get_trading_days(n, end=None):
    """兼容旧接口：最近 n 个展示交易日，额外返回前一日作为计算基准。"""
    end_date = pd.Timestamp(end) if end else pd.Timestamp.today()
    span = 120
    while span <= 720:
        dates = _get_trading_days_range(end_date - pd.Timedelta(days=span), end=end_date)
        if len(dates) >= n + 1:
            return dates[-(n + 1):]
        span *= 2
    raise ValueError(f"无法取得最近 {n} 个交易日")


# ============================================================
# 上交所份额：每日全市场快照缓存 + 节流 + 重试
# ============================================================

def fetch_share_snapshots_sh(
    dates,
    max_workers=1,
    cache_dir=None,
    request_interval=1.0,
    max_retries=3,
    retry_backoff=(2, 5, 10),
):
    """
    每个交易日请求一次上交所全市场快照。

    默认串行请求（max_workers=1），请求间隔1秒；失败后最多重试3次。
    重试等待依次为2/5/10秒。只有非空成功结果才写入缓存。
    max_workers参数保留兼容性；为保护接口，即使传入大于1，也会通过
    全局锁串行执行实际的上交所网络请求。
    """
    ak = _get_akshare()
    root = _cache_root(cache_dir) / "sse_daily"
    snapshots = {}
    missing = []

    for date in dates:
        key = _date_str(date)
        cached = _read_cache(root / f"{key}.pkl")
        if cached is not None and not cached.empty:
            snapshots[key] = cached
        else:
            missing.append(key)

    def fetch_one(date):
        last_error = None
        total_attempts = max(1, int(max_retries) + 1)

        for attempt in range(1, total_attempts + 1):
            try:
                # 锁覆盖等待和请求本身，确保不同线程也不会并发打到上交所。
                with _SSE_REQUEST_LOCK:
                    if request_interval and request_interval > 0:
                        time.sleep(float(request_interval))
                    raw = ak.fund_etf_scale_sse(date=date.replace("-", ""))

                if raw is None or raw.empty:
                    raise ValueError("接口返回空数据")

                raw = raw.copy()
                if "基金代码" not in raw.columns or "基金份额" not in raw.columns:
                    raise ValueError(f"接口字段不完整：{list(raw.columns)}")

                raw["基金代码"] = (
                    raw["基金代码"].astype(str)
                    .str.replace(r"\.0$", "", regex=True)
                    .str.zfill(6)
                )
                _write_cache(root / f"{date}.pkl", raw)
                return date, raw

            except Exception as exc:
                last_error = exc
                if attempt < total_attempts:
                    wait = (
                        retry_backoff[min(attempt - 1, len(retry_backoff) - 1)]
                        if retry_backoff else 2
                    )
                    print(
                        f"[资金流] {date} 上交所请求第 {attempt} 次失败：{exc}；"
                        f"{wait} 秒后重试"
                    )
                    time.sleep(wait)

        return date, last_error

    if missing:
        print(
            f"[资金流] 上交所快照：缓存命中 {len(snapshots)} 天，"
            f"待请求 {len(missing)} 天；串行节流，失败最多重试{max_retries}次"
        )
        # max_workers保留在公开接口中，但请求函数内部有全局锁，
        # 实际网络请求仍串行，避免并发触发服务端限流。
        with ThreadPoolExecutor(max_workers=max(1, int(max_workers))) as executor:
            futures = [executor.submit(fetch_one, d) for d in missing]
            for future in as_completed(futures):
                date, result = future.result()
                if isinstance(result, pd.DataFrame):
                    snapshots[date] = result
                else:
                    snapshots[date] = None
                    print(f"[资金流] {date} 上交所快照最终失败：{result}")

    success_count = sum(
        isinstance(snapshots.get(d), pd.DataFrame) and not snapshots[d].empty
        for d in [_date_str(x) for x in dates]
    )
    failed_count = len(dates) - success_count
    if failed_count:
        print(
            f"[资金流] 上交所快照本轮结果：成功 {success_count} 天，"
            f"缺失/失败 {failed_count} 天；失败日期不会缓存，下次运行可补抓"
        )
    return snapshots


def get_share_sh(code, dates, snapshots=None):
    code = _normalize_code(code)
    dates = [_date_str(d) for d in dates]
    if snapshots is None:
        snapshots = fetch_share_snapshots_sh(dates)

    values = {}
    for date in dates:
        raw = snapshots.get(date)
        if raw is None or raw.empty:
            values[date] = float("nan")
            continue
        match = raw[raw["基金代码"].astype(str).str.zfill(6) == code]
        values[date] = (
            pd.to_numeric(match.iloc[0]["基金份额"], errors="coerce")
            if not match.empty else float("nan")
        )
    return pd.Series(values, name="基金份额", dtype=float)


# ============================================================
# 深交所份额：区间一次请求，多只 ETF 复用
# ============================================================

def get_share_sz_raw(dates, cache_dir=None):
    """
    获取深交所ETF区间份额数据。

    不再把多年日期一次性传给接口，而是按自然月分段请求并缓存。
    这样可以规避长区间请求返回空数据或响应不完整的问题。
    """
    ak = _get_akshare()
    dates = [_date_str(d) for d in dates]
    start = pd.Timestamp(dates[0]).normalize()
    end = pd.Timestamp(dates[-1]).normalize()
    root = _cache_root(cache_dir) / "szse_monthly"

    frames = []
    failed_months = []

    months = pd.period_range(start=start, end=end, freq="M")
    for period in months:
        month_start = max(start, period.start_time.normalize())
        month_end = min(end, period.end_time.normalize())
        start_s = month_start.strftime("%Y%m%d")
        end_s = month_end.strftime("%Y%m%d")
        cache_path = root / f"{period}.pkl"

        # 已结束月份使用缓存；当前自然月强制刷新，避免月中缓存过期。
        is_current_month = period == pd.Timestamp.today().to_period("M")
        cached = _read_cache(cache_path)
        if not is_current_month and cached is not None and not cached.empty:
            frames.append(cached)
            continue

        raw = None
        last_error = None
        for attempt in range(1, 4):
            try:
                # 每次只请求一个自然月，避免多年区间一次性请求。
                raw = ak.fund_scale_daily_szse(
                    start_date=start_s,
                    end_date=end_s,
                    symbol="ETF",
                )
                if raw is None or raw.empty:
                    raise ValueError("接口返回空数据")
                required = {"基金代码", "日期", "基金份额"}
                missing = required.difference(raw.columns)
                if missing:
                    raise ValueError(f"接口缺少字段：{sorted(missing)}")
                break
            except Exception as exc:
                last_error = exc
                raw = None
                if attempt < 3:
                    wait = (2, 5)[attempt - 1]
                    print(
                        f"[资金流] 深交所份额 {period} 第{attempt}次请求失败："
                        f"{exc}；{wait}秒后重试"
                    )
                    time.sleep(wait)

        if raw is None or raw.empty:
            failed_months.append((str(period), last_error))
            print(f"[资金流] 深交所份额 {period} 最终获取失败：{last_error}")
            continue

        raw = raw.copy()
        raw["基金代码"] = (
            raw["基金代码"].astype(str)
            .str.replace(r"\.0$", "", regex=True)
            .str.zfill(6)
        )
        raw["日期"] = pd.to_datetime(
            raw["日期"], errors="coerce"
        ).dt.strftime("%Y-%m-%d")
        raw = raw.dropna(subset=["日期"])
        if raw.empty:
            failed_months.append((str(period), "数据日期字段无法解析"))
            continue

        _write_cache(cache_path, raw)
        frames.append(raw)
        print(f"[资金流] 深交所份额 {period}：获取 {len(raw)} 行并已缓存")

        # 月份之间留出短间隔，降低连续请求压力。
        time.sleep(0.3)

    if not frames:
        detail = "；".join(f"{m}: {e}" for m, e in failed_months[:5])
        raise ValueError(
            "深交所份额接口分月请求后仍未取得有效数据。"
            + (f"失败月份：{detail}" if detail else "")
        )

    result = pd.concat(frames, ignore_index=True)
    result = result.drop_duplicates(
        subset=["基金代码", "日期"], keep="last"
    )
    result = result.sort_values(["日期", "基金代码"]).reset_index(drop=True)

    if failed_months:
        months_text = ", ".join(month for month, _ in failed_months)
        raise RuntimeError(
            "深交所份额数据存在未获取成功的月份："
            f"{months_text}。已成功月份已缓存；请稍后重新运行补抓失败月份。"
        )

    return result



def get_share_sz(code, dates, raw_df=None, cache_dir=None):
    code = _normalize_code(code)
    dates = [_date_str(d) for d in dates]
    if raw_df is None:
        raw_df = get_share_sz_raw(dates, cache_dir=cache_dir)
    if raw_df is None or raw_df.empty:
        return _empty_series(dates, "基金份额")

    match = raw_df[
        (raw_df["基金代码"].astype(str).str.zfill(6) == code)
        & (raw_df["日期"].isin(dates))
    ].copy()
    if match.empty:
        return _empty_series(dates, "基金份额")
    match["基金份额"] = pd.to_numeric(match["基金份额"], errors="coerce")
    series = match.drop_duplicates("日期", keep="last").set_index("日期")["基金份额"]
    return series.reindex(dates).rename("基金份额")


def get_etf_share(code, dates, market=None, snapshots=None, sz_raw=None, cache_dir=None):
    market = market or _market_of(code)
    if market == "SH":
        return get_share_sh(code, dates, snapshots=snapshots)
    if market == "SZ":
        return get_share_sz(code, dates, raw_df=sz_raw, cache_dir=cache_dir)
    raise ValueError(f"不支持的交易所：{market}")


# ============================================================
# 单位净值：按 ETF + 区间缓存
# ============================================================

def get_etf_nav(code, start, end, cache_dir=None):
    ak = _get_akshare()
    code = _normalize_code(code)
    start_s, end_s = _date_str(start), _date_str(end)
    path = _cache_root(cache_dir) / "nav" / f"{code}_{start_s}_{end_s}.pkl"
    cached = _read_cache(path)
    if cached is not None and not cached.empty:
        return cached.rename("单位净值")

    try:
        raw = ak.fund_exchange_nav_hist_em(
            fund=code,
            start_date=_date_str(start, compact=True),
            end_date=_date_str(end, compact=True),
        )
    except Exception as exc:
        raise RuntimeError(f"获取基金 {code} 单位净值失败：{exc}") from exc

    if raw is None or raw.empty:
        print(f"[资金流] {code} 净值接口返回空数据，本次不缓存")
        return pd.Series(dtype=float, name="单位净值")
    raw = raw.copy()
    raw["净值日期"] = pd.to_datetime(raw["净值日期"], errors="coerce").dt.strftime("%Y-%m-%d")
    raw["单位净值"] = pd.to_numeric(raw["单位净值"], errors="coerce")
    raw = raw.dropna(subset=["净值日期"])
    series = (
        raw.drop_duplicates("净值日期", keep="last")
        .set_index("净值日期")["单位净值"].sort_index()
    )
    if not series.empty:
        _write_cache(path, series)
    return series.rename("单位净值")


# ============================================================
# 净流入计算与看板
# ============================================================

def calc_etf_flow(
    code, dates, name=None, market=None, snapshots=None, sz_raw=None, cache_dir=None
):
    """计算单只ETF资金流；dates必须包含展示区间前一个交易日。"""
    dates = [_date_str(d) for d in dates]
    share = get_etf_share(
        code, dates, market=market, snapshots=snapshots,
        sz_raw=sz_raw, cache_dir=cache_dir,
    )
    nav = get_etf_nav(code, dates[0], dates[-1], cache_dir=cache_dir)
    df = pd.DataFrame({"Share": share})
    df["NAV"] = nav.reindex(df.index)
    df["Flow"] = df["Share"].diff() * df["NAV"] / 1e8
    df.index.name = "Date"
    return df


def get_flow_board(
    etf_pool=None,
    days=DEFAULT_WINDOW,
    end=None,
    include_total=True,
    start=None,
    cache_dir=None,
    sh_max_workers=1,
    sh_request_interval=1.0,
    sh_max_retries=3,
):
    """
    生成 ETF 日度资金流表。

    start指定时按[start, end]完整区间抓取；不指定时保持旧版days参数行为。
    返回值不包含用于diff的区间前基准交易日。
    """
    if etf_pool is None:
        etf_pool = ALL_FLOW_ETF_POOL
    if not etf_pool:
        raise ValueError("etf_pool不能为空")

    if start is not None:
        all_dates = _get_trading_days_range(start, end=end)
    else:
        all_dates = _get_trading_days(days, end=end)

    show_dates = all_dates[1:]
    columns = []

    sh_codes = [c for c in etf_pool.values() if _market_of(c) == "SH"]
    sz_codes = [c for c in etf_pool.values() if _market_of(c) == "SZ"]

    snapshots = (
        fetch_share_snapshots_sh(
            all_dates,
            max_workers=sh_max_workers,
            cache_dir=cache_dir,
            request_interval=sh_request_interval,
            max_retries=sh_max_retries,
        )
        if sh_codes else None
    )
    sz_raw = get_share_sz_raw(all_dates, cache_dir=cache_dir) if sz_codes else None

    for idx, (name, code) in enumerate(etf_pool.items(), start=1):
        market = _market_of(code)
        print(f"[资金流] ({idx}/{len(etf_pool)}) 计算 {name} {code}")
        try:
            df = calc_etf_flow(
                code, all_dates, name=name, market=market,
                snapshots=snapshots, sz_raw=sz_raw, cache_dir=cache_dir,
            )
            columns.append(df["Flow"].reindex(show_dates).rename(name))
        except Exception as exc:
            print(f"[资金流] {name} {code} 计算失败，保留缺失值：{exc}")
            columns.append(_empty_series(show_dates, name))

    board = pd.concat(columns, axis=1)
    board.index.name = "日期"
    if include_total:
        board.insert(0, "合计", board.sum(axis=1, min_count=1))
    return board


def build_flow_category_board(detail_board):
    """
    从37只ETF明细表直接生成8个分类和全部合计。
    不发起任何网络请求，避免分类阶段重复抓取历史数据。
    """
    if detail_board is None or detail_board.empty:
        raise ValueError("detail_board不能为空")

    category_columns = {}
    for category, pool in FLOW_ETF_POOLS.items():
        names = [name for name in pool if name in detail_board.columns]
        if not names:
            category_columns[category] = _empty_series(detail_board.index, category)
        else:
            category_columns[category] = (
                detail_board[names].sum(axis=1, min_count=1).rename(category)
            )

    result = pd.concat(category_columns.values(), axis=1)
    result["全部合计"] = result.sum(axis=1, min_count=1)
    result.index.name = "日期"
    return result


def get_flow_category_board(
    start=DEFAULT_START,
    end=None,
    cache_dir=None,
    sh_max_workers=1,
    detail_board=None,
):
    """
    返回8个分类及全部合计，共9列。

    推荐先调用get_flow_board取得全量ETF明细，再将结果传入detail_board。
    为兼容旧用法，未传detail_board时仍会自行获取一次全量ETF数据。
    """
    if detail_board is None:
        detail_board = get_flow_board(
            etf_pool=ALL_FLOW_ETF_POOL,
            start=start,
            end=end,
            include_total=False,
            cache_dir=cache_dir,
            sh_max_workers=sh_max_workers,
        )
    return build_flow_category_board(detail_board)


def format_flow_board(board, digits=2):
    header = ["日期"] + list(board.columns)
    rows = []
    for date, row in board.iterrows():
        cells = [str(date)]
        cells.extend("—" if pd.isna(v) else f"{v:+.{digits}f}" for v in row)
        rows.append(cells)
    all_rows = [header] + rows
    widths = [max(len(r[i]) for r in all_rows) for i in range(len(header))]
    lines = [
        "  ".join(h.ljust(w) for h, w in zip(header, widths)),
        "  ".join("-" * w for w in widths),
    ]
    lines.extend("  ".join(c.ljust(w) for c, w in zip(r, widths)) for r in rows)
    return "\n".join(lines)


def get_flow_report(days=DEFAULT_WINDOW, end=None):
    board = get_flow_board(days=days, end=end)
    return "\n".join([
        f"宽基 ETF 分类净流入 · 最近 {days} 个交易日（亿元）",
        "=" * 60,
        "口径：份额变化 × 资金归属日单位净值（估算）",
        f"ETF数量：{len(ALL_FLOW_ETF_POOL)} 只",
        "",
        format_flow_board(board),
        "",
        f"数据截至：{board.index[-1]}",
    ])


def list_flow_etfs():
    return dict(ALL_FLOW_ETF_POOL)
