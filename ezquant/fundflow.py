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
############六个模块:ETF池与基础配置\基础工具与缓存\获取基金份额\获取单位净值\计算每只ETF的每日资金流\汇总资金流看板数据
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
import os
import threading
import time

import pandas as pd


# ============================================================
# ETF 池，#建立变量，字典数据结构
# ============================================================

HS300_FLOW_ETF_POOL = {
    "300ETF": "510300",
    "HS300ETF": "510310",
    "华夏300": "510330",
    "沪深300ETF嘉实": "159919",
    "天弘300": "515330",
    "广发300": "510360",
}

#自动生成名称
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

#把八个 ETF 分类组织起来，装进一个更大的字典里，因为以后程序可以直接通过 FLOW_ETF_POOLS 获取全部八个分类，而不需要分别操作八个变量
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
#合并成37只 ETF 的总名单
ALL_FLOW_ETF_POOL = {
    name: code for pool in FLOW_ETF_POOLS.values() for name, code in pool.items()
}

CALENDAR_ETF = "510300" #借助沪深300 ETF 的历史行情获取交易日历，因为资金流计算需要比较相邻两个交易日的基金份额，不能简单地按自然日计算
DEFAULT_WINDOW = 22 #默认取最近22个交易日
DEFAULT_START = "2020-01-01" #默认历史数据起始日期
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[1] / "output" / "fundflow_cache" #保存已经获取的历史数据

# 上交所接口采用全局串行节流，避免多线程同时发起请求。
_SSE_REQUEST_LOCK = threading.Lock()


# ============================================================
# 基础工具与缓存
#数据规范化： 确保传入的基金代码、日期等信息符合程序要求。
#数据缓存： 已经下载过的数据尽量保存在本地，下次使用时直接读取，减少重复请求。
#函数名前面带下划线 _，通常表示这是模块内部使用的辅助函数，不是主要提供给外部调用的功能。
# ============================================================

def _get_akshare(): #引入 AkShare 数据接口，定义一个函数
    try: #try 的意思是尝试执行某段代码
        import akshare as ak #尝试导入 AkShare，并给它取一个简短名称 ak
    except ImportError as exc:#如果导入 AkShare 时发生了 ImportError（导入错误），就执行下面的处理
        raise ImportError("本模块需要 AkShare，请运行：pip install akshare") from exc
    return ak#成功则返回 ak，失败则提示安装 AkShare


def _date_str(date, compact=False): #统一日期格式
    return pd.Timestamp(date).strftime("%Y%m%d" if compact else "%Y-%m-%d")


def _normalize_code(code): #规范ETF代码，把传入的 ETF 代码清洗成标准的六位数字字符串
    code = str(code).strip().split(".")[0]
    if not code.isdigit() or len(code) != 6:#只要不是纯数字，或者长度不是6，就会报错
        raise ValueError(f"基金代码格式不正确：{code}")
    return code


def _market_of(code):  #判断ETF属于上交所还是深交所，因为同样是获取基金份额，上海和深圳需要走不同的数据通道
    code = _normalize_code(code)
    if code.startswith("5"):
        return "SH"
    if code.startswith("1"):
        return "SZ"
    raise ValueError(f"无法识别基金 {code} 所属交易所")


def _cache_root(cache_dir=None):  #确定并创建缓存目录
    root = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def _read_cache(path): #读取缓存，检查指定的缓存文件是否存在，如果存在，就读取其中的数据
    try:
        if path.exists():#Path(__file__).resolve().parents[1] / "output" / "fundflow_cache"
            return pd.read_pickle(path)#Pickle 是 Python 常用的数据序列化格式，可以把 Python 数据对象保存到文件中，再重新读取
    except Exception:
        # 缓存损坏时删除并重新请求
        try:
            path.unlink()
        except OSError:
            pass
    return None


def _write_cache(path, value): #保存缓存
    """先写临时文件再原子替换，避免中断留下半个缓存。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")#这里是生成一个临时文件路径
    value.to_pickle(temp)#把数据保存到临时文件中
    os.replace(temp, path)#把临时文件替换成正式缓存文件


def _empty_series(index, name): #生成空数据序列
    return pd.Series(float("nan"), index=index, name=name, dtype=float)


# ============================================================
# 交易日历
# ============================================================

def _get_trading_days_range(start, end=None):#给定一个开始日期和结束日期，获取这段时间内的全部交易日，并且额外获取开始日期之前的一个交易日
    """
    返回 [目标区间前一个交易日, start 至 end 的全部交易日]。
    前一个交易日用于计算 start 当日的份额变化。
    """
    ak = _get_akshare()#调用 _get_akshare()，拿到 AkShare 工具对象，后面就可以通过 ak.xxx() 调用数据接口
    start = pd.Timestamp(start).normalize()#标准化开始和结束日期
    end = pd.Timestamp(end).normalize() if end else pd.Timestamp.today().normalize()
    if start > end:
        raise ValueError("start 不能晚于 end")

    query_start = start - pd.Timedelta(days=20)#因为需要找到12月1日之前最近的一个交易日
    try:
        raw = ak.fund_etf_hist_em(#调用 AkShare 获取交易日历
            symbol=CALENDAR_ETF,#这里使用沪深300 ETF 的历史行情来辅助确定交易日
            period="daily",
            start_date=query_start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            adjust="",
        )
    except Exception as exc:
        raise RuntimeError(f"获取交易日历失败：{exc}") from exc

    if raw is None or raw.empty or "日期" not in raw.columns:#检查接口返回的数据
        raise ValueError("未获取到交易日历数据")

    dates = pd.to_datetime(raw["日期"], errors="coerce").dropna().dt.normalize()#提取、清洗交易日期
    dates = sorted(set(d for d in dates if d <= end))
    before = [d for d in dates if d < start]#找出基准交易日和展示交易日
    within = [d for d in dates if start <= d <= end]#找出基准交易日和展示交易日
    if not before:
        raise ValueError(
            f"交易日历没有找到 {start:%Y-%m-%d} 之前的基准交易日；"
            "请检查数据源历史覆盖范围。"
        )
    if not within:
        raise ValueError(f"{start:%Y-%m-%d} 至 {end:%Y-%m-%d} 没有交易日")
    return [_date_str(before[-1])] + [_date_str(d) for d in within]


def _get_trading_days(n, end=None):#获取最近N个交易日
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

def fetch_share_snapshots_sh(#每天上交所全市场的数据
    dates,#需要获取份额的交易日
    max_workers=1,#线程池最大工作线程数
    cache_dir=None,#缓存目录
    request_interval=1.0,#每次请求前等待时间
    max_retries=3,#失败后额外重试次数
    retry_backoff=(2, 5, 10),#每次重试前的等待时间
):
    """
    每个交易日请求一次上交所全市场快照。

    默认串行请求（max_workers=1），请求间隔1秒；失败后最多重试3次。
    重试等待依次为2/5/10秒。只有非空成功结果才写入缓存。
    max_workers参数保留兼容性；为保护接口，即使传入大于1，也会通过
    全局锁串行执行实际的上交所网络请求。
    """
    ak = _get_akshare()#准备缓存目录
    root = _cache_root(cache_dir) / "sse_daily"#上交所缓存目录
    snapshots = {}
    missing = []

    for date in dates:#先检查缓存，避免重复下载，以前下载过的数据不必重复下载，只请求缺失的日期
        key = _date_str(date)
        cached = _read_cache(root / f"{key}.pkl")
        if cached is not None and not cached.empty:
            snapshots[key] = cached
        else:
            missing.append(key)

    def fetch_one(date):#定义真正执行网络请求的小函数
        last_error = None
        total_attempts = max(1, int(max_retries) + 1)

        for attempt in range(1, total_attempts + 1):#循环请求，失败就重试
            try:
                # 锁覆盖等待和请求本身，确保不同线程也不会并发打到上交所。
                with _SSE_REQUEST_LOCK:
                    if request_interval and request_interval > 0:
                        time.sleep(float(request_interval))#让程序暂停指定秒数
                    raw = ak.fund_etf_scale_sse(date=date.replace("-", ""))#fund_etf_scale_sse，它的用途是获取指定交易日上交所全市场 ETF 份额数据

                if raw is None or raw.empty:#检查返回的数据，并规范基金代码
                    raise ValueError("接口返回空数据")

                raw = raw.copy()
                if "基金代码" not in raw.columns or "基金份额" not in raw.columns:#检查数据表是否包含两个必要字段
                    raise ValueError(f"接口字段不完整：{list(raw.columns)}")

                raw["基金代码"] = (#然后进行代码清洗
                    raw["基金代码"].astype(str)
                    .str.replace(r"\.0$", "", regex=True)
                    .str.zfill(6)
                )
                _write_cache(root / f"{date}.pkl", raw)#将当天完整的上交所份额数据保存到缓存，然后返回日期和数据表
                return date, raw

            except Exception as exc:#这段代码负责处理失败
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

    if missing:#这部分涉及 Python 的多线程知识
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
                if isinstance(result, pd.DataFrame):#如果获取成功，就把数据表存入snapshots，如果获取失败，就将该日期记为 None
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


def get_share_sh(code, dates, snapshots=None):#从全市场快照中提取某只ETF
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
        match = raw[raw["基金代码"].astype(str).str.zfill(6) == code]#从当天全市场 ETF 数据中，找出基金代码等于目标 ETF 代码的那一行
        values[date] = (#如果找到了，取第一行的基金份额；转换成数值；保存到 values 字典中。
            pd.to_numeric(match.iloc[0]["基金份额"], errors="coerce")
            if not match.empty else float("nan")#如果没有找到：记录为 NaN，表示缺失数据。
        )
    return pd.Series(values, name="基金份额", dtype=float)#把字典转换成 Pandas 的 Series


# ============================================================
# 深交所份额：区间一次请求，多只 ETF 复用
# ============================================================

def get_share_sz_raw(dates, cache_dir=None):#传入需要的日期范围，返回深交所 ETF 份额原始数据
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

    frames = []#创建用于保存结果的容器
    failed_months = []

    months = pd.period_range(start=start, end=end, freq="M")#把日期区间拆成自然月
    for period in months:#逐月确定实际请求日期
        month_start = max(start, period.start_time.normalize())
        month_end = min(end, period.end_time.normalize())
        start_s = month_start.strftime("%Y%m%d")
        end_s = month_end.strftime("%Y%m%d")
        cache_path = root / f"{period}.pkl"#检查月度缓存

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
                raw = ak.fund_scale_daily_szse(#调用深交所份额接口，fund_scale_daily_szse它获取指定日期区间内深交所 ETF 的份额数据
                    start_date=start_s,
                    end_date=end_s,
                    symbol="ETF",
                )
                if raw is None or raw.empty:
                    raise ValueError("接口返回空数据")
                required = {"基金代码", "日期", "基金份额"}#请求成功后，程序会检查，缺少任何一个字段，都无法完成后续计算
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

        raw = raw.copy()#清洗深交所返回的数据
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

    result = pd.concat(frames, ignore_index=True)#把所有月份的数据合并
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



def get_share_sz(code, dates, raw_df=None, cache_dir=None):#从深交所原始数据中提取某只ETF，后续计算一只 ETF 的资金流时，只需要目标 ETF 的数据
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


def get_etf_share(code, dates, market=None, snapshots=None, sz_raw=None, cache_dir=None):#统一上交所和深交所的份额获取入口，不需要每次都自己判断交易所，然后选择不同函数
    market = market or _market_of(code)
    if market == "SH":
        return get_share_sh(code, dates, snapshots=snapshots)
    if market == "SZ":
        return get_share_sz(code, dates, raw_df=sz_raw, cache_dir=cache_dir)
    raise ValueError(f"不支持的交易所：{market}")


# ============================================================
# 单位净值：按 ETF + 区间缓存
# ============================================================

def get_etf_nav(code, start, end, cache_dir=None):#获取ETF每天的单位净值
    ak = _get_akshare()#准备数据获取工具和参数，获取AkShare数据接口
    code = _normalize_code(code)#把ETF代码规范化为六位数字
    start_s, end_s = _date_str(start), _date_str(end)#统一开始日期和结束日期格式
    path = _cache_root(cache_dir) / "nav" / f"{code}_{start_s}_{end_s}.pkl"#检查缓存
    cached = _read_cache(path)
    if cached is not None and not cached.empty:
        return cached.rename("单位净值")

    try:#从AkShare获取净值：fund_exchange_nav_hist_em()，获取指定ETF在指定日期区间内的历史单位净值
        raw = ak.fund_exchange_nav_hist_em(
            fund=code,
            start_date=_date_str(start, compact=True),
            end_date=_date_str(end, compact=True),
        )
    except Exception as exc:
        raise RuntimeError(f"获取基金 {code} 单位净值失败：{exc}") from exc

    if raw is None or raw.empty:#清洗原始数据
        print(f"[资金流] {code} 净值接口返回空数据，本次不缓存")
        return pd.Series(dtype=float, name="单位净值")
    raw = raw.copy()
    raw["净值日期"] = pd.to_datetime(raw["净值日期"], errors="coerce").dt.strftime("%Y-%m-%d")
    raw["单位净值"] = pd.to_numeric(raw["单位净值"], errors="coerce")
    raw = raw.dropna(subset=["净值日期"])
    series = (#整理成Series并缓存
        raw.drop_duplicates("净值日期", keep="last")
        .set_index("净值日期")["单位净值"].sort_index()
    )
    if not series.empty:#如果数据不为空，就写入缓存，然后返回净值序列
        _write_cache(path, series)
    return series.rename("单位净值")


# ============================================================
# 净流入计算与看板
# ============================================================

def calc_etf_flow(#把每日份额变化和单位净值结合起来，计算资金流
    code, dates, name=None, market=None, snapshots=None, sz_raw=None, cache_dir=None
):
    """计算单只ETF资金流；dates必须包含展示区间前一个交易日。"""
    dates = [_date_str(d) for d in dates]#统一日期格式
    share = get_etf_share(#获取每日份额，这一步调用第三模块学过的统一接口。如果是上交所ETF，就使用上交所份额数据；如果是深交所ETF，就使用深交所份额数据。
        code, dates, market=market, snapshots=snapshots,
        sz_raw=sz_raw, cache_dir=cache_dir,
    )
    nav = get_etf_nav(code, dates[0], dates[-1], cache_dir=cache_dir)#获取每日单位净值
    df = pd.DataFrame({"Share": share})#把份额和净值合并
    df["NAV"] = nav.reindex(df.index)#把份额和净值合并
    df["Flow"] = df["Share"].diff() * df["NAV"] / 1e8#真正计算资金流的公式，diff() 是Pandas的一个函数，作用是计算当前行与上一行的差值；
    df.index.name = "Date"#设置索引并返回
    return df


def get_flow_board(#是一个总调度函数，它自己不负责具体的资金流公式，而是组织数据获取和计算工作
    etf_pool=None,
    days=DEFAULT_WINDOW,#days 和 start：两种日期指定方式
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
    if etf_pool is None:#确定ETF池
        etf_pool = ALL_FLOW_ETF_POOL
    if not etf_pool:
        raise ValueError("etf_pool不能为空")

    if start is not None:#确定交易日期
        all_dates = _get_trading_days_range(start, end=end)
    else:
        all_dates = _get_trading_days(days, end=end)

    show_dates = all_dates[1:]
    columns = []#提前批量获取份额数据，创建一个空列表，用于存放每只ETF最终计算出来的资金流Series

    sh_codes = [c for c in etf_pool.values() if _market_of(c) == "SH"]#分别筛选上交所和深交所ETF
    sz_codes = [c for c in etf_pool.values() if _market_of(c) == "SZ"]#分别筛选上交所和深交所ETF

    snapshots = (#如果ETF池里存在上交所ETF，就提前获取上交所份额快照
        fetch_share_snapshots_sh(
            all_dates,
            max_workers=sh_max_workers,
            cache_dir=cache_dir,
            request_interval=sh_request_interval,
            max_retries=sh_max_retries,
        )
        if sh_codes else None
    )
    sz_raw = get_share_sz_raw(all_dates, cache_dir=cache_dir) if sz_codes else None#如果有深交所ETF，就提前获取深交所份额原始数据

    for idx, (name, code) in enumerate(etf_pool.items(), start=1):#遍历ETF，逐只计算资金流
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

    board = pd.concat(columns, axis=1)#把37只ETF合并成一张表
    board.index.name = "日期"
    if include_total:
        board.insert(0, "合计", board.sum(axis=1, min_count=1))
    return board


def build_flow_category_board(detail_board):#接收已经计算好的ETF明细表，把37只ETF按照8个分类分别汇总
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


def get_flow_category_board(#对外提供一个更方便的调用入口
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


def format_flow_board(board, digits=2):#负责格式化数据表格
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


def get_flow_report(days=DEFAULT_WINDOW, end=None):#负责生成完整的资金流文本报告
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


def list_flow_etfs():#返回全部ETF名单的一个字典副本
    return dict(ALL_FLOW_ETF_POOL)
