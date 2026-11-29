"""
ETF 资金流看板模块
==================
复刻「分类净流入 · 最近 N 个交易日（亿元）」口径：

    某基金某日净流入(亿元)
        = (当日基金份额 - 上一交易日基金份额) × 资金归属日单位净值 / 1e8

资金归属日口径：份额由交易所 T 日收盘后公布，资金归属日记为 T 日，
净值使用同一 T 日的原始单位净值（不复权），与份额按日期一一对齐。

数据来源（均通过 AkShare 获取）：
1. 上交所 ETF 份额：fund_etf_scale_sse（沪市基金，按日取全市场快照）
2. 深交所 ETF 份额：fund_scale_daily_szse（深市基金，按区间取日频份额）
3. 场内基金单位净值：fund_exchange_nav_hist_em（原始单位净值，不复权）
4. 交易日历：fund_etf_hist_em（以上证 300 ETF 日线为交易日历基准）

注意事项：
- 份额变化为估算口径，非官方公布的净申赎金额。
- 缺失日期的份额/净值保留 NaN，不人为补造。
- 沪深交易所份额单位均为「份」，净值单位为「元/份」，结果换算为亿元。
"""

from datetime import datetime

import pandas as pd


# ============================================================
# 配置
# ============================================================

# 沪深300 规模最大的 ETF 篮子（按最新份额 × 净值估算规模排序）
# 规模口径参考：510300、510310、510330、159919、515330、510360
HS300_FLOW_ETF_POOL = {
    "300ETF": "510300",
    "HS300ETF": "510310",
    "华夏300": "510330",
    "沪深300ETF嘉实": "159919",
    "天弘300": "515330",
    "广发300": "510360",
}

# ============================================================
# 宽基 ETF 分类池
# ============================================================

# 中证A500
A500_FLOW_ETF_POOL = {
    f"A500-{code}": code
    for code in [
        "563360", "159352", "159338", "159361",
        "512050", "563800", "159351", "563220",
    ]
}

# 创业板指
CHINEXT_FLOW_ETF_POOL = {
    f"创业板-{code}": code
    for code in [
        "159915", "159952", "159977", "159948", "159957",
    ]
}

# 创业板50
CHINEXT50_FLOW_ETF_POOL = {
    f"创业板50-{code}": code
    for code in ["159949", "159682"]
}

# 科创50
STAR50_FLOW_ETF_POOL = {
    f"科创50-{code}": code
    for code in [
        "588000", "588080", "588060", "588050", "588090",
    ]
}

# 上证50（指数代码：000016）
SSE50_FLOW_ETF_POOL = {
    f"上证50-{code}": code
    for code in ["510050", "510100"]
}

# 中证500（指数代码：000905）
CSI500_FLOW_ETF_POOL = {
    f"中证500-{code}": code
    for code in ["510500", "159922", "512500", "510580"]
}

# 中证1000（指数代码：000852）
CSI1000_FLOW_ETF_POOL = {
    f"中证1000-{code}": code
    for code in [
        "512100", "159845", "560010", "159633", "159629",
    ]
}

# 所有宽基 ETF 分类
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

# 默认资金流看板：所有宽基 ETF
ALL_FLOW_ETF_POOL = {
    name: code
    for pool in FLOW_ETF_POOLS.values()
    for name, code in pool.items()
}


# 交易日历基准标的（用于取得最近 N 个交易日）
CALENDAR_ETF = "510300"

# 默认展示的交易日数量
DEFAULT_WINDOW = 22


# ============================================================
# 通用辅助
# ============================================================

def _get_akshare():
    """导入 AkShare。"""
    try:
        import akshare as ak
    except ImportError as e:
        raise ImportError(
            "本模块需要安装 AkShare，请运行：pip install akshare"
        ) from e
    return ak


def _date_str(date, compact=False):
    """统一日期格式。"""
    ts = pd.Timestamp(date)
    return ts.strftime("%Y%m%d" if compact else "%Y-%m-%d")


def _normalize_code(code):
    """标准化为六位基金代码。"""
    code = str(code).strip()
    if "." in code:
        code = code.split(".")[0]
    if not code.isdigit() or len(code) != 6:
        raise ValueError(f"基金代码格式不正确：{code}")
    return code


def _market_of(code):
    """根据基金代码判断交易所：5 开头为上交所，1 开头为深交所。"""
    code = _normalize_code(code)
    if code.startswith("5"):
        return "SH"
    if code.startswith("1"):
        return "SZ"
    raise ValueError(f"无法识别基金 {code} 所属交易所")


def _get_trading_days(n, end=None):
    """
    取得截至 end（默认最近）的最近 n + 1 个交易日。

    多取一天是为了计算首日的份额变化基准。
    """
    ak = _get_akshare()

    end_date = _date_str(end) if end else datetime.today().strftime("%Y-%m-%d")
    start_dt = pd.Timestamp(end_date) - pd.Timedelta(days=120)
    start_date = _date_str(start_dt)

    try:
        raw = ak.fund_etf_hist_em(
            symbol=CALENDAR_ETF,
            period="daily",
            start_date=start_date.replace("-", ""),
            end_date=end_date.replace("-", ""),
            adjust="",
        )
    except Exception as e:
        raise RuntimeError(f"获取交易日历失败：{e}") from e

    if raw is None or raw.empty:
        raise ValueError("未获取到交易日历数据")

    dates = pd.to_datetime(raw["日期"], errors="coerce").dt.strftime("%Y-%m-%d")
    dates = [d for d in dates.dropna().tolist() if d <= end_date]

    if len(dates) < n + 1:
        raise ValueError(f"交易日数量不足，需要 {n + 1} 天，实际 {len(dates)} 天")

    return dates[-(n + 1):]


# ============================================================
# 份额数据：上交所 / 深交所
# ============================================================

def fetch_share_snapshots_sh(dates, max_workers=6):
    """
    批量获取上交所多个交易日的市场份额快照，按日并发请求。

    上交所接口每天返回一次全市场快照，多个基金共享同一份快照，
    因此先按交易日取回再筛选基金，避免重复请求。

    返回：dict {日期: DataFrame}
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    ak = _get_akshare()

    def fetch_one(date):
        try:
            raw = ak.fund_etf_scale_sse(date=_date_str(date, compact=True))
            if raw is not None and not raw.empty:
                raw = raw.copy()
                raw["基金代码"] = raw["基金代码"].astype(str).str.zfill(6)
                return date, raw
        except Exception:
            pass
        return date, None

    snapshots = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(fetch_one, d) for d in dates]
        for future in as_completed(futures):
            date, raw = future.result()
            snapshots[date] = raw

    return snapshots


def get_share_sh(code, dates, snapshots=None):
    """
    获取上交所基金在指定日期的每日份额。

    参数：
        snapshots: 预先取好的按日市场快照，避免重复请求。
    """
    code = _normalize_code(code)

    if snapshots is None:
        snapshots = fetch_share_snapshots_sh(dates)

    result = {}
    for d in dates:
        raw = snapshots.get(d)
        if raw is None or raw.empty:
            result[d] = float("nan")
            continue
        match = raw[raw["基金代码"] == code]
        if match.empty:
            result[d] = float("nan")
        else:
            result[d] = pd.to_numeric(match.iloc[0]["基金份额"], errors="coerce")

    return pd.Series(result, name="基金份额")


def get_share_sz(code, dates):
    """
    获取深交所基金在指定日期的每日份额。

    深交所接口按区间返回日频数据，一次请求即可。
    """
    ak = _get_akshare()
    code = _normalize_code(code)

    start = _date_str(dates[0], compact=True)
    end = _date_str(dates[-1], compact=True)

    try:
        raw = ak.fund_scale_daily_szse(
            start_date=start,
            end_date=end,
            symbol="ETF",
        )
    except Exception as e:
        raise RuntimeError(f"获取深交所份额失败：{e}") from e

    if raw is None or raw.empty:
        return pd.Series({d: float("nan") for d in dates}, name="基金份额")

    raw = raw.copy()
    raw["基金代码"] = raw["基金代码"].astype(str).str.zfill(6)
    raw["日期"] = pd.to_datetime(raw["日期"], errors="coerce").dt.strftime("%Y-%m-%d")

    match = raw[
        (raw["基金代码"] == code) & (raw["日期"].isin(dates))
    ].copy()

    match["基金份额"] = pd.to_numeric(match["基金份额"], errors="coerce")
    series = match.set_index("日期")["基金份额"]

    return series.reindex(dates).rename("基金份额")


def get_etf_share(code, dates, market=None, snapshots=None):
    """获取单只 ETF 每日份额，自动按交易所路由。"""
    if market is None:
        market = _market_of(code)

    if market == "SH":
        return get_share_sh(code, dates, snapshots=snapshots)
    if market == "SZ":
        return get_share_sz(code, dates)

    raise ValueError(f"不支持的交易所：{market}")


# ============================================================
# 单位净值
# ============================================================

def get_etf_nav(code, start, end):
    """
    获取单只场内基金在指定区间的原始单位净值（不复权）。

    返回以日期为索引、字段为「单位净值」的 Series。
    """
    ak = _get_akshare()
    code = _normalize_code(code)

    try:
        raw = ak.fund_exchange_nav_hist_em(
            fund=code,
            start_date=_date_str(start, compact=True),
            end_date=_date_str(end, compact=True),
        )
    except Exception as e:
        raise RuntimeError(f"获取基金 {code} 单位净值失败：{e}") from e

    if raw is None or raw.empty:
        return pd.Series(dtype=float, name="单位净值")

    raw = raw.copy()
    raw["净值日期"] = pd.to_datetime(raw["净值日期"], errors="coerce").dt.strftime("%Y-%m-%d")
    raw["单位净值"] = pd.to_numeric(raw["单位净值"], errors="coerce")
    raw = raw.dropna(subset=["净值日期"])

    series = raw.set_index("净值日期")["单位净值"]
    series = series[~series.index.duplicated(keep="last")]

    return series.sort_index().rename("单位净值")


# ============================================================
# 净流入计算
# ============================================================

def calc_etf_flow(code, dates, name=None, market=None, snapshots=None):
    """
    计算单只 ETF 的每日净流入（亿元）。

    净流入 = (当日份额 - 上一交易日份额) × 当日单位净值 / 1e8

    返回 DataFrame，索引为日期，包含：
        Share(份额)、NAV(单位净值)、Flow(净流入亿元)
    """
    share = get_etf_share(code, dates, market=market, snapshots=snapshots)
    nav = get_etf_nav(code, dates[0], dates[-1])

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
):
    """
    生成资金流看板：最近 days 个交易日的分类净流入表。

    参数：
        etf_pool: ETF 名称 -> 代码 的字典，默认使用沪深300篮子
        days:     展示的交易日数量，默认 22
        end:      截止日期，默认最近
        include_total: 是否计算「合计」列

    返回：
        DataFrame，索引为日期（Y-m-d），每只 ETF 一列（亿元），
        可选首列「合计」。
    """
    if etf_pool is None:
        etf_pool = ALL_FLOW_ETF_POOL

    all_dates = _get_trading_days(days, end=end)
    show_dates = all_dates[1:]
    columns = []

    # 沪市基金共享同一份按日市场快照，只取一次
    has_sh = any(_market_of(code) == "SH" for code in etf_pool.values())
    snapshots = fetch_share_snapshots_sh(all_dates) if has_sh else None

    for name, code in etf_pool.items():
        market = _market_of(code)
        df = calc_etf_flow(
            code,
            all_dates,
            name=name,
            market=market,
            snapshots=snapshots if market == "SH" else None,
        )
        columns.append(df["Flow"].reindex(show_dates).rename(name))

    board = pd.concat(columns, axis=1)
    board.index.name = "日期"

    if include_total:
        board.insert(0, "合计", board.sum(axis=1, min_count=1))

    return board


def format_flow_board(board, digits=2):
    """
    将资金流看板格式化为对齐的文本表格（各列单位：亿元）。
    """
    header = ["日期"] + list(board.columns)
    rows = []

    for date, row in board.iterrows():
        cells = [str(date)]
        for value in row:
            if pd.isna(value):
                cells.append("—")
            else:
                cells.append(f"{value:+.{digits}f}")
        rows.append(cells)

    all_rows = [header] + rows
    widths = [
        max(len(r[i]) for r in all_rows)
        for i in range(len(header))
    ]

    lines = []
    lines.append("  ".join(h.ljust(w) for h, w in zip(header, widths)))
    lines.append("  ".join("-" * w for w in widths))
    for cells in rows:
        lines.append("  ".join(c.ljust(w) for c, w in zip(cells, widths)))

    return "\n".join(lines)


def get_flow_report(days=DEFAULT_WINDOW, end=None):
    """生成可直接打印的资金流报告文本。"""
    board = get_flow_board(days=days, end=end)

    lines = [
        f"宽基 ETF 分类净流入 · 最近 {days} 个交易日（亿元）",
        "=" * 60,
        "口径：份额变化 × 资金归属日单位净值（估算）",
        f"ETF数量：{len(ALL_FLOW_ETF_POOL)} 只",
        "",
        format_flow_board(board),
        "",
        f"数据截至：{board.index[-1]}",
    ]
    return "\n".join(lines)


# ============================================================
# 信息查询
# ============================================================

def list_flow_etfs():
    """返回全部宽基 ETF 池。"""
    return dict(ALL_FLOW_ETF_POOL)
