"""
ETF 资金规模监控模块
==================
口径（2026-12 起，由「每日资金流」改造为「每日资金规模」）：
    每日资金规模（亿元） = 当日单位净值 × 当日基金份额 / 1e8

资金规模是每日时点存量，不是每日资金流，也不是累计资金流。
缓存中同时保留 Share（份额）和 NAV（单位净值）原始字段，Scale 由二者
逐日本地计算得到；历史数据一次性迁移时无需重新下载份额或净值。

份额数据：
- 上交所：fund_etf_scale_sse，按交易日获取全市场快照
- 深交所：fund_scale_daily_szse，按区间获取日频份额
- 单位净值：fund_exchange_nav_hist_em，不复权
- 交易日历：fund_etf_hist_sina

历史数据缓存于 output/fundflow_cache。空数据和失败请求不会写入缓存。
无效净值（0 或负数）统一按缺失值存为 NaN，资金规模缺失日期也保持 NaN，
曲线端直接跳过这些日期，避免把空数据画成 0 造成误差。
############六个模块:ETF池与基础配置\基础工具与缓存\获取基金份额\获取单位净值\计算每只ETF的每日资金规模\汇总资金规模看板数据
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
import os
import shutil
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

# 沪深300 分类池扩展 ETF。
# 按业务要求全部归入沪深300分类，不核实、不按跟踪指数再分类或去重。
# 沿用与原有 ETF 完全相同的份额采集、NAV 获取、资金流计算与缓存机制：
#   - 份额/NAV/资金流缓存均按 ETF 代码分文件（nav/{code}.pkl、etf_daily/{code}.pkl），
#     新增代码只会创建自己的新文件，不会触碰原有 ETF 的 PKL。
#   - 上交所快照与深交所月度份额复用同一份共享缓存，只补充缺失日期。
HS300_EXTENDED_FLOW_ETF_POOL = {
    f"沪深300-{code}": code
    for code in [
        "515380", "515390", "510350", "159925",
        "515660", "159673", "159300", "510380",
    ]
}

HS300_FLOW_ETF_POOL.update(HS300_EXTENDED_FLOW_ETF_POOL)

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
    for code in ["159915", "159952", "159977", "159948", "159957", "159205"]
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

# 分类池扩展 ETF：按业务指定分类直接加入，不核实实际跟踪指数、不去重。
# 与沪深300扩容完全一致：沿用同一套份额采集、NAV 获取、资金流计算与
# 按代码分文件的缓存机制（nav/{code}.pkl、etf_daily/{code}.pkl）。
CHINEXT_EXTENDED_FLOW_ETF_POOL = {
    f"创业板-{code}": code for code in ["159971", "159908"]
}
CHINEXT50_EXTENDED_FLOW_ETF_POOL = {
    f"创业板50-{code}": code for code in ["159681"]
}
STAR50_EXTENDED_FLOW_ETF_POOL = {
    f"科创50-{code}": code
    for code in [
        "588940", "589360", "588870",
        "589850", "588460", "588950",
    ]
}
CSI500_EXTENDED_FLOW_ETF_POOL = {
    f"中证500-{code}": code for code in ["510510", "561550", "159820"]
}
CSI1000_EXTENDED_FLOW_ETF_POOL = {
    f"中证1000-{code}": code for code in ["159680"]
}

CHINEXT_FLOW_ETF_POOL.update(CHINEXT_EXTENDED_FLOW_ETF_POOL)
CHINEXT50_FLOW_ETF_POOL.update(CHINEXT50_EXTENDED_FLOW_ETF_POOL)
STAR50_FLOW_ETF_POOL.update(STAR50_EXTENDED_FLOW_ETF_POOL)
CSI500_FLOW_ETF_POOL.update(CSI500_EXTENDED_FLOW_ETF_POOL)
CSI1000_FLOW_ETF_POOL.update(CSI1000_EXTENDED_FLOW_ETF_POOL)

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

# 资金流统一计算与采集起始日期。
# 只影响业务计算与展示区间；已有缓存中更早的历史数据原样保留，不删除、不重建。
DEFAULT_START = "2024-01-01"
FLOW_DISPLAY_START = "2024-01-01"

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output"
DEFAULT_CACHE_DIR = OUTPUT_DIR / "fundflow_cache" #保存已经获取的历史数据
FLOW_DETAIL_CSV = OUTPUT_DIR / "宽基ETF_日度资金流.csv"
FLOW_CATEGORY_CSV = OUTPUT_DIR / "宽基ETF_指数分类日度资金流.csv"
# 资金规模计算公式版本。
# 修改计算口径时，将版本号加 1，旧缓存会用已存的 Share/NAV 本地重算，不联网。
# v3：由「每日资金流 Share.diff()×NAV」改为「每日资金规模 Share×NAV」。
FLOW_CACHE_VERSION = 3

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


def _read_cache(path): #读取PKL缓存，检查指定的缓存文件是否存在，如果存在，就读取其中的数据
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


def _verify_pickle_file(path, expected_type=None):
    """校验临时文件可正常反序列化且非空。返回 (是否通过, 原因)。"""
    try:
        obj = pd.read_pickle(path)
    except Exception as exc:
        return False, f"临时文件无法读取：{exc}"

    if expected_type is not None and not isinstance(obj, expected_type):
        return False, f"临时文件类型异常：{type(obj).__name__}"

    if isinstance(obj, (pd.DataFrame, pd.Series)) and obj.empty:
        return False, "临时文件为空"

    return True, ""


def _write_cache(path, value): #保存缓存，先写临时文件，确认没有问题后再替换，安全性更高
    """安全写入：临时文件 → 校验 → 备份 → 原子替换。

    备份策略（明确保留策略）：
      - 每个缓存最多保留 1 个 ``{name}.pkl.bak``，即上一个版本，用于人工回滚；
      - 单槽覆盖，不会无限累积；
      - 成功写入后不删除备份；
      - 任一步失败都保留原 ``.pkl`` 不变，并清理 ``.tmp``；
      - 写入校验失败时不会产生新的 ``.bak``。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    temp = path.with_suffix(path.suffix + ".tmp")#这里是生成一个临时文件路径
    try:
        value.to_pickle(temp)#把数据保存到临时文件中
        ok, reason = _verify_pickle_file(temp, type(value))
        if not ok:
            raise RuntimeError(f"缓存写入校验失败：{reason}")
    except Exception:
        # 校验或序列化失败：清理临时文件，原缓存与备份都不动。
        try:
            temp.unlink()
        except OSError:
            pass
        raise

    if path.exists():
        backup = path.with_suffix(path.suffix + ".bak")
        try:
            shutil.copy2(path, backup)
        except OSError:
            pass

    try:
        os.replace(temp, path)#把临时文件替换成正式缓存文件
    except Exception:
        # 替换失败：清理临时文件，保留原缓存。
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def _empty_series(index, name): #生成空数据序列
    return pd.Series(float("nan"), index=index, name=name, dtype=float)


def calc_scale(share, nav):#资金规模核心计算公式
    """逐日计算 ETF 资金规模（亿元）= 单位净值 × 基金份额 / 1e8。

    资金规模是当日时点存量，只依赖当日的份额与净值，不需要前一交易日数据。
    份额或净值任一为 NaN（含净值 0/负数）时结果为 NaN，不补零。
    接受标量或 Series，返回与输入同构的对象。
    """
    product = pd.to_numeric(share, errors="coerce") * pd.to_numeric(nav, errors="coerce")
    # 净值 0/负数不是有效净值，一律按缺失处理。
    if hasattr(nav, "gt"):
        valid_nav = pd.to_numeric(nav, errors="coerce") > 0
        product = product.where(valid_nav)
    else:
        try:
            if float(nav) <= 0:
                product = float("nan")
        except (TypeError, ValueError):
            product = float("nan")
    return product / 1e8


# ============================================================
# 交易日历
# ============================================================


def _get_trading_days_range(start, end=None):#f获取指定日期范围内的交易日
    """
    返回 [目标区间前一个交易日, start 至 end 的全部交易日]。
    使用新浪 ETF 历史行情确定交易日历。
    前一个交易日用于计算 start 当日的份额变化。
    """
    ak = _get_akshare()

    start = pd.Timestamp(start).normalize()
    end = pd.Timestamp(end).normalize() if end else pd.Timestamp.today().normalize()

    if start > end:
        raise ValueError("start 不能晚于 end")

    # CALENDAR_ETF 是 510300，属于上交所 ETF。
    # 新浪接口要求市场前缀，例如 sh510300。
    calendar_symbol = f"sh{CALENDAR_ETF}"

    try:
        raw = ak.fund_etf_hist_sina(
            symbol=calendar_symbol
        )
    except Exception as exc:
        raise RuntimeError(
            f"使用新浪接口获取交易日历失败：{exc}"
        ) from exc

    if raw is None or raw.empty or "date" not in raw.columns:
        raise ValueError(
            f"新浪接口未获取到 {calendar_symbol} 的交易日历数据"
        )

    # 新浪返回完整历史行情，按目标日期范围筛选。
    dates = pd.to_datetime(
        raw["date"], errors="coerce"
    ).dropna().dt.normalize()

    dates = sorted(set(d for d in dates if d <= end))

    before = [d for d in dates if d < start]
    within = [d for d in dates if start <= d <= end]

    if not before:
        raise ValueError(
            f"交易日历没有找到 {start:%Y-%m-%d} 之前的基准交易日；"
            "请检查新浪数据的历史覆盖范围。"
        )

    if not within:
        raise ValueError(
            f"{start:%Y-%m-%d} 至 {end:%Y-%m-%d} 没有交易日"
        )

    return (
        [_date_str(before[-1])]
        + [_date_str(d) for d in within]
    )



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
                    try:
                        raw = ak.fund_etf_scale_sse(date=date.replace("-", ""))#fund_etf_scale_sse，它的用途是获取指定交易日上交所全市场 ETF 份额数据
                    except (KeyError, IndexError) as exc:
                        # akshare 在交易所尚未发布该日数据时，
                        # 会对空表取列名并抛出 KeyError。
                        raise ValueError(
                            "交易所尚未发布该日份额数据（接口返回空表）"
                        ) from exc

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
                        f"[资金流] {date} 上交所快照："
                        f"第 {attempt}/{total_attempts} 次请求失败：{exc}；"
                        f"{wait} 秒后重试"
                    )
                    time.sleep(wait)

        return date, last_error

    if missing:#这部分涉及 Python 的多线程知识
        print(
            f"[资金流] 上交所快照：本地缓存命中 {len(snapshots)} 天，"
            f"待请求 {len(missing)} 天；请求串行执行，"
            f"单次失败最多重试 {max_retries} 次"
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
                    print(
                        f"[资金流] {date} 上交所快照："
                        f"重试后仍失败，未写入缓存，"
                        f"该日按缺失值处理：{result}"
                    )

    success_count = sum(
        isinstance(snapshots.get(d), pd.DataFrame) and not snapshots[d].empty
        for d in [_date_str(x) for x in dates]
    )
    failed_count = len(dates) - success_count
    if failed_count:
        print(
            f"[资金流] 上交所快照本轮：可用 {success_count} 天"
            f"（含本地缓存），失败 {failed_count} 天；"
            f"失败日期按缺失值处理，不写入缓存，下次运行会重试"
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
# 深交所份额：区间一次请求，多只 ETF 复用，按区间获取深交所 ETF 份额
# ============================================================

def get_share_sz_raw(dates, cache_dir=None):
    """
    获取深交所ETF份额数据，按自然月缓存。

    缓存规则：
    1. 每个自然月使用一个 YYYY-MM.pkl 文件。
    2. 历史月份只有在缓存覆盖本次需要的全部交易日时才复用。
    3. 缓存缺少所需日期时，重新请求该自然月数据。
    4. 当前月份每次运行都尝试刷新。
    5. 刷新失败时，旧缓存能覆盖的日期照常使用。
    6. 只将字段完整、日期覆盖合格的数据写入缓存。
    7. 仍然缺失的日期按缺失值处理，不中断计算。
    """
    ak = _get_akshare()

    # ---------- 1. 整理日期 ----------
    if dates is None:
        raise ValueError("深交所份额查询日期不能为空")

    dates = sorted({
        _date_str(d)
        for d in dates
    })

    if not dates:
        raise ValueError("深交所份额查询日期不能为空")

    start = pd.Timestamp(dates[0]).normalize()
    end = pd.Timestamp(dates[-1]).normalize()

    root = _cache_root(cache_dir) / "szse_monthly"
    root.mkdir(parents=True, exist_ok=True)

    frames = []
    failed_months = []

    # ---------- 2. 数据标准化 ----------
    required = {"基金代码", "日期", "基金份额"}

    def normalize_data(data):
        if data is None or not isinstance(data, pd.DataFrame):
            return pd.DataFrame(columns=list(required))

        if data.empty or not required.issubset(data.columns):
            return pd.DataFrame(columns=list(required))

        result = data.copy()

        result["基金代码"] = (
            result["基金代码"]
            .astype(str)
            .str.replace(r"\.0$", "", regex=True)
            .str.strip()
            .str.zfill(6)
        )

        result["日期"] = pd.to_datetime(
            result["日期"], errors="coerce"
        ).dt.strftime("%Y-%m-%d")

        result["基金份额"] = pd.to_numeric(
            result["基金份额"], errors="coerce"
        )

        result = result.dropna(
            subset=["日期", "基金份额"]
        )

        result = result[
            result["基金代码"].str.fullmatch(r"\d{6}", na=False)
        ]

        result = result.drop_duplicates(
            subset=["基金代码", "日期"],
            keep="last",
        )

        return result.sort_values(
            ["日期", "基金代码"]
        ).reset_index(drop=True)

    def covers_dates(data, expected_dates):
        """检查数据是否覆盖本次需要的全部交易日。"""
        if data is None or data.empty:
            return False

        available_dates = set(data["日期"].dropna().astype(str))
        missing_dates = [
            d for d in expected_dates
            if d not in available_dates
        ]

        return not missing_dates

    # ---------- 3. 按自然月读取或更新 ----------
    months = pd.period_range(
        start=start,
        end=end,
        freq="M",
    )

    today = pd.Timestamp.today().normalize()
    current_month = today.to_period("M")

    for period in months:
        # 本次查询在这个月份实际需要的交易日。
        expected_dates = [
            d for d in dates
            if pd.Timestamp(d).to_period("M") == period
        ]

        if not expected_dates:
            continue

        cache_path = root / f"{period}.pkl"

        # 读取并标准化旧缓存。
        cached = normalize_data(
            _read_cache(cache_path)
        )

        cache_complete = covers_dates(
            cached,
            expected_dates,
        )

        is_current_month = period == current_month

        # 历史月份：缓存覆盖全部所需日期，直接复用。
        # 当前月份：始终尝试刷新。
        if (
            not is_current_month
            and cache_complete
        ):
            frames.append(cached)
            print(
                f"[资金流] 深交所份额 {period}："
                f"本地缓存已覆盖本次需要的 "
                f"{len(expected_dates)} 个交易日，未请求接口"
            )
            continue

        # 缓存不完整时，重新请求完整自然月。
        # 当前月份只请求到今天，避免请求未来日期。
        request_start = period.start_time.normalize()
        request_end = min(
            period.end_time.normalize(),
            today,
        )

        start_s = request_start.strftime("%Y%m%d")
        end_s = request_end.strftime("%Y%m%d")

        raw = None
        last_error = None

        for attempt in range(1, 4):
            try:
                response = ak.fund_scale_daily_szse(
                    start_date=start_s,
                    end_date=end_s,
                    symbol="ETF",
                )

                if response is None or response.empty:
                    raise ValueError("接口返回空数据")

                missing = required.difference(response.columns)
                if missing:
                    raise ValueError(
                        f"接口缺少字段：{sorted(missing)}"
                    )

                normalized = normalize_data(response)

                if normalized.empty:
                    raise ValueError("接口数据标准化后为空")

                # 不完整的数据不能覆盖已有缓存。
                missing_dates = [
                    d for d in expected_dates
                    if d not in set(normalized["日期"])
                ]

                if missing_dates:
                    raise ValueError(
                        "接口返回数据缺少本次需要的日期："
                        + ", ".join(missing_dates[:10])
                    )

                raw = normalized
                break

            except Exception as exc:
                last_error = exc

                if attempt < 3:
                    wait = (2, 5)[attempt - 1]

                    print(
                        f"[资金流] 深交所份额 {period}："
                        f"第 {attempt}/3 次尝试未通过：{exc}；"
                        f"{wait} 秒后重试"
                    )
                    time.sleep(wait)

        # ---------- 4. 请求成功：写入完整月缓存 ----------
        if raw is not None and not raw.empty:
            _write_cache(cache_path, raw)
            frames.append(raw)

            print(
                f"[资金流] 深交所份额 {period}："
                f"接口返回 {len(raw)} 行，覆盖本次需要的 "
                f"{len(expected_dates)} 个交易日，已写入月缓存"
            )
            time.sleep(0.3)
            continue

        # ---------- 5. 请求失败：检查旧缓存能否兜底 ----------
        if cache_complete:
            frames.append(cached)

            print(
                f"[资金流] 深交所份额 {period}："
                f"本次接口未能提供全部所需日期，改用本地缓存"
                f"（缓存已覆盖本次需要的全部交易日）。"
                f"接口错误：{last_error}"
            )
        else:
            missing_dates = [
                d for d in expected_dates
                if d not in set(cached["日期"])
            ]

            failed_months.append(
                (str(period), last_error, missing_dates)
            )

            frames.append(cached)

            print(
                f"[资金流] 深交所份额 {period}："
                f"本次接口未能提供全部所需日期，本地缓存也未覆盖，"
                f"这些日期按缺失处理：{', '.join(missing_dates[:10])}"
            )

    # ---------- 6. 汇总未取全的日期 ----------
    if failed_months:
        details = []

        for month, error, missing_dates in failed_months:
            details.append(
                f"{month} 缺少 {', '.join(missing_dates[:10])}"
                f"（接口错误：{error}）"
            )

        print(
            "[资金流] 深交所份额未能取全，"
            "这些日期按缺失值处理，其余日期照常计算："
            + " | ".join(details)
        )

    if not frames:
        print(
            "[资金流] 深交所份额接口没有取得任何有效数据，"
            "本次深市 ETF 的资金流按缺失值处理"
        )
        return pd.DataFrame(columns=list(required))

    # ---------- 7. 合并并返回 ----------
    result = pd.concat(
        frames,
        ignore_index=True,
    )

    result = normalize_data(result)

    # 只保留本次查询需要的日期。
    result = result[
        result["日期"].isin(dates)
    ].copy()

    # 合并后仍缺失的日期只提示，不中断计算。
    available_dates = set(result["日期"])
    missing_dates = [
        d for d in dates
        if d not in available_dates
    ]

    if missing_dates:
        print(
            "[资金流] 深交所份额合并后仍缺少交易日，"
            "这些日期按缺失值处理："
            + ", ".join(missing_dates[:20])
        )

    return result.sort_values(
        ["日期", "基金代码"]
    ).reset_index(drop=True)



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


def get_etf_nav(code, start, end, cache_dir=None):
    """
    NAV 增量缓存：
    1. 每只 ETF 使用一个独立缓存文件。
    2. 自动合并旧版区间缓存。
    3. 缺少历史前段或新增后段时，只请求缺失区间。
    4. 已有数据覆盖请求区间时，刷新末尾7个自然日。
    """
    ak = _get_akshare()
    code = _normalize_code(code)

    start_date = pd.Timestamp(start).normalize()
    end_date = pd.Timestamp(end).normalize()

    if start_date > end_date:
        raise ValueError("NAV开始日期不能晚于结束日期")

    start_s = _date_str(start_date)
    end_s = _date_str(end_date)

    nav_root = _cache_root(cache_dir) / "nav"
    cache_path = nav_root / f"{code}.pkl"

    def normalize_series(data):
        if data is None or len(data) == 0:
            return pd.Series(dtype=float, name="单位净值")

        if isinstance(data, pd.DataFrame):
            if "单位净值" not in data.columns:
                return pd.Series(dtype=float, name="单位净值")
            data = data["单位净值"]

        # 清洗过程会丢失 attrs，这里先保存再还原。
        preserved = dict(getattr(data, "attrs", {}) or {})

        result = data.copy()
        result.index = pd.to_datetime(
            result.index, errors="coerce"
        )
        result = result[~result.index.isna()]
        result.index = result.index.strftime("%Y-%m-%d")
        result = pd.to_numeric(result, errors="coerce")
        # 0 或负数不是有效净值，统一按缺失值处理，避免缓存被当成 0。
        result = result.where(result > 0)
        result = result[~result.index.duplicated(keep="last")]
        result = result.sort_index()
        result.name = "单位净值"
        result.attrs.update(preserved)
        return result

    # 读取新版单文件缓存。
    cached = normalize_series(_read_cache(cache_path))

    # 兼容旧版：自动读取 code_start_end.pkl。
    legacy_files = sorted(
        nav_root.glob(f"{code}_*_*.pkl")
    )

    legacy_series = []
    for old_path in legacy_files:
        old_data = normalize_series(_read_cache(old_path))
        if not old_data.empty:
            legacy_series.append(old_data)

    if legacy_series:
        cached_attrs = dict(cached.attrs)
        cached = pd.concat(
            [cached] + legacy_series
        )
        cached = cached[
            ~cached.index.duplicated(keep="last")
        ].sort_index()
        cached.attrs.update(cached_attrs)

    # 确定本次真正需要请求的日期区间，并记录每个区间的用途。
    request_ranges = []

    # 之前已确认过「上市前没有更早净值」，就不再重复请求历史前段。
    earliest_confirmed = bool(
        cached.attrs.get("nav_earliest_confirmed")
    )

    if cached.empty:
        request_ranges.append((start_date, end_date, "本地无缓存"))
    else:
        cached_start = pd.Timestamp(cached.index.min())
        cached_end = pd.Timestamp(cached.index.max())

        # 请求区间与已有缓存完全不重叠。
        if end_date < cached_start or start_date > cached_end:
            request_ranges.append(
                (start_date, end_date, "与本地缓存不重叠")
            )
        else:
            # 缓存缺少历史前段。
            if start_date < cached_start and not earliest_confirmed:
                left_end = min(
                    end_date,
                    cached_start + pd.Timedelta(days=7)
                )
                request_ranges.append(
                    (
                        start_date,
                        left_end,
                        "缓存起点晚于请求起点，尝试补取更早数据",
                    )
                )

            # 缓存缺少最新后段，向前重叠7天。
            if end_date > cached_end:
                right_start = max(
                    start_date,
                    cached_end - pd.Timedelta(days=7)
                )
                request_ranges.append(
                    (
                        right_start,
                        end_date,
                        "缓存末尾前7天起，覆盖刷新并补取新增日期",
                    )
                )

            # 缓存已覆盖整个区间，只刷新最后7天。
            if not request_ranges:
                refresh_start = max(
                    start_date,
                    end_date - pd.Timedelta(days=7)
                )
                request_ranges.append(
                    (refresh_start, end_date, "刷新最近7个自然日")
                )

    # 只请求需要更新的区间。
    new_series = []

    # 本轮是否已确认「没有更早的净值」。
    earliest_probe_done = False

    for request_start, request_end, reason in request_ranges:
        try:
            raw = ak.fund_exchange_nav_hist_em(
                fund=code,
                start_date=_date_str(
                    request_start, compact=True
                ),
                end_date=_date_str(
                    request_end, compact=True
                ),
            )
        except Exception as exc:
            raise RuntimeError(
                f"获取基金 {code} 单位净值失败：{exc}"
            ) from exc

        is_left_probe = reason.startswith("缓存起点晚于请求起点")

        # 本次请求若已覆盖到用户指定的起始日，且返回的最早日期晚于它，
        # 说明起始日之后没有更早净值，同样无需再探测历史前段。
        covers_requested_start = request_start <= start_date

        if raw is None or raw.empty:
            if is_left_probe:
                earliest_probe_done = True
            print(
                f"[资金流] {code} 净值：请求 "
                f"{request_start:%Y-%m-%d} 至 "
                f"{request_end:%Y-%m-%d}（{reason}），"
                f"接口返回空数据"
            )
            continue

        required = {"净值日期", "单位净值"}
        missing = required.difference(raw.columns)

        if missing:
            raise ValueError(
                f"{code} 净值接口缺少字段：{sorted(missing)}"
            )

        raw = raw.copy()
        raw["净值日期"] = pd.to_datetime(
            raw["净值日期"], errors="coerce"
        ).dt.strftime("%Y-%m-%d")

        raw["单位净值"] = pd.to_numeric(
            raw["单位净值"], errors="coerce"
        )

        raw = raw.dropna(subset=["净值日期"])

        series = (
            raw.drop_duplicates("净值日期", keep="last")
            .set_index("净值日期")["单位净值"]
            .sort_index()
        )

        # 无效净值（0 或负数）视为缺失，保留日期但记为 NaN。
        series = series.where(series > 0)

        if is_left_probe and not series.empty:
            # 返回的最早日期没有早于现有缓存起点，
            # 说明该基金在缓存起点之前就没有净值数据了。
            if series.index.min() >= cached_start.strftime("%Y-%m-%d"):
                earliest_probe_done = True

        if not series.empty:
            new_series.append(series)

            # 请求已从用户指定起点开始，且返回的最早日期晚于它，
            # 说明再往前的区间也不会有数据，直接记为已确认。
            if (
                covers_requested_start
                and pd.Timestamp(series.index.min()) > start_date
            ):
                earliest_probe_done = True

        if series.empty:
            span = "无有效数据"
        else:
            span = (
                f"实际日期 {series.index[0]} 至 {series.index[-1]}"
            )

        print(
            f"[资金流] {code} 净值：请求 "
            f"{request_start:%Y-%m-%d} 至 "
            f"{request_end:%Y-%m-%d}"
            f"（{reason}），返回 {len(series)} 条，{span}"
        )

    # 合并旧缓存和新数据，新数据优先。
    cached_attrs = dict(cached.attrs)

    if new_series:
        cached = pd.concat(
            [cached] + new_series
        )
        cached = cached[
            ~cached.index.duplicated(keep="last")
        ].sort_index()

    if not cached.empty:
        cached.name = "单位净值"

        # 已确认没有更早净值时记下标记，避免每次运行都重复请求。
        if earliest_probe_done or earliest_confirmed:
            cached.attrs["nav_earliest_confirmed"] = True

        cached.attrs.update(cached_attrs)

        # 统一保存到每只ETF一个文件。
        _write_cache(cache_path, cached)

    # 只返回本次要求的日期范围。
    result = cached.loc[
        (cached.index >= start_s)
        & (cached.index <= end_s)
    ].copy()

    return result.rename("单位净值")



# ============================================================
# 净流入计算与看板
# ============================================================

# ============================================================
# 单只 ETF 资金规模计算结果缓存
# ============================================================

def _flow_cache_path(code, cache_dir=None):
    """返回单只 ETF 的资金流缓存路径。"""
    code = _normalize_code(code)
    return (
        _cache_root(cache_dir)
        / "etf_daily"
        / f"{code}.pkl"
    )


def _update_flow_cache(code, current, cache_dir=None):
    """
    将本轮份额、净值数据合并到单只 ETF 的资金规模缓存。

    缓存字段：
        Share：基金份额（原始数据，保留）
        NAV：单位净值（原始数据，保留）
        Scale：每日资金规模（亿元）= NAV × Share / 1e8

    更新规则：
        1. 首次运行：用本地份额、净值计算全部 Scale。
        2. 新增交易日：只计算新增日期的 Scale（规模是时点存量，不依赖前后交易日）。
        3. 份额或净值发生变化：只重算受影响日期当日的 Scale。
        4. 公式版本变化 / 旧缓存只有 Flow 列：用已存 Share、NAV 本地全量重算 Scale，
           不联网、不重新下载历史数据。
    """
    code = _normalize_code(code)
    path = _flow_cache_path(code, cache_dir)

    current = current.copy()
    current.index = pd.Index(
        [_date_str(x) for x in current.index],
        name="Date",
    )
    current = current[["Share", "NAV"]]
    current["Share"] = pd.to_numeric(
        current["Share"], errors="coerce"
    )
    current["NAV"] = pd.to_numeric(
        current["NAV"], errors="coerce"
    )
    # 净值 0/负数不是有效值，按缺失处理，避免资金规模被算成 0。
    current["NAV"] = current["NAV"].where(current["NAV"] > 0)
    current = current[~current.index.duplicated(keep="last")]
    current = current.sort_index()

    cached = _read_cache(path)

    # 检查缓存结构：必须同时具备 Share、NAV（原始字段是重算基础）。
    # Scale 列可能缺失（旧版只有 Flow），由版本迁移逻辑本地补齐。
    valid_cache = (
        isinstance(cached, pd.DataFrame)
        and {"Share", "NAV"}.issubset(cached.columns)
    )

    if valid_cache:
        keep_cols = [
            c for c in ("Share", "NAV", "Scale", "Flow")
            if c in cached.columns
        ]
        cached = cached[keep_cols].copy()
        cached.index = pd.Index(
            [_date_str(x) for x in cached.index],
            name="Date",
        )
        cached = cached[~cached.index.duplicated(keep="last")]
        cached = cached.sort_index()

        cached["Share"] = pd.to_numeric(
            cached["Share"], errors="coerce"
        )
        cached["NAV"] = pd.to_numeric(
            cached["NAV"], errors="coerce"
        )
        # 兼容旧缓存：净值 0/负数同样视为缺失。
        cached["NAV"] = cached["NAV"].where(cached["NAV"] > 0)
    else:
        cached = None

    # 首次运行，或者缓存结构不完整。
    if cached is None:
        merged = current.copy()
        merged["Scale"] = calc_scale(
            merged["Share"], merged["NAV"]
        )
        print(
            f"[资金规模缓存] {code}：本地无可用缓存，"
            f"按 {len(merged)} 个交易日全量计算规模"
        )

    else:
        old_version = cached.attrs.get("flow_cache_version", 0)
        needs_migrate = (
            old_version != FLOW_CACHE_VERSION
            or "Scale" not in cached.columns
        )

        # 保留缓存中已有的历史数据，只更新本轮涉及的日期。
        merged = cached.copy()

        old = merged.reindex(current.index)

        changed_mask = pd.Series(
            ~current.index.isin(merged.index),
            index=current.index,
        )

        for column in ("Share", "NAV"):
            old_values = pd.to_numeric(
                old[column], errors="coerce"
            )
            new_values = current[column]

            same = (
                old_values.eq(new_values)
                | (old_values.isna() & new_values.isna())
            )
            changed_mask |= ~same

        changed_dates = set(
            current.index[changed_mask].tolist()
        )

        # 新增交易日需要先扩展索引：
        # pandas 不允许用 .loc 在多列赋值时自动追加新行。
        if not current.index.isin(merged.index).all():
            merged = merged.reindex(
                merged.index.union(current.index)
            )

        # 更新份额和净值（原始数据不丢失）。
        merged.loc[current.index, ["Share", "NAV"]] = (
            current[["Share", "NAV"]]
        )

        merged = merged.sort_index()

        # 版本变化或从旧 Flow 缓存迁移：用已有 Share/NAV 本地全量重算，
        # 纯本地计算，不联网、不重新下载任何历史数据。
        if needs_migrate:
            merged["Scale"] = calc_scale(
                merged["Share"], merged["NAV"]
            )

            print(
                f"[资金规模缓存] {code}：计算结构由 v{old_version} "
                f"迁移到 v{FLOW_CACHE_VERSION}，"
                f"用本地份额/净值重算全部 {len(merged)} 个交易日规模"
            )

        elif changed_dates:
            # 规模是时点存量：份额或净值变化只影响当日规模本身。
            for date in changed_dates:
                if date not in merged.index:
                    continue
                merged.at[date, "Scale"] = calc_scale(
                    merged.at[date, "Share"],
                    merged.at[date, "NAV"],
                )

            print(
                f"[资金规模缓存] {code}：份额或净值有 "
                f"{len(changed_dates)} 个日期发生变化，"
                f"重算 {len(changed_dates)} 个日期的资金规模"
            )

        else:
            print(
                f"[资金规模缓存] {code}：份额和净值与本地缓存一致，"
                f"资金规模无需重算"
            )

    merged.index.name = "Date"

    # 输出统一为 Share、NAV、Scale 三列；旧 Flow 列不再保留。
    merged = merged[["Share", "NAV", "Scale"]]

    # 份额或净值缺失的日期，资金规模必须是 NaN，
    # 不能被旧缓存中残留的 0 污染，否则曲线会掉到 0。
    missing_inputs = merged["Share"].isna() | merged["NAV"].isna()
    merged.loc[missing_inputs, "Scale"] = float("nan")

    merged.attrs["flow_cache_version"] = FLOW_CACHE_VERSION

    # 原子写入：临时文件 → 校验 → 备份 → 原子替换。
    _write_cache(path, merged)

    return merged



def calc_etf_flow(
    code,
    dates,
    name=None,
    market=None,
    snapshots=None,
    sz_raw=None,
    cache_dir=None,
):
    """
    计算单只 ETF 资金规模，并使用本地计算结果缓存。

    资金规模 = NAV × Share / 1e8，是当日时点存量，只依赖当日份额与净值，
    不需要前一交易日基准日（为兼容采集调度，dates 仍可含基准日，不影响结果）。

    返回：
        DataFrame，包含 Share、NAV、Scale 三列（Scale 为资金规模，亿元）。
    """
    code = _normalize_code(code)
    dates = [_date_str(d) for d in dates]

    if not dates:
        raise ValueError("dates 不能为空")

    # 获取份额数据。
    share = get_etf_share(
        code,
        dates,
        market=market,
        snapshots=snapshots,
        sz_raw=sz_raw,
        cache_dir=cache_dir,
    )

    # 获取单位净值。
    nav = get_etf_nav(
        code,
        dates[0],
        dates[-1],
        cache_dir=cache_dir,
    )

    # 整理本轮份额和净值数据。
    current = pd.DataFrame({
        "Share": share,
        "NAV": nav.reindex(share.index),
    })

    current.index.name = "Date"

    # 合并并更新单只 ETF 的资金流计算缓存。
    result = _update_flow_cache(
        code,
        current,
        cache_dir=cache_dir,
    )

    # 只返回本轮请求的日期范围。
    result = result.reindex(dates)
    result.index.name = "Date"

    return result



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

    for idx, (name, code) in enumerate(etf_pool.items(), start=1):#遍历ETF，逐只计算资金规模
        market = _market_of(code)
        print(f"[资金规模] ({idx}/{len(etf_pool)}) {name} {code}")
        try:
            df = calc_etf_flow(
                code, all_dates, name=name, market=market,
                snapshots=snapshots, sz_raw=sz_raw, cache_dir=cache_dir,
            )
            columns.append(df["Scale"].reindex(show_dates).rename(name))
        except Exception as exc:
            print(
                f"[资金规模] ({idx}/{len(etf_pool)}) {name} {code} "
                f"计算失败，该列全部填 NaN：{exc}"
            )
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


# 反转确认幅度：累计资金流从上一个极值反向变动超过区间振幅的这个比例，
# 才认定为一个新的波段极值。低于该比例的回落/反弹视为噪声。
# 25% 来自实测：0.23~0.30 是稳定平台，取中值可避免个别板块的边界抖动。
FLOW_REVERSAL_RATIO = 0.25


def _flow_leg_start(cumulative, threshold):
    """
    用 ZigZag 反转确认定位当前波段起点，并返回该波段的极值位置。

    规则：
        1. 从序列起点出发，累计值反向变动超过 threshold 才确认反转；
        2. 最后一个已确认反转点即当前波段起点（pivot）；
        3. 当前方向为上行 → 取 pivot 之后的最低点作为区间起点；
           当前方向为下行 → 取 pivot 之后的最高点作为区间起点；
        4. 全程未确认反转时，退化为「最新高于起点取最低点，否则取最高点」。
    """
    if hasattr(cumulative, "to_numpy"):
        cumulative = cumulative.to_numpy()
    else:
        cumulative = pd.Series(cumulative).to_numpy()

    size = len(cumulative)
    if size < 2:
        return 0

    pivot = 0
    direction = 0  # 1 上行 / -1 下行 / 0 未定
    extreme_position = 0
    extreme_value = cumulative[0]

    for position in range(1, size):
        value = cumulative[position]
        if direction == 0:
            if value > extreme_value + threshold:
                direction, extreme_position, extreme_value = 1, position, value
            elif value < extreme_value - threshold:
                direction, extreme_position, extreme_value = -1, position, value
        elif direction == 1:
            if value > extreme_value:
                extreme_position, extreme_value = position, value
            elif value <= extreme_value - threshold:
                pivot, direction = extreme_position, -1
                extreme_position, extreme_value = position, value
        else:
            if value < extreme_value:
                extreme_position, extreme_value = position, value
            elif value >= extreme_value + threshold:
                pivot, direction = extreme_position, 1
                extreme_position, extreme_value = position, value

    if direction == 0:
        lowest = cumulative.min()
        highest = cumulative.max()
        if cumulative[-1] > lowest:
            return int(cumulative.argmin())
        return int(cumulative.argmax())

    segment = cumulative[pivot:]
    offset = int(segment.argmin() if direction == 1 else segment.argmax())
    return pivot + offset


def recent_flow_window(series):
    """Return daily flows from the start of the current cumulative-flow leg.

    起点为当前波段的极值：处于回升（当前方向向上）时取波段最低点，
    处于回撤（当前方向向下）时取波段最高点。波段由累计资金流反向变动
    超过 ``FLOW_REVERSAL_RATIO`` 确认，避免把一日的微小回落当成新回撤。
    """
    if series is None:
        return pd.Series(dtype=float)

    flow = pd.to_numeric(series, errors="coerce").dropna().sort_index()
    if len(flow) < 2:
        return flow

    cumulative = flow.cumsum().to_numpy()
    amplitude = float(cumulative.max() - cumulative.min())
    threshold = amplitude * FLOW_REVERSAL_RATIO if amplitude > 0 else 0.0

    return flow.iloc[_flow_leg_start(cumulative, threshold):]


INTERVAL_SUMMARY_COLUMNS = [
    "名称",
    "区间起点",
    "区间交易日数",
    "区间累计资金流（亿元）",
    "最新日资金流（亿元）",
    "当前状态",
]


def flow_coverage(detail_board):
    """
    统计分类/合计在最新交易日覆盖了多少只 ETF。

    返回 ``DataFrame``，列为 ``名称``、``已覆盖``、``应覆盖``、``完整``。

    份额缺失的 ETF 其资金流为 NaN。此处只做统计，不修改数据，
    用于提示"分类或全部合计因部分 ETF 采集失败而不完整"，
    避免把不完整数据当成完整市场总额展示。
    """
    if detail_board is None or detail_board.empty:
        return pd.DataFrame(
            columns=["名称", "已覆盖", "应覆盖", "完整"]
        )

    rows = []
    latest = detail_board.index.max()
    latest_row = detail_board.loc[latest]

    for category, pool in FLOW_ETF_POOLS.items():
        names = [name for name in pool if name in detail_board.columns]
        covered = int(latest_row.reindex(names).notna().sum())
        rows.append(
            {
                "名称": category,
                "已覆盖": covered,
                "应覆盖": len(names),
                "完整": bool(names) and covered == len(names),
            }
        )

    total_names = [
        name for name in ALL_FLOW_ETF_POOL if name in detail_board.columns
    ]
    total_covered = int(latest_row.reindex(total_names).notna().sum())
    rows.append(
        {
            "名称": "全部合计",
            "已覆盖": total_covered,
            "应覆盖": len(total_names),
            "完整": bool(total_names) and total_covered == len(total_names),
        }
    )

    return pd.DataFrame(
        rows, columns=["名称", "已覆盖", "应覆盖", "完整"]
    )


def summarize_recent_flow(board):
    """汇总每一列当前区间的累计资金流。

    区间口径与 recent_flow_window 一致：从累计资金流曲线最近的高点
    （回撤）或低点（回升）起，到序列最新交易日止。
    区间累计为负表示净流出，为正表示净流入。
    """

    if board is None or board.empty:
        return pd.DataFrame(columns=INTERVAL_SUMMARY_COLUMNS)

    rows = []
    for name in board.columns:
        window = recent_flow_window(board[name])
        if window.empty:
            continue

        total = float(window.sum())
        if total > 0:
            state = "回升（净流入）"
        elif total < 0:
            state = "回撤（净流出）"
        else:
            state = "持平"

        rows.append(
            {
                "名称": name,
                "区间起点": window.index[0],
                "区间交易日数": int(len(window)),
                "区间累计资金流（亿元）": total,
                "最新日资金流（亿元）": float(window.iloc[-1]),
                "当前状态": state,
            }
        )

    if not rows:
        return pd.DataFrame(columns=INTERVAL_SUMMARY_COLUMNS)

    return pd.DataFrame(rows, columns=INTERVAL_SUMMARY_COLUMNS)


def sort_interval_summary(summary, pinned=()):
    """按区间累计资金流从大到小排序。

    pinned 中的名称按给定顺序置顶，其余行按区间累计资金流降序。
    """

    if summary is None or summary.empty:
        return pd.DataFrame(columns=INTERVAL_SUMMARY_COLUMNS)

    pinned_order = [
        name for name in pinned if name in set(summary["名称"])
    ]
    rest = summary.loc[~summary["名称"].isin(pinned_order)].sort_values(
        "区间累计资金流（亿元）",
        ascending=False,
        kind="stable",
    )

    if not pinned_order:
        return rest.reset_index(drop=True)[INTERVAL_SUMMARY_COLUMNS]

    pinned_rows = (
        summary.loc[summary["名称"].isin(pinned_order)]
        .set_index("名称")
        .loc[pinned_order]
        .reset_index()
    )
    return pd.concat(
        [pinned_rows, rest],
        ignore_index=True,
    )[INTERVAL_SUMMARY_COLUMNS]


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


# ============================================================
# 本地缓存读写（看板只读，采集程序写入）
# ============================================================


class FlowCacheError(RuntimeError):
    """本地资金流缓存缺失、损坏或不可用。"""


# ============================================================
# 看板只读 PKL 层
# 与采集路径的 _read_cache 完全隔离：不建目录、不删除、不写文件。
# ============================================================


def _cache_dir_readonly(cache_dir=None):
    """只返回缓存根目录，不创建目录（看板只读路径专用）。"""
    return Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR


def _flow_pkl_path(code, cache_dir=None):
    """返回 etf_daily/{code}.pkl 路径；不会匹配 .pkl.bak。"""
    return (
        _cache_dir_readonly(cache_dir)
        / "etf_daily"
        / f"{_normalize_code(code)}.pkl"
    )


def _read_flow_pkl(code, cache_dir=None):
    """
    只读读取 etf_daily/{code}.pkl。

    与 _read_cache 的关键区别：
      - 不创建任何目录；
      - 读取失败只返回原因，绝不 unlink；
      - 严格只认 {code}.pkl，不会匹配 .pkl.bak。

    返回 (DataFrame[Share, NAV, Scale] 或 None, 失败原因或 "")。

    Scale 优先读缓存中的 Scale 列；旧缓存只有 Share/NAV（或 Flow）时，
    用本地 Share×NAV 现算 Scale，不联网、不写文件，保证看板始终展示资金规模。
    """
    path = _flow_pkl_path(code, cache_dir=cache_dir)

    if not path.exists():
        return None, f"缺少 {path.name}"

    try:
        raw = pd.read_pickle(path)
    except Exception as exc:
        return None, f"{path.name} 读取失败：{exc}"

    if not isinstance(raw, pd.DataFrame) or raw.empty:
        return None, f"{path.name} 为空或类型异常"

    # Share、NAV 是原始基础字段，必须有；Scale/Flow 至少有一个用于取值或兜底重算。
    missing = {"Share", "NAV"} - set(raw.columns)
    if missing:
        return None, f"{path.name} 缺少字段 {sorted(missing)}"
    if "Scale" not in raw.columns and "Flow" not in raw.columns:
        return None, f"{path.name} 缺少 Scale/Flow 字段"

    frame = raw.copy()
    frame.index = pd.to_datetime(frame.index, errors="coerce")
    frame = frame.loc[~frame.index.isna()].sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]

    for column in ("Share", "NAV"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    # 净值 0/负数视为缺失，与采集口径一致。
    frame["NAV"] = frame["NAV"].where(frame["NAV"] > 0)

    # Scale：优先用缓存中已迁移的列；否则用原始份额/净值本地计算（不写文件）。
    if "Scale" in frame.columns:
        frame["Scale"] = pd.to_numeric(frame["Scale"], errors="coerce")
    else:
        # 旧缓存尚未迁移：本地即时计算，避免看板回退成旧的 Flow 口径。
        frame["Scale"] = calc_scale(frame["Share"], frame["NAV"])

    frame = frame[["Share", "NAV", "Scale"]]

    if frame.empty:
        return None, f"{path.name} 无有效日期"

    return frame, ""


def load_flow_board_pkl(etf_pool=None, start=None, cache_dir=None):
    """
    只读从 etf_daily/*.pkl 构建资金规模明细表（看板唯一数据源）。

    返回 (detail, status)：
      detail: index=日期，列为 ETF 名称 + "合计"，单位为亿元的时点资金规模；
      status: 每只 ETF 的读取状态（名称/代码/可用/原因/有效值）。

    绝不联网、绝不写文件、绝不回退 CSV。合计按日期汇总各 ETF 当日规模。
    """
    pool = ALL_FLOW_ETF_POOL if etf_pool is None else etf_pool

    flows = {}
    rows = []

    for name, code in pool.items():
        frame, reason = _read_flow_pkl(code, cache_dir=cache_dir)
        if frame is None:
            rows.append(
                {
                    "名称": name,
                    "代码": code,
                    "可用": False,
                    "原因": reason,
                    "有效值": 0,
                }
            )
            continue

        flows[name] = frame["Scale"]
        rows.append(
            {
                "名称": name,
                "代码": code,
                "可用": True,
                "原因": "",
                "有效值": int(frame["Scale"].notna().sum()),
            }
        )

    status = pd.DataFrame(
        rows, columns=["名称", "代码", "可用", "原因", "有效值"]
    )

    if not flows:
        return pd.DataFrame(), status

    detail = pd.DataFrame(flows).sort_index()
    detail.index.name = "日期"

    if start:
        detail = detail.loc[detail.index >= pd.Timestamp(start)]

    if detail.empty:
        return detail, status

    detail.insert(0, "合计", detail.sum(axis=1, min_count=1))
    return detail, status


def load_flow_category_pkl(detail, start=None):
    """按现有 FLOW_ETF_POOLS 从明细动态生成分类汇总（纯本地）。"""
    if detail is None or detail.empty:
        return pd.DataFrame()

    body = detail.drop(columns=["合计"], errors="ignore")
    category = build_flow_category_board(body)

    if start:
        category = category.loc[category.index >= pd.Timestamp(start)]

    return category


def load_flow_dashboard_data(start=FLOW_DISPLAY_START, cache_dir=None):
    """
    看板唯一数据入口：只读 PKL → (detail, category, status)。

    缓存全不可用时抛 FlowCacheError，绝不回退 CSV。
    """
    detail, status = load_flow_board_pkl(start=start, cache_dir=cache_dir)

    if detail.empty:
        raise FlowCacheError(
            "没有可用的 etf_daily 资金规模缓存。请运行 "
            "`python examples/observation/update_caches.py flow` 生成缓存。"
        )

    category = load_flow_category_pkl(detail, start=start)
    return detail, category, status


def _read_flow_csv(path, label):
    """读取一个资金流 CSV，返回按日期排序的数值表。"""
    path = Path(path)

    if not path.exists():
        raise FlowCacheError(f"{label}缓存不存在：{path}")

    try:
        frame = pd.read_csv(path, index_col=0)
    except Exception as exc:
        raise FlowCacheError(f"{label}缓存读取失败（{path}）：{exc}") from exc

    if frame.empty:
        raise FlowCacheError(f"{label}缓存为空：{path}")

    frame.index = pd.to_datetime(frame.index, errors="coerce")
    frame = frame.loc[~frame.index.isna()]
    frame = frame.sort_index()

    for column in frame.columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame.index.name = "日期"
    return frame


def load_flow_cache(
    detail_path=None,
    category_path=None,
    start=FLOW_DISPLAY_START,
):
    """
    只读加载资金流本地缓存，供看板使用，不发起任何网络请求。

    返回 ``(detail, category)``，均已按 ``start`` 起截取。
    缓存缺失或损坏时抛出 :class:`FlowCacheError`，由调用方提示用户。
    """
    detail = _read_flow_csv(
        detail_path or FLOW_DETAIL_CSV,
        "资金流明细",
    )
    category = _read_flow_csv(
        category_path or FLOW_CATEGORY_CSV,
        "资金流分类",
    )

    if start:
        cutoff = pd.Timestamp(start)
        detail = detail.loc[detail.index >= cutoff]
        category = category.loc[category.index >= cutoff]

    if detail.empty:
        raise FlowCacheError(
            f"资金流明细缓存没有 {start} 之后的可用数据。"
        )

    return detail, category


def _merge_csv_history(new_frame, path):
    """
    与已有 CSV 合并，保留缓存中更早的历史行。

    新数据覆盖相同日期，旧缓存中更新的日期（理论上不存在）也一并保留，
    从而保证调整计算起始日期时不会丢失已有历史。
    """
    path = Path(path)
    old = None

    # 本轮数据可能使用日期字符串索引，先统一为 Timestamp，避免与旧 CSV 合并后混排。
    new_frame = new_frame.copy()
    new_frame.index = pd.to_datetime(new_frame.index, errors="coerce")
    new_frame = new_frame.loc[~new_frame.index.isna()]

    if path.exists():
        try:
            old = pd.read_csv(path, index_col=0)
            old.index = pd.to_datetime(old.index, errors="coerce")
            old = old.loc[~old.index.isna()]
        except Exception:
            old = None

    if old is None or old.empty:
        return new_frame.sort_index()

    merged = new_frame.combine_first(old)
    merged.index.name = "日期"
    return merged.sort_index()


def update_flow_cache(
    start=DEFAULT_START,
    end=None,
    detail_path=None,
    category_path=None,
    cache_dir=None,
    sh_max_workers=1,
    sh_request_interval=1.0,
    sh_max_retries=3,
):
    """
    采集并增量更新资金流 CSV 缓存。

    这是唯一会联网的资金流入口，由采集程序调用，看板不得调用。
    返回 ``(detail, category)``：本轮计算结果与分类汇总。
    """
    detail = get_flow_board(
        etf_pool=ALL_FLOW_ETF_POOL,
        start=start,
        end=end,
        include_total=True,
        cache_dir=cache_dir,
        sh_max_workers=sh_max_workers,
        sh_request_interval=sh_request_interval,
        sh_max_retries=sh_max_retries,
    )

    category = build_flow_category_board(
        detail.drop(columns=["合计"], errors="ignore")
    )

    detail_path = Path(detail_path or FLOW_DETAIL_CSV)
    category_path = Path(category_path or FLOW_CATEGORY_CSV)

    detail_out = _merge_csv_history(detail, detail_path)
    category_out = _merge_csv_history(category, category_path)

    detail_path.parent.mkdir(parents=True, exist_ok=True)
    category_path.parent.mkdir(parents=True, exist_ok=True)

    detail_out.to_csv(detail_path, encoding="utf-8-sig")
    category_out.to_csv(category_path, encoding="utf-8-sig")

    return detail_out, category_out
