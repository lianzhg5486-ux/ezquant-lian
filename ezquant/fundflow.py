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
- 交易日历：fund_etf_hist_sina

历史数据缓存于 output/fundflow_cache。空数据和失败请求不会写入缓存。
无效净值（0 或负数）统一按缺失值存为 NaN，资金流缺失日期也保持 NaN，
曲线端直接跳过这些日期，避免把空数据画成 0 造成误差。
############六个模块:ETF池与基础配置\基础工具与缓存\获取基金份额\获取单位净值\计算每只ETF的每日资金流\汇总资金流看板数据
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import json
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
    "泰康300": "515380",
    "华安300": "515390",
    "工银300": "510350",
    "南方300": "159925",
    "国联安300": "515660",
    "鹏华300": "159673",
    "富国300": "159300",
    "国寿300": "510380",
}

#自动生成名称
A500_FLOW_ETF_POOL = {
    f"A500-{code}": code
    for code in [
        "563360", "159352", "159338", "159361",
        "512050", "563800", "159351", "563220",
        "560610", "159353", "560530", "560510",
        "159339", "159362", "563880", "159360",
        "159357", "512020", "159215", "159358",
    ]
}
CHINEXT_FLOW_ETF_POOL = {
    f"创业板-{code}": code
    for code in [
        "159915", "159952", "159977", "159948", "159957", "159205",
        "159971", "159908",
    ]
}
CHINEXT50_FLOW_ETF_POOL = {
    f"创业板50-{code}": code for code in ["159949", "159682", "159681"]
}
STAR50_FLOW_ETF_POOL = {
    f"科创50-{code}": code
    for code in [
        "588000", "588080", "588060", "588050", "588090",
        "588940", "589360", "588870", "589850", "588460", "588950",
    ]
}
SSE50_FLOW_ETF_POOL = {
    f"上证50-{code}": code for code in ["510050", "510100"]
}
CSI500_FLOW_ETF_POOL = {
    f"中证500-{code}": code
    for code in ["510500", "159922", "512500", "510580",
                 "510510", "561550", "159820"]
}
CSI1000_FLOW_ETF_POOL = {
    f"中证1000-{code}": code
    for code in ["512100", "159845", "560010", "159633", "159629",
                 "159680"]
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
#合并成71只 ETF 的总名单
ALL_FLOW_ETF_POOL = {
    name: code for pool in FLOW_ETF_POOLS.values() for name, code in pool.items()
}

CALENDAR_ETF = "510300" #借助沪深300 ETF 的历史行情获取交易日历，因为资金流计算需要比较相邻两个交易日的基金份额，不能简单地按自然日计算
DEFAULT_WINDOW = 22 #默认取最近22个交易日
DEFAULT_START = "2020-01-01" #默认历史数据起始日期
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[1] / "output" / "fundflow_cache" #保存已经获取的历史数据
# 资金流计算公式版本。
# 修改资金流计算口径时，将版本号加 1，旧缓存会自动重新计算。
FLOW_CACHE_VERSION = 2

# 份额缓存版本（按 ETF 独立保存）。
# 只影响份额缓存的合并与校验，不参与资金流公式。
SHARE_CACHE_VERSION = 1

# ============================================================
# SSE 请求参数（集中管理，便于调整）
# ============================================================
# 连接超时（秒）
SSE_CONNECT_TIMEOUT = 5
# 读取超时（秒）
SSE_READ_TIMEOUT = 15
# 首次失败后最多重试次数
SSE_MAX_RETRIES = 2
# 并发线程数上限
SSE_MAX_WORKERS = 3
# 重试基础等待（秒），按 1x / 2x 递增
SSE_RETRY_BASE_DELAY = 1.0
# 连续失败多少次后熔断本轮 SSE 更新
SSE_BREAKER_THRESHOLD = 10
# 触发限流（429）后的额外等待（秒）
SSE_RATE_LIMIT_DELAY = 10.0
# 熔断后是否继续处理其他模块（由调用方决定，这里只记录状态）
SSE_STATUS_FILENAME = "sse_update_status.json"
# 状态文件最长写入间隔（秒）；每批日期结束时也会写一次。
SSE_STATUS_INTERVAL = 30.0

# 上交所 ETF 上市日期元数据（仅填写已核实的日期，格式 "YYYY-MM-DD"）。
# 用途：判断哪些日期无需份额数据（上市前），不参与资金流计算。
# 未列出的代码视为「上市日期待核实」，覆盖率判断退化为：
#   上市前 → 由 sse_update_status.json 中「已确认无数据」的证据判断；
#   无证据 → 按缺失处理并请求（不静默跳过）。
SSE_ETF_LISTING_DATES = {}

# 基金份额为 0 时的处理开关。
# 当前无法从数据源定义确认真实的 0 份额语义（现有缓存中未出现 0 份额样本），
# 因此默认不写入缓存、只记录异常，避免用可疑的 0 参与份额差分。
SSE_KEEP_ZERO_SHARE = False

# 上交所接口采用全局串行节流，避免多线程同时发起请求。
_SSE_REQUEST_LOCK = threading.Lock()

# AkShare 请求超时是全局配置，设置与恢复必须成对执行。
_SSE_TIMEOUT_LOCK = threading.Lock()


@contextmanager
def _sse_request_timeout(connect_timeout, read_timeout):
    """在 SSE 采集期间把连接/读取超时真正作用到 HTTP 请求层。

    AkShare 的 ``fund_etf_scale_sse()`` 不接受 timeout 参数，请求超时来自
    ``akshare.utils.context`` 的全局配置。这里临时设置、结束后恢复原值。
    当前 AkShare 版本没有该配置时不做任何修改，``yield False`` 由调用方提示，
    避免把「只打印了超时参数」误报成「超时已生效」。
    """
    try:
        from akshare.utils import context as ak_context
    except ImportError:
        ak_context = None

    getter = getattr(ak_context, "get_timeout", None)
    setter = getattr(ak_context, "set_timeout", None)
    if getter is None or setter is None:
        yield False
        return

    with _SSE_TIMEOUT_LOCK:
        previous = getter()
        setter((float(connect_timeout), float(read_timeout)))
        try:
            yield True
        finally:
            setter(previous)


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
    # Windows 上临时文件偶尔会被杀毒软件短暂锁定，这里做有限次重试。
    last_error = None
    for attempt in range(3):
        try:
            os.replace(temp, path)#把临时文件替换成正式缓存文件
            return
        except OSError as exc:
            last_error = exc
            time.sleep(0.05 * (attempt + 1))
    raise last_error


def _empty_series(index, name): #生成空数据序列
    return pd.Series(float("nan"), index=index, name=name, dtype=float)



# ============================================================
# 份额缓存：按 ETF 独立保存
# ============================================================
# 组织方式与 nav / etf_daily 一致：每只 ETF 一个文件。
#   sse_etf/{code}.pkl    上交所，每交易日一条份额
#   szse_etf/{code}.pkl   深交所，保留接口原始日频数据点
# 旧的按日期/按月份文件（sse_daily/YYYY-MM-DD.pkl、
# szse_monthly/YYYY-MM.pkl）已废弃：只作为迁移来源读取，
# 永不删除或覆盖，也不再写入任何新文件。

def _share_folder(exchange):
    """份额缓存子目录名。"""
    return "sse_etf" if exchange == "SH" else "szse_etf"


def _share_cache_dir(exchange, cache_dir=None):
    root = _cache_root(cache_dir) / _share_folder(exchange)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _share_cache_path(code, exchange, cache_dir=None):
    """单只 ETF 份额缓存路径：sse_etf/{code}.pkl 或 szse_etf/{code}.pkl。"""
    return _share_cache_dir(exchange, cache_dir) / f"{_normalize_code(code)}.pkl"


def _zfill_code(series):
    """把基金代码规范为 6 位数字字符串（不使用正则）。"""
    return (
        series.astype(str)
        .str.strip()
        .str.split(".")
        .str[0]
        .str.zfill(6)
    )


def _normalize_share_frame(data, code, exchange):
    """把任意份额数据整理成 DataFrame(index=Date, columns=['Share'])。"""
    if data is None:
        return None

    if isinstance(data, pd.Series):
        frame = data.to_frame("Share")
    elif isinstance(data, pd.DataFrame):
        if "Share" in data.columns:
            frame = data[["Share"]].copy()
        elif "基金份额" in data.columns:
            frame = data[["基金份额"]].rename(columns={"基金份额": "Share"})
        else:
            return None
    else:
        return None

    if frame.empty:
        return None

    frame = frame.copy()
    frame.index = pd.Index(
        [_date_str(x) for x in frame.index], name="Date"
    )
    frame["Share"] = pd.to_numeric(frame["Share"], errors="coerce")
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()

    if frame.empty:
        return None

    frame.attrs.update(
        {
            "share_cache_version": SHARE_CACHE_VERSION,
            "exchange": exchange,
            "code": _normalize_code(code),
        }
    )
    return frame


def _read_share_cache(code, exchange, cache_dir=None):
    """读取单只 ETF 的份额缓存；不存在或损坏时返回 None。"""
    return _normalize_share_frame(
        _read_cache(_share_cache_path(code, exchange, cache_dir)),
        code,
        exchange,
    )


def _write_share_cache(code, exchange, frame, cache_dir=None, origin=None):
    """合并写入单只 ETF 份额缓存（原子写入，重复执行不产生重复行）。"""
    if frame is None:
        return None

    code = _normalize_code(code)
    frame = _normalize_share_frame(frame, code, exchange)
    if frame is None or frame.empty:
        return None

    existing = _read_share_cache(code, exchange, cache_dir)
    if existing is not None and not existing.empty:
        merged = pd.concat([existing, frame])
        merged = merged[~merged.index.duplicated(keep="last")].sort_index()
    else:
        merged = frame.sort_index()

    merged = merged[["Share"]]
    merged.index.name = "Date"
    merged.attrs.update(
        {
            "share_cache_version": SHARE_CACHE_VERSION,
            "exchange": exchange,
            "code": code,
            "origin": origin or _share_folder(exchange),
        }
    )
    _write_cache(_share_cache_path(code, exchange, cache_dir), merged)
    return merged


def _share_row_from_snapshot(snapshot, code):
    """从上交所单日全市场快照取出某只 ETF 的份额原始行。

    返回 ``(value, reason, raw)``：
        reason = "ok"         有效份额
        reason = "missing_row" 快照中没有该代码（未上市 / 当日无份额记录）
        reason = "invalid"     字段缺失或无法转换为数值（如 "--"）
        reason = "zero"        份额为 0（语义待核实，不一定代表异常）
        reason = "negative"    负份额（不可能的业务值，视为异常）
    """
    if (
        snapshot is None
        or not isinstance(snapshot, pd.DataFrame)
        or snapshot.empty
    ):
        return None, "missing_row", None
    if "基金代码" not in snapshot.columns or "基金份额" not in snapshot.columns:
        return None, "invalid", None

    code = _normalize_code(code)
    match = snapshot[_zfill_code(snapshot["基金代码"]) == code]
    if match.empty:
        return None, "missing_row", None

    raw = match.iloc[0]["基金份额"]
    value = pd.to_numeric(pd.Series([raw]), errors="coerce").iloc[0]
    if pd.isna(value):
        return None, "invalid", raw

    value = float(value)
    if value < 0:
        return None, "negative", raw
    if value == 0:
        return 0.0, "zero", raw
    return value, "ok", raw


def _share_value_from_snapshot(snapshot, code):
    """从上交所单日全市场快照取出某只 ETF 的份额；无效或缺失返回 None。

    0 份额是否写入由 ``SSE_KEEP_ZERO_SHARE`` 决定（默认不写入，见常量说明）。
    """
    value, reason, _ = _share_row_from_snapshot(snapshot, code)
    if reason == "zero" and not SSE_KEEP_ZERO_SHARE:
        return None
    return value


def _share_frame_from_long(long_df, code, exchange):
    """从深交所长表（日期/基金代码/基金份额）提取单只 ETF 的每日份额。"""
    if (
        long_df is None
        or not isinstance(long_df, pd.DataFrame)
        or long_df.empty
    ):
        return None
    if not {"日期", "基金代码", "基金份额"}.issubset(long_df.columns):
        return None

    code = _normalize_code(code)
    match = long_df[_zfill_code(long_df["基金代码"]) == code]
    if match.empty:
        return None

    series = (
        match.drop_duplicates("日期", keep="last")
        .set_index("日期")["基金份额"]
    )
    return _normalize_share_frame(series, code, exchange)


def _write_sse_share_series(code, values, cache_dir=None):
    """把某只 ETF 的内存份额序列整体原子写入 sse_etf/{code}.pkl。

    结构与 _write_share_cache 写出的文件一致，只是省去「先读旧文件再合并」，
    供逐交易日落盘时使用（每个交易日只需一次原子写）。
    """
    series = pd.Series(values, dtype=float).sort_index()
    frame = pd.DataFrame({"Share": series})
    frame.index.name = "Date"
    frame.attrs.update(
        {
            "share_cache_version": SHARE_CACHE_VERSION,
            "exchange": "SH",
            "code": _normalize_code(code),
            "origin": "sse_etf",
        }
    )
    _write_cache(_share_cache_path(code, "SH", cache_dir), frame)


def _persist_sse_snapshots(snapshots, codes, cache_dir=None):
    """把上交所快照按 ETF 分别落盘；单只失败不影响其他 ETF。

    返回 {code: 是否成功}，供调用方判断某个交易日是否真正落盘成功。
    """
    written = {}
    if not codes or not snapshots:
        return written

    for code in codes:
        normalized = _normalize_code(code)
        try:
            rows = {}
            for date_key, snapshot in snapshots.items():
                value = _share_value_from_snapshot(snapshot, normalized)
                if value is not None:
                    rows[date_key] = value

            if rows:
                _write_share_cache(
                    normalized,
                    "SH",
                    pd.Series(rows, dtype=float),
                    cache_dir=cache_dir,
                    origin="sse_etf",
                )
            written[normalized] = True
        except Exception as exc:
            written[normalized] = False
            print(
                f"[资金流] 上交所份额缓存写入失败 {code}：{exc}；"
                f"不影响其他 ETF"
            )

    return written


def _persist_szse_snapshots(long_df, codes, cache_dir=None):
    """把深交所长表按 ETF 分别落盘；单只失败不影响其他 ETF。"""
    if codes is None or long_df is None:
        return
    if not isinstance(long_df, pd.DataFrame) or long_df.empty:
        return

    for code in codes:
        try:
            frame = _share_frame_from_long(long_df, code, "SZ")
            if frame is None or frame.empty:
                continue
            _write_share_cache(
                code,
                "SZ",
                frame,
                cache_dir=cache_dir,
                origin="szse_etf",
            )
        except Exception as exc:
            print(
                f"[资金流] 深交所份额缓存写入失败 {code}：{exc}；"
                f"不影响其他 ETF"
            )


def get_share_history(code, dates, exchange=None, cache_dir=None):
    """
    统一份额读取接口。

    优先读取单只 ETF 的份额缓存；缓存未覆盖所需日期时才联网补齐。
    返回 Series(index=YYYY-MM-DD, name="基金份额")；缺失日期为 NaN，绝不填 0。
    """
    code = _normalize_code(code)
    exchange = exchange or _market_of(code)
    dates = [_date_str(d) for d in dates]

    if not dates:
        return _empty_series([], "基金份额")

    cached = _read_share_cache(code, exchange, cache_dir)
    have = set(cached.index) if cached is not None else set()
    missing = [d for d in dates if d not in have]

    if missing:
        try:
            if exchange == "SH":
                snapshots = fetch_share_snapshots_sh(
                    missing, codes=[code], cache_dir=cache_dir
                )
                rows = {}
                for date_key, snapshot in snapshots.items():
                    value = _share_value_from_snapshot(snapshot, code)
                    if value is not None:
                        rows[date_key] = value
                if rows:
                    cached = _write_share_cache(
                        code,
                        "SH",
                        pd.Series(rows, dtype=float),
                        cache_dir=cache_dir,
                        origin="sse_etf",
                    )
            else:
                long_df = get_share_sz_raw(
                    missing, cache_dir=cache_dir, codes=[code]
                )
                frame = _share_frame_from_long(long_df, code, exchange)
                if frame is not None and not frame.empty:
                    cached = _write_share_cache(
                        code,
                        "SZ",
                        frame,
                        cache_dir=cache_dir,
                        origin="szse_etf",
                    )
        except Exception as exc:
            # 补齐失败时只用已有缓存，缺失日期保持 NaN，绝不填 0。
            print(
                f"[资金流] {code} 份额补齐失败，改用本地缓存：{exc}；"
                f"缺失日期按 NaN 处理"
            )

    if cached is None or cached.empty:
        return _empty_series(dates, "基金份额")

    return cached["Share"].reindex(dates).rename("基金份额")


def _is_legacy_share_file(path, exchange):
    """判断是否为旧版按日期/按月份组织的份额缓存文件。"""
    parts = path.stem.split("-")
    expected = 3 if exchange == "SH" else 2
    return len(parts) == expected and all(p.isdigit() for p in parts)


def _legacy_share_folder(exchange):
    """旧版份额缓存目录名（迁移来源，只读）。"""
    return "sse_daily" if exchange == "SH" else "szse_monthly"


def _iter_legacy_share_files(exchange, cache_dir=None):
    """列出旧版份额缓存文件；只匹配旧命名，不碰按 ETF 的新文件。"""
    root = _cache_root(cache_dir) / _legacy_share_folder(exchange)
    if not root.exists():
        return []
    return sorted(
        p
        for p in root.glob("*.pkl")
        if p.is_file() and _is_legacy_share_file(p, exchange)
    )


def _migrate_per_etf_from_legacy_dirs(cache_dir=None, codes=None, dry_run=False):
    """把旧目录（sse_daily/szse_monthly）中已按 ETF 命名的文件迁移到新目录。

    这些文件是上一版按 ETF 缓存直接写进旧目录的（目录名当时未改），
    内容格式与新目录完全一致，直接复制即可。旧文件保留不删。
    """
    wanted = {_normalize_code(c) for c in codes} if codes else None
    report = {}

    for exchange in ("SH", "SZ"):
        legacy_dir = _cache_root(cache_dir) / _legacy_share_folder(exchange)
        new_dir = _cache_root(cache_dir) / _share_folder(exchange)

        if not legacy_dir.exists():
            report[exchange] = {"moved": 0, "kept": 0}
            continue

        moved = 0
        kept = 0
        for path in sorted(legacy_dir.glob("*.pkl")):
            code = path.stem
            if _is_legacy_share_file(path, exchange):
                kept += 1
                continue
            if wanted is not None and code not in wanted:
                continue
            if not code.isdigit() or len(code) != 6:
                continue

            if dry_run:
                moved += 1
                continue

            new_dir.mkdir(parents=True, exist_ok=True)
            # 直接从旧目录文件读取（_read_share_cache 读的是新目录）。
            raw_frame = _read_cache(path)
            frame = _normalize_share_frame(raw_frame, code, exchange)
            if frame is None or frame.empty:
                import shutil
                shutil.copy2(path, new_dir / path.name)
            else:
                _write_share_cache(
                    code, exchange, frame,
                    cache_dir=cache_dir,
                    origin=_share_folder(exchange),
                )
            moved += 1

        report[exchange] = {"moved": moved, "kept": kept}
        print(
            f"[份额迁移] {exchange}：旧目录按 ETF 文件 "
            f"{'待迁移' if dry_run else '已迁移'} {moved} 个，"
            f"旧格式文件保留 {kept} 个"
        )

    return report


def migrate_share_cache(cache_dir=None, codes=None, dry_run=False):
    """
    把旧版按日期/按月份的份额缓存迁移为按 ETF 独立缓存。

    安全约束：
        1. 旧文件只读，绝不删除、移动或覆盖。
        2. 新文件写入 sse_etf/{code}.pkl / szse_etf/{code}.pkl。
        3. 使用临时文件 + 原子替换（复用 _write_cache）。
        4. 同一日期以新数据覆盖旧数据；重复执行不会产生重复行。
        5. 全流程不发起任何网络请求。

    参数：
        codes: 需要迁移的 ETF 代码；None 表示旧缓存中出现的全部代码。
        dry_run: True 时只统计不写入。

    返回：{"SH": {...}, "SZ": {...}} 统计信息。
    """
    wanted = {_normalize_code(c) for c in codes} if codes else None
    report = {}

    # 先迁移旧目录中已按 ETF 命名的文件（上一版遗留）。
    _migrate_per_etf_from_legacy_dirs(
        cache_dir=cache_dir, codes=codes, dry_run=dry_run
    )

    for exchange in ("SH", "SZ"):
        files = _iter_legacy_share_files(exchange, cache_dir)
        collected = {}
        skipped = 0

        for legacy_path in files:
            legacy = _read_cache(legacy_path)
            if (
                legacy is None
                or not isinstance(legacy, pd.DataFrame)
                or legacy.empty
            ):
                skipped += 1
                continue

            if exchange == "SH":
                if not {"基金代码", "基金份额"}.issubset(legacy.columns):
                    skipped += 1
                    continue

                snapshot = legacy.copy()
                snapshot["基金代码"] = _zfill_code(snapshot["基金代码"])
                date_key = legacy_path.stem

                targets = (
                    wanted
                    if wanted is not None
                    else set(snapshot["基金代码"].unique())
                )

                for code in targets:
                    match = snapshot[snapshot["基金代码"] == code]
                    if match.empty:
                        continue
                    value = pd.to_numeric(
                        match.iloc[0]["基金份额"], errors="coerce"
                    )
                    if pd.isna(value):
                        continue
                    collected.setdefault(code, []).append(
                        pd.Series({date_key: float(value)}, dtype=float)
                    )
            else:
                if not {"日期", "基金代码", "基金份额"}.issubset(
                    legacy.columns
                ):
                    skipped += 1
                    continue

                normalized = legacy.copy()
                normalized["基金代码"] = _zfill_code(normalized["基金代码"])
                normalized["日期"] = pd.to_datetime(
                    normalized["日期"], errors="coerce"
                ).dt.strftime("%Y-%m-%d")
                normalized["基金份额"] = pd.to_numeric(
                    normalized["基金份额"], errors="coerce"
                )
                normalized = normalized.dropna(
                    subset=["日期", "基金份额"]
                )

                targets = (
                    wanted
                    if wanted is not None
                    else set(normalized["基金代码"].unique())
                )

                for code in targets:
                    frame = _share_frame_from_long(
                        normalized, code, exchange
                    )
                    if frame is None or frame.empty:
                        continue
                    collected.setdefault(code, []).append(frame["Share"])

        written = 0
        rows_total = 0

        for code, parts in sorted(collected.items()):
            combined = pd.concat(parts)
            combined = combined[~combined.index.duplicated(keep="last")]
            frame = _normalize_share_frame(combined, code, exchange)
            if frame is None or frame.empty:
                continue

            rows_total += len(frame)
            written += 1

            if dry_run:
                continue

            existing = _read_share_cache(code, exchange, cache_dir)
            if existing is not None and not existing.empty:
                merged = pd.concat([existing, frame])
                merged = merged[
                    ~merged.index.duplicated(keep="last")
                ].sort_index()
            else:
                merged = frame.sort_index()

            merged = merged[["Share"]]
            merged.index.name = "Date"
            merged.attrs.update(
                {
                    "share_cache_version": SHARE_CACHE_VERSION,
                    "exchange": exchange,
                    "code": code,
                    "origin": _share_folder(exchange),
                }
            )
            _write_cache(
                _share_cache_path(code, exchange, cache_dir), merged
            )

        report[exchange] = {
            "legacy_files": len(files),
            "skipped_files": skipped,
            "etfs_written": written,
            "rows_total": rows_total,
            "dry_run": dry_run,
        }

        print(
            f"[份额迁移] {exchange}：旧文件 {len(files)} 个，"
            f"跳过 {skipped} 个，"
            f"{'待写入' if dry_run else '已写入'} {written} 只 ETF，"
            f"共 {rows_total} 行"
        )

    return report


def _read_legacy_per_etf_frame(code, exchange, cache_dir=None):
    """读取旧目录中已按 ETF 命名的份额文件（只读）。"""
    path = (
        _cache_root(cache_dir)
        / _legacy_share_folder(exchange)
        / f"{_normalize_code(code)}.pkl"
    )
    if not path.exists():
        return None
    return _normalize_share_frame(_read_cache(path), code, exchange)


def _collect_legacy_dated_frames(exchange, cache_dir=None, wanted=None):
    """把旧版按日期/按月份的缓存文件解析成 {code: Series}（只读）。

    只为本次需要的 ETF 收集数据；文件损坏或字段不符时跳过该文件。
    """
    collected = {}
    for path in _iter_legacy_share_files(exchange, cache_dir):
        legacy = _read_cache(path)
        if (
            not isinstance(legacy, pd.DataFrame)
            or legacy.empty
        ):
            continue

        if exchange == "SH":
            if not {"基金代码", "基金份额"}.issubset(legacy.columns):
                continue
            snapshot = legacy.copy()
            snapshot["基金代码"] = _zfill_code(snapshot["基金代码"])
            date_key = path.stem
            targets = (
                wanted
                if wanted is not None
                else set(snapshot["基金代码"].unique())
            )
            for code in targets:
                match = snapshot[snapshot["基金代码"] == code]
                if match.empty:
                    continue
                value = pd.to_numeric(
                    match.iloc[0]["基金份额"], errors="coerce"
                )
                if pd.isna(value):
                    continue
                collected.setdefault(code, {})[date_key] = float(value)
        else:
            if not {"日期", "基金代码", "基金份额"}.issubset(legacy.columns):
                continue
            normalized = legacy.copy()
            normalized["基金代码"] = _zfill_code(normalized["基金代码"])
            normalized["日期"] = pd.to_datetime(
                normalized["日期"], errors="coerce"
            ).dt.strftime("%Y-%m-%d")
            targets = (
                wanted
                if wanted is not None
                else set(normalized["基金代码"].unique())
            )
            for code in targets:
                frame = _share_frame_from_long(normalized, code, exchange)
                if frame is None or frame.empty:
                    continue
                collected.setdefault(code, {}).update(
                    frame["Share"].to_dict()
                )

    return {
        code: pd.Series(values, dtype=float).sort_index()
        for code, values in collected.items()
        if values
    }


def _merge_share_cache_dates(code, exchange, incoming, cache_dir=None):
    """按日期差集把旧数据并入新缓存。

    规则：
        1. 只补「新缓存没有」或「新缓存为 NaN」的日期。
        2. 同一天两边都有有效值且不同 → 保留新缓存值，只记录冲突。
        3. 旧文件只读，不删除、不移动。
    返回 {"filled": 补入日期数, "conflicts": 冲突日期数, "samples": [...]}。
    """
    result = {"filled": 0, "conflicts": 0, "samples": []}
    if incoming is None or len(incoming) == 0:
        return result

    incoming = pd.Series(incoming, dtype=float).sort_index()
    incoming = incoming[~incoming.index.duplicated(keep="last")]

    existing = _read_share_cache(code, exchange, cache_dir)
    if existing is None or existing.empty:
        _write_share_cache(
            code,
            exchange,
            incoming,
            cache_dir=cache_dir,
            origin=_share_folder(exchange),
        )
        result["filled"] = len(incoming)
        return result

    current = existing["Share"]
    fill = {}
    for date_key, value in incoming.items():
        if pd.isna(value):
            continue
        old = current.get(date_key)
        if old is None or pd.isna(old):
            fill[date_key] = float(value)
        elif float(old) != float(value):
            result["conflicts"] += 1
            if len(result["samples"]) < 3:
                result["samples"].append(
                    (date_key, float(old), float(value))
                )

    if fill:
        _write_share_cache(
            code,
            exchange,
            pd.Series(fill, dtype=float),
            cache_dir=cache_dir,
            origin=_share_folder(exchange),
        )
        result["filled"] = len(fill)

    return result


def _prepare_share_cache(codes=None, cache_dir=None):
    """更新前把旧目录的有效份额缓存按日期差集并入新目录。

    与旧版区别：不再只在「新目录没有该 ETF 文件」时迁移，而是逐只比较日期，
    把旧缓存中多出的日期补进新缓存；同一天数据冲突时保留新缓存值并记录。
    旧文件保持原样，不删除、不移动。
    """
    summary = {
        "codes": 0,
        "filled": 0,
        "conflicts": 0,
        "details": [],
    }
    if not codes:
        return summary

    targets = []
    for code in dict.fromkeys(codes):
        try:
            _market_of(code)
        except ValueError:
            continue
        targets.append(_normalize_code(code))

    if not targets:
        return summary

    wanted = set(targets)
    dated_by_exchange = {}
    for exchange in ("SH", "SZ"):
        try:
            dated_by_exchange[exchange] = _collect_legacy_dated_frames(
                exchange, cache_dir=cache_dir, wanted=wanted
            )
        except Exception as exc:
            print(f"[份额兼容] 旧日期缓存读取失败（{exchange}）：{exc}")
            dated_by_exchange[exchange] = {}

    for code in targets:
        exchange = _market_of(code)
        parts = []

        legacy = _read_legacy_per_etf_frame(code, exchange, cache_dir)
        if legacy is not None and not legacy.empty:
            parts.append(legacy["Share"])

        dated = dated_by_exchange.get(exchange, {}).get(code)
        if dated is not None and not dated.empty:
            parts.append(dated)

        if not parts:
            continue

        incoming = pd.concat(parts)
        incoming = incoming[~incoming.index.duplicated(keep="last")]
        try:
            merged = _merge_share_cache_dates(
                code, exchange, incoming, cache_dir=cache_dir
            )
        except Exception as exc:
            print(f"[份额兼容] {code} 旧缓存合并失败，保持原文件不变：{exc}")
            continue

        summary["codes"] += 1
        summary["filled"] += merged["filled"]
        summary["conflicts"] += merged["conflicts"]
        if merged["filled"] or merged["conflicts"]:
            summary["details"].append((code, merged))

        for date_key, old_value, new_value in merged["samples"]:
            print(
                f"[份额兼容] {code} {date_key} 新旧缓存值冲突："
                f"保留新缓存 {new_value}（旧缓存 {old_value}）"
            )

    print(
        f"[份额兼容] 旧缓存按日期差集合并：检查 {summary['codes']} 只，"
        f"补入 {summary['filled']} 个日期，"
        f"冲突 {summary['conflicts']} 个（均保留新缓存值）"
    )
    return summary


# ============================================================
# 交易日历
# ============================================================


def _get_trading_days_range(start, end=None):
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

def _sse_status_path(cache_dir=None):
    return _cache_root(cache_dir) / SSE_STATUS_FILENAME


def _load_sse_status(cache_dir=None):
    """读取 SSE 更新状态；损坏或旧格式时补齐缺省字段，不删除任何数据。"""
    path = _sse_status_path(cache_dir)
    payload = None
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = loaded
        except (OSError, ValueError, TypeError):
            payload = None
    if payload is None:
        payload = {}

    payload.setdefault("updated_at", None)
    payload.setdefault("status", None)
    # 旧字段（保持向后兼容）
    payload.setdefault("success", [])
    payload.setdefault("failed", {})
    payload.setdefault("pending", [])
    # 新增字段
    payload.setdefault("total_dates", 0)
    payload.setdefault("completed_dates", [])
    payload.setdefault("failed_dates", [])
    payload.setdefault("pending_dates", [])
    payload.setdefault("request_success", 0)
    payload.setdefault("request_failed", 0)
    payload.setdefault("snapshot_success", 0)
    payload.setdefault("rows_written", 0)
    payload.setdefault("extracted_codes", [])
    payload.setdefault("saved_codes", [])
    payload.setdefault("empty_target_dates", 0)
    payload.setdefault("zero_share_events", [])
    payload.setdefault(
        "no_data_before",
        {},
    )
    payload.setdefault("stats", {})

    if not isinstance(payload.get("no_data_before"), dict):
        payload["no_data_before"] = {}
    if not isinstance(payload.get("failed"), dict):
        payload["failed"] = {}
    return payload


def _save_sse_status(status, cache_dir=None):
    """原子写入 SSE 更新状态。

    先写临时文件并 fsync，再用 ``os.replace`` 原子替换；
    写入失败时保留上一份有效状态文件。
    """
    path = _sse_status_path(cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(status, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except Exception:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def _classify_sse_error(exc):
    """把异常归类，决定重试策略。

    返回 (kind, retryable)：
        kind: timeout / rate_limit / server / client / empty / format / other
    """
    text = f"{type(exc).__name__}: {exc}".lower()

    if "429" in text or "too many requests" in text or "rate limit" in text:
        return "rate_limit", True
    if "timeout" in text or "timed out" in text:
        return "timeout", True
    if any(code in text for code in ("500", "502", "503", "504")):
        return "server", True
    if "空数据" in text or "empty" in text:
        return "empty", False
    if "字段不完整" in text or "格式" in text:
        return "format", False
    if any(code in text for code in ("400", "403", "404")):
        return "client", False
    return "other", True


def _sse_no_data_window(entry):
    """解析「确认无数据」证据，返回 (window_start, before)；无效时返回 (None, None)。

    证据必须同时记录「从哪天开始请求」和「确认到哪天之前无数据」，
    只在整个请求窗口内跳过，避免窄窗口查询把窗口之外的日期误判为无数据。
    """
    if not isinstance(entry, dict):
        return None, None
    start = entry.get("from")
    before = entry.get("before")
    if not start or not before:
        return None, None
    return str(start), str(before)


def _sse_date_covered(
    per_etf,
    codes,
    date_key,
    listing_dates=None,
    no_data_before=None,
):
    """判断某日期是否已被全部目标 ETF 覆盖。

    逐只 ETF 分类判断：
        1. 该日已有数据 → 已覆盖。
        2. 上市日期已核实且该日早于上市日 → 上市前，无需数据。
        3. 状态文件中有「确认无数据」证据，且该日落在
           [请求窗口起点, 确认边界) 内 → 无需数据。
           该证据只在一次完整成功的采集后写入。
        4. 其余情况（含上市日期未知、证据不足）→ 判定缺失，必须请求。

    注意：不再用「缓存第一条记录」推断上市日，避免把接口早期缺数据
    永久当成「未上市」而跳过；缺少证据时一律按缺失处理。
    """
    listing_dates = listing_dates or {}
    no_data_before = no_data_before or {}

    for code in codes:
        frame = per_etf.get(code)
        if frame is not None and not frame.empty and date_key in frame.index:
            continue

        listing = listing_dates.get(code)
        if listing is not None:
            if date_key < str(listing):
                continue
            return False

        window_start, before = _sse_no_data_window(
            no_data_before.get(code)
        )
        if (
            window_start is not None
            and before is not None
            and window_start <= date_key < before
        ):
            continue

        return False
    return True


def fetch_share_snapshots_sh(
    dates,
    codes=None,
    max_workers=None,
    cache_dir=None,
    request_interval=0.0,
    max_retries=None,
    retry_backoff=None,
    connect_timeout=None,
    read_timeout=None,
    breaker_threshold=None,
    progress_every=50,
):
    """按交易日获取上交所全市场 ETF 份额快照。

    优化要点：
        1. 有限并发（默认 3 线程），不再逐日串行。
        2. 超时、重试、并发、熔断参数集中配置。
        3. 按错误类型区分重试策略（429 降速、4xx 不重试）。
        4. 连续失败达到阈值时熔断，剩余日期记入状态文件，下次续跑。
        5. 已缓存日期不重复请求；ETF 成立前的日期不视为缺失。
        6. 成功数据立即按 ETF 落盘（原子写入）。

    返回 snapshots 字典：{日期: DataFrame 或 None}。
    """
    ak = _get_akshare()

    max_workers = SSE_MAX_WORKERS if max_workers is None else int(max_workers)
    max_retries = SSE_MAX_RETRIES if max_retries is None else int(max_retries)
    connect_timeout = (
        SSE_CONNECT_TIMEOUT if connect_timeout is None else float(connect_timeout)
    )
    read_timeout = (
        SSE_READ_TIMEOUT if read_timeout is None else float(read_timeout)
    )
    breaker_threshold = (
        SSE_BREAKER_THRESHOLD if breaker_threshold is None else int(breaker_threshold)
    )
    if retry_backoff is None:
        retry_backoff = tuple(
            SSE_RETRY_BASE_DELAY * (2 ** i) for i in range(max(1, max_retries))
        )

    snapshots = {}
    missing = []
    cached_codes = []
    accum = {}
    listing_dates = {}
    failed_dates = {}

    status = _load_sse_status(cache_dir)
    no_data_before = dict(status.get("no_data_before") or {})
    date_keys = [_date_str(d) for d in dates]
    window_start = min(date_keys) if date_keys else None

    # ---------- 1. 按 ETF 缓存判断覆盖，只请求真正缺失的日期 ----------
    if codes:
        codes = [_normalize_code(c) for c in codes]
        per_etf = {
            code: _read_share_cache(code, "SH", cache_dir=cache_dir)
            for code in codes
        }
        cached_codes = [
            code
            for code in codes
            if per_etf.get(code) is not None and not per_etf[code].empty
        ]
        listing_dates = {
            code: str(value)
            for code, value in SSE_ETF_LISTING_DATES.items()
            if code in codes
        }
        # 逐日落盘用的内存镜像：启动时读一次缓存，之后每天只做一次原子写。
        accum = {
            code: (
                {
                    date_key: float(value)
                    for date_key, value in per_etf[code]["Share"].items()
                }
                if per_etf.get(code) is not None and not per_etf[code].empty
                else {}
            )
            for code in codes
        }
        for date in dates:
            key = _date_str(date)
            if _sse_date_covered(
                per_etf,
                codes,
                key,
                listing_dates=listing_dates,
                no_data_before=no_data_before,
            ):
                # 只收集该日确实有数据的 ETF（上市前/无数据的 ETF 跳过）。
                present_codes = []
                present_values = []
                for code in codes:
                    frame = per_etf.get(code)
                    if frame is None or key not in frame.index:
                        continue
                    present_codes.append(code)
                    present_values.append(float(frame.loc[key, "Share"]))

                if present_codes:
                    snapshots[key] = pd.DataFrame({
                        "基金代码": present_codes,
                        "基金份额": present_values,
                    })
            else:
                missing.append(key)
    else:
        missing = [_date_str(d) for d in dates]

    total = len(dates)
    cached_count = len(snapshots)
    covered_dates = list(snapshots.keys())
    print(
        f"[SSE] 历史份额数据更新：总日期 {total}，"
        f"本地已覆盖 {cached_count}，待请求 {len(missing)}"
    )

    if codes:
        no_cache = [c for c in codes if c not in cached_codes]
        print(
            f"[SSE] 本地缓存识别来源：sse_etf 已有缓存 "
            f"{len(cached_codes)}/{len(codes)} 只；"
            + (
                f"无本地缓存 {len(no_cache)} 只："
                f"{', '.join(no_cache[:20])}"
                + ("…" if len(no_cache) > 20 else "")
                if no_cache
                else "全部目标 ETF 均有可读缓存"
            )
        )
        unknown_listing = [
            c for c in codes
            if c not in listing_dates and c not in no_data_before
        ]
        print(
            f"[SSE] 覆盖判断依据：上市日期已核实 "
            f"{len(listing_dates)} 只，已确认无数据 "
            f"{len([c for c in codes if c in no_data_before])} 只，"
            f"待核实 {len(unknown_listing)} 只"
            + (
                f"（{', '.join(unknown_listing[:20])}）"
                if unknown_listing
                else ""
            )
        )

    # ---------- 2. 统计状态（请求 / 快照 / 提取 / 写入分离） ----------
    lock = threading.Lock()
    state = {
        "done": 0,
        "success": 0,
        "failed": 0,
        "retries": 0,
        "consecutive_failures": 0,
        "breaker_open": False,
        "started": time.time(),
        "request_success": 0,
        "request_failed": 0,
        "snapshot_success": 0,
        "rows_written": 0,
        "empty_target_dates": 0,
    }
    extracted_codes = set()
    saved_codes = set()
    zero_events = []
    anomaly_noted = set()

    def build_status(body_status):
        success_dates = sorted(
            d for d, v in snapshots.items() if isinstance(v, pd.DataFrame)
        )
        pending_dates = sorted(
            d for d, v in snapshots.items() if v is None
        )
        return {
            "updated_at": pd.Timestamp.now().isoformat(timespec="seconds"),
            "status": body_status,
            "total_dates": total,
            "completed_dates": success_dates,
            "failed_dates": sorted(failed_dates),
            "pending_dates": pending_dates,
            "request_success": state["request_success"],
            "request_failed": state["request_failed"],
            "snapshot_success": state["snapshot_success"],
            "rows_written": state["rows_written"],
            "extracted_codes": sorted(extracted_codes),
            "saved_codes": sorted(saved_codes),
            "empty_target_dates": state["empty_target_dates"],
            "zero_share_events": list(zero_events),
            "no_data_before": dict(no_data_before),
            # 兼容旧字段
            "success": success_dates,
            "failed": dict(failed_dates),
            "pending": pending_dates,
            "stats": {
                "total": total,
                "cached": cached_count,
                "covered": len(covered_dates),
                "requested": len(missing),
                "success": state["success"],
                "failed": state["failed"],
                "retries": state["retries"],
                "breaker_open": state["breaker_open"],
                "max_workers": max_workers,
                "request_success": state["request_success"],
                "request_failed": state["request_failed"],
                "snapshot_success": state["snapshot_success"],
                "rows_written": state["rows_written"],
                "extracted_codes": len(extracted_codes),
                "saved_codes": len(saved_codes),
                "empty_target_dates": state["empty_target_dates"],
            },
        }

    last_status_at = {"ts": 0.0}

    def save_progress(body_status="running"):
        try:
            _save_sse_status(build_status(body_status), cache_dir)
        except Exception as exc:
            print(f"[SSE] 状态文件写入失败（不影响采集）：{exc}")
            return
        last_status_at["ts"] = time.time()

    if not missing:
        save_progress("finished")
        return snapshots

    def mark_confirmed_no_data():
        """一次「完整且全部成功」的采集后，记录已确认无数据的日期边界。

        只有满足以下全部条件才写标记，避免把失败/中断误当成「无数据」：
            1. 本轮所有待请求日期都处理完毕；
            2. 没有任何失败日期；
            3. 未触发熔断。
        标记语义：该代码在其缓存首个数据日之前（或全部请求日期）接口确实没有数据。
        """
        if not codes:
            return
        if failed_dates or state["breaker_open"]:
            return
        if state["done"] != len(missing):
            return

        if not window_start:
            return

        last_requested = max(missing) if missing else None
        updated = 0
        for code in codes:
            if code in listing_dates:
                continue
            values = accum.get(code) or {}
            if values:
                marker = min(values)
            elif last_requested:
                marker = _date_str(
                    pd.Timestamp(last_requested) + pd.Timedelta(days=1)
                )
            else:
                continue

            # 只在整个请求窗口内确认「无数据」，窗口外的日期不做结论。
            if marker <= window_start:
                continue

            old_start, _ = _sse_no_data_window(no_data_before.get(code))
            start = (
                min(old_start, window_start)
                if old_start is not None
                else window_start
            )
            entry = {"from": start, "before": marker}
            if no_data_before.get(code) != entry:
                no_data_before[code] = entry
                updated += 1
        if updated:
            print(
                f"[SSE] 已记录 {updated} 只 ETF 的「确认无数据」日期边界，"
                f"下次运行不再请求上市前/无数据日期"
            )

    def fetch_one(date):
        """请求单个日期；返回 (date, DataFrame|None, error_kind|None)。"""
        total_attempts = max(1, max_retries + 1)
        last_kind = None

        for attempt in range(1, total_attempts + 1):
            with lock:
                if state["breaker_open"]:
                    return date, None, "breaker"

            try:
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
                return date, raw, None

            except Exception as exc:
                kind, retryable = _classify_sse_error(exc)
                last_kind = kind

                with lock:
                    state["retries"] += 1

                if not retryable or attempt >= total_attempts:
                    return date, None, kind

                if kind == "rate_limit":
                    wait = SSE_RATE_LIMIT_DELAY
                else:
                    wait = retry_backoff[min(attempt - 1, len(retry_backoff) - 1)]

                time.sleep(wait)

        return date, None, last_kind

    print(
        f"[SSE] 开始请求：并发 {max_workers}，"
        f"超时 {connect_timeout:.0f}/{read_timeout:.0f}s，"
        f"最多重试 {max_retries} 次，"
        f"连续失败 {breaker_threshold} 次熔断"
    )

    # 分批提交，便于熔断后立即停止提交新任务。
    batch_size = max(1, max_workers) * 4
    pending_dates = list(missing)
    body_status = "running"

    try:
        with _sse_request_timeout(
            connect_timeout, read_timeout
        ) as timeout_applied:
            if timeout_applied:
                print(
                    f"[SSE] 请求超时已生效：连接 {connect_timeout:.0f}s / "
                    f"读取 {read_timeout:.0f}s"
                )
            else:
                print(
                    f"[SSE] 注意：当前 AkShare 版本无法设置请求超时，"
                    f"连接 {connect_timeout:.0f}s / 读取 {read_timeout:.0f}s "
                    f"仅用于日志，未作用于底层请求"
                )

            while pending_dates:
                with lock:
                    if state["breaker_open"]:
                        break

                batch = pending_dates[:batch_size]
                pending_dates = pending_dates[batch_size:]

                with ThreadPoolExecutor(
                    max_workers=max(1, max_workers)
                ) as executor:
                    futures = {
                        executor.submit(fetch_one, d): d for d in batch
                    }

                    for future in as_completed(futures):
                        date, result, kind = future.result()
                        saved = False
                        today_extracted = 0
                        request_ok = isinstance(result, pd.DataFrame)

                        with lock:
                            if request_ok:
                                state["request_success"] += 1
                            elif kind != "breaker":
                                state["request_failed"] += 1

                        if request_ok:
                            # ---- 逐只 ETF 提取，并区分正常/异常数据 ----
                            values = {}
                            anomalies = []
                            for code in codes or []:
                                value, reason, raw = _share_row_from_snapshot(
                                    result, code
                                )
                                if reason == "ok":
                                    values[code] = value
                                elif reason in ("zero", "negative", "invalid"):
                                    anomalies.append((code, reason, raw))

                            with lock:
                                state["snapshot_success"] += 1

                            today_extracted = len(values)
                            if values:
                                extracted_codes.update(values)
                            elif codes:
                                with lock:
                                    state["empty_target_dates"] += 1

                            for code, reason, raw in anomalies:
                                note_key = (code, reason)
                                if note_key not in anomaly_noted:
                                    anomaly_noted.add(note_key)
                                    message = {
                                        "zero": "份额为零（语义待核实，未写入缓存）",
                                        "negative": "负份额（异常数据，已忽略）",
                                        "invalid": "份额无法转换为数值（已忽略）",
                                    }[reason]
                                    print(
                                        f"[SSE] 份额异常 {code} {date} "
                                        f"原始值 {raw!r}：{message}"
                                    )
                                if reason == "zero" and len(zero_events) < 50:
                                    zero_events.append(
                                        {
                                            "code": code,
                                            "date": date,
                                            "raw": str(raw),
                                        }
                                    )

                            # 成功数据立即按 ETF 原子落盘（断点续跑依赖这一步）。
                            lost = []
                            for code, value in values.items():
                                try:
                                    accum[code][date] = value
                                    _write_sse_share_series(
                                        code,
                                        accum[code],
                                        cache_dir=cache_dir,
                                    )
                                    saved_codes.add(code)
                                    with lock:
                                        state["rows_written"] += 1
                                except Exception as exc:
                                    lost.append(code)
                                    print(
                                        f"[SSE] {date} 份额缓存写入失败 "
                                        f"{code}：{exc}；不影响其他 ETF"
                                    )

                            if lost:
                                kind = "persist"
                                print(
                                    f"[SSE] {date} 有 {len(lost)} 只 ETF "
                                    f"未落盘，该日不计入成功，下次重试"
                                )
                            else:
                                saved = True

                        with lock:
                            state["done"] += 1

                            if saved:
                                snapshots[date] = result
                                state["success"] += 1
                                state["consecutive_failures"] = 0
                            else:
                                snapshots[date] = None
                                state["failed"] += 1
                                if kind != "breaker":
                                    state["consecutive_failures"] += 1
                                    failed_dates[date] = kind

                                if (
                                    not state["breaker_open"]
                                    and state["consecutive_failures"]
                                    >= breaker_threshold
                                ):
                                    state["breaker_open"] = True
                                    print(
                                        f"[SSE] 连续失败 "
                                        f"{state['consecutive_failures']} 次，"
                                        f"触发熔断；剩余日期记入状态文件，"
                                        f"下次续跑"
                                    )

                            done = state["done"]
                            if done % progress_every == 0 or done == len(missing):
                                elapsed = time.time() - state["started"]
                                rate = done / elapsed if elapsed > 0 else 0
                                remain = len(missing) - done
                                eta = remain / rate if rate > 0 else 0
                                code_total = len(codes or [])
                                print(
                                    f"[SSE] 进度 {done}/{len(missing)} | "
                                    f"请求成功 {state['request_success']} "
                                    f"请求失败 {state['request_failed']} | "
                                    f"有效快照 {state['snapshot_success']} | "
                                    f"本日提取 ETF "
                                    f"{today_extracted}/{code_total} | "
                                    f"累计提取 "
                                    f"{len(extracted_codes)}/{code_total} | "
                                    f"累计写入 {len(saved_codes)} 只 / "
                                    f"{state['rows_written']} 行 | "
                                    f"空目标日期 "
                                    f"{state['empty_target_dates']} | "
                                    f"重试 {state['retries']} | "
                                    f"预计剩余 {eta/60:.1f} 分钟"
                                )

                        # 定时状态保存：每批结束或超过间隔都写一次
                        if time.time() - last_status_at["ts"] >= SSE_STATUS_INTERVAL:
                            save_progress("running")

                save_progress("running")

        body_status = "finished" if not failed_dates else "partial"
    except KeyboardInterrupt:
        body_status = "interrupted"
        raise
    except Exception:
        body_status = "error"
        raise
    finally:
        if body_status == "finished":
            try:
                mark_confirmed_no_data()
            except Exception as exc:
                print(f"[SSE] 「确认无数据」标记更新失败：{exc}")
        save_progress(body_status)

    if failed_dates:
        print(
            f"[SSE] 本轮失败 {len(failed_dates)} 天，"
            f"已记入 {SSE_STATUS_FILENAME}，下次运行会重试"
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

def _rebuild_month_from_etf_cache(
    all_dates, expected_dates, cache_dir=None, codes=None
):
    """从按 ETF 缓存（szse_etf/{code}.pkl）重建某段日期的长表。

    只包含 szse_etf 缓存中实际存在的 ETF；返回结构与旧月缓存兼容：
    列为 日期 / 基金代码 / 基金份额。

    传入 codes 时只读取本次需要的 ETF，避免旧 ETF 的完整历史把新增 ETF
    缺失的月份误判为「已覆盖」。all_dates 为兼容旧调用保留，不再使用。
    """
    root = _cache_root(cache_dir) / "szse_etf"

    if codes:
        paths = [
            root / f"{_normalize_code(code)}.pkl"
            for code in codes
        ]
    elif root.exists():
        paths = sorted(root.glob("*.pkl"))
    else:
        return pd.DataFrame(columns=["日期", "基金代码", "基金份额"])

    rows = []
    for path in paths:
        if not path.exists():
            continue
        code = path.stem
        frame = _read_share_cache(code, "SZ", cache_dir=cache_dir)
        if frame is None or frame.empty:
            continue
        part = frame[
            frame.index.isin(expected_dates)
        ]
        for date_key, row in part.iterrows():
            rows.append({
                "日期": date_key,
                "基金代码": code,
                "基金份额": float(row["Share"]),
            })

    if not rows:
        return pd.DataFrame(columns=["日期", "基金代码", "基金份额"])

    result = pd.DataFrame(rows)
    result = result.drop_duplicates(
        subset=["基金代码", "日期"], keep="last"
    )
    return result.sort_values(
        ["日期", "基金代码"]
    ).reset_index(drop=True)


def get_share_sz_raw(dates, cache_dir=None, codes=None):
    """
    获取深交所ETF份额数据，按自然月读取或更新按 ETF 缓存。

    缓存规则：
    1. 数据按 ETF 独立缓存在 szse_etf/{code}.pkl。
    2. 历史月份只有在缓存覆盖本次需要的全部交易日、且覆盖全部目标 ETF 时才复用。
    3. 某只 ETF 的缓存起点晚于查询日期时，视为当时尚未上市，不算缺失。
    4. 缓存缺少所需日期或缺少目标 ETF 时，重新请求该自然月数据。
    5. 当前月份每次运行都尝试刷新。
    6. 刷新失败时，旧缓存能覆盖的日期照常使用。
    7. 只将字段完整、日期覆盖合格的数据写入缓存。
    8. 仍然缺失的日期按缺失值处理，不中断计算。

    codes=None 时保持旧行为：不区分目标 ETF，只按日期判断覆盖。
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

    codes = [_normalize_code(c) for c in codes] if codes else None

    start = pd.Timestamp(dates[0]).normalize()
    end = pd.Timestamp(dates[-1]).normalize()

    # 份额缓存按 ETF 独立保存（szse_etf/{code}.pkl）。
    # 旧按月缓存已废弃，不再读取，也不再写入。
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

    def uncovered_dates(data, expected_dates, codes=None):
        """本次需要的交易日中仍然缺失的部分。

        传入 codes 时逐只 ETF 检查：某只 ETF 完全没有数据、或在数据起点之后
        缺少某个交易日，都算缺失；数据起点之前的日期视为当时尚未上市。
        """
        if data is None or data.empty:
            return list(expected_dates)

        if not codes:
            available = set(data["日期"].dropna().astype(str))
            return [d for d in expected_dates if d not in available]

        missing = []
        for code in codes:
            part = data[data["基金代码"] == code]
            available = (
                set(part["日期"].dropna().astype(str))
                if not part.empty
                else set()
            )
            first = min(available) if available else None
            for date_key in expected_dates:
                if date_key in available:
                    continue
                if first is not None and date_key < first:
                    continue
                if date_key not in missing:
                    missing.append(date_key)
        return sorted(missing)

    def covers_dates(data, expected_dates, codes=None):
        """检查数据是否覆盖本次需要的全部交易日（以及全部目标 ETF）。"""
        return not uncovered_dates(data, expected_dates, codes)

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

        # 从按 ETF 缓存重建该月数据（只包含本次需要的 ETF）。
        cached = _rebuild_month_from_etf_cache(
            dates, expected_dates, cache_dir, codes=codes
        )

        cache_complete = covers_dates(
            cached,
            expected_dates,
            codes,
        )

        is_current_month = period == current_month

        # 历史月份：缓存覆盖全部所需日期与全部目标 ETF，直接复用。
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

        if codes and not is_current_month:
            missing_codes = [
                code for code in codes
                if code not in set(cached["基金代码"])
            ]
            if missing_codes:
                print(
                    f"[资金流] 深交所份额 {period}："
                    f"本地缓存缺少 {len(missing_codes)} 只 ETF"
                    f"（{', '.join(missing_codes[:10])}），需要补取"
                )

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

        # ---------- 4. 请求成功：立即按 ETF 原子落盘，同时保留在内存 ----------
        if raw is not None and not raw.empty:
            frames.append(raw)

            if codes:
                _persist_szse_snapshots(raw, codes, cache_dir=cache_dir)

            print(
                f"[资金流] 深交所份额 {period}："
                f"接口返回 {len(raw)} 行，覆盖本次需要的 "
                f"{len(expected_dates)} 个交易日"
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
            missing_dates = uncovered_dates(
                cached, expected_dates, codes
            )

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
        raw_df = get_share_sz_raw(
            dates, cache_dir=cache_dir, codes=[code]
        )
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
# 单只 ETF 资金流计算结果缓存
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
    将本轮份额、净值数据合并到单只 ETF 的资金流缓存。

    缓存字段：
        Share：基金份额
        NAV：单位净值
        Flow：每日资金流（亿元）

    更新规则：
        1. 首次运行：计算全部数据并缓存。
        2. 新增交易日：只计算新增日期及其后一个交易日。
        3. 份额或净值发生变化：重新计算受影响日期及其后一个交易日。
        4. 公式版本变化：重新计算缓存中的全部历史数据。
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
    # 净值 0/负数不是有效值，按缺失处理，避免资金流被算成 0。
    current["NAV"] = current["NAV"].where(current["NAV"] > 0)
    current = current[~current.index.duplicated(keep="last")]
    current = current.sort_index()

    cached = _read_cache(path)

    # 检查缓存结构是否完整。
    valid_cache = (
        isinstance(cached, pd.DataFrame)
        and {"Share", "NAV", "Flow"}.issubset(cached.columns)
    )

    if valid_cache:
        cached = cached[["Share", "NAV", "Flow"]].copy()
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
        cached["Flow"] = pd.to_numeric(
            cached["Flow"], errors="coerce"
        )
    else:
        cached = None

    # 首次运行，或者缓存结构不完整。
    if cached is None:
        merged = current.copy()
        merged["Flow"] = (
            merged["Share"].diff() * merged["NAV"] / 1e8
        )
        changed_dates = set(merged.index)

        print(
            f"[资金流缓存] {code}：本地无可用缓存，"
            f"按 {len(merged)} 个交易日全量计算"
        )

    else:
        old_version = cached.attrs.get("flow_cache_version", 0)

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

        # 更新份额和净值。
        merged.loc[current.index, ["Share", "NAV"]] = (
            current[["Share", "NAV"]]
        )

        merged = merged.sort_index()

        # 公式版本发生变化时，重算全部历史资金流。
        if old_version != FLOW_CACHE_VERSION:
            merged["Flow"] = (
                merged["Share"].diff()
                * merged["NAV"]
                / 1e8
            )

            print(
                f"[资金流缓存] {code}：计算公式版本由 v{old_version} "
                f"变为 v{FLOW_CACHE_VERSION}，"
                f"重算全部 {len(merged)} 个交易日"
            )

        elif changed_dates:
            # 份额变化会影响当天和下一个交易日的资金流。
            affected_dates = set(changed_dates)

            all_dates = list(merged.index)
            positions = {
                date: i for i, date in enumerate(all_dates)
            }

            for date in changed_dates:
                pos = positions.get(date)
                if pos is not None and pos + 1 < len(all_dates):
                    affected_dates.add(all_dates[pos + 1])

            # 只更新受影响的资金流。
            for date in affected_dates:
                pos = positions.get(date)
                if pos is None:
                    continue

                today_share = merged.iloc[pos]["Share"]
                today_nav = merged.iloc[pos]["NAV"]

                if pos == 0:
                    previous_share = float("nan")
                else:
                    previous_share = merged.iloc[pos - 1]["Share"]

                if (
                    pd.notna(today_share)
                    and pd.notna(previous_share)
                    and pd.notna(today_nav)
                ):
                    flow = (
                        (today_share - previous_share)
                        * today_nav
                        / 1e8
                    )
                else:
                    flow = float("nan")

                merged.at[date, "Flow"] = flow

            print(
                f"[资金流缓存] {code}：份额或净值有 "
                f"{len(changed_dates)} 个日期发生变化，"
                f"重算 {len(affected_dates)} 个日期的资金流"
            )

        else:
            print(
                f"[资金流缓存] {code}：份额和净值与本地缓存一致，"
                f"资金流无需重算"
            )

    merged.index.name = "Date"
    merged = merged[["Share", "NAV", "Flow"]]

    # 份额或净值缺失的日期，资金流必须是 NaN，
    # 不能被旧缓存中残留的 0 污染，否则曲线会掉到 0。
    missing_inputs = merged["Share"].isna() | merged["NAV"].isna()
    merged.loc[missing_inputs, "Flow"] = float("nan")

    merged.attrs["flow_cache_version"] = FLOW_CACHE_VERSION

    # 原子写入，避免程序中断造成缓存文件损坏。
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
    计算单只 ETF 资金流，并使用本地计算结果缓存。

    dates 必须包含展示区间前一个交易日，
    用于计算第一个展示日的份额变化。

    返回：
        DataFrame，包含 Share、NAV、Flow 三列。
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
    sh_max_workers=None,
    sh_request_interval=0.0,
    sh_max_retries=None,
):
    """
    生成 ETF 日度资金流表。

    start指定时按[start, end]完整区间抓取；不指定时保持旧版days参数行为。
    返回值不包含用于diff的区间前基准交易日。

    返回的 DataFrame 通过 ``board.attrs["flow_integrity"]`` 附带本轮采集的
    完整性信息（总数、成功数、失败清单及原因），可用 ``get_flow_integrity()``
    读取。该信息仅作诊断用途，不改变资金流计算口径与列结构。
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
    failures = []#本轮计算失败的 ETF，用于完整性诊断

    sh_codes = [c for c in etf_pool.values() if _market_of(c) == "SH"]#分别筛选上交所和深交所ETF
    sz_codes = [c for c in etf_pool.values() if _market_of(c) == "SZ"]#分别筛选上交所和深交所ETF

    # 更新前先识别旧目录中的有效缓存（只复制/合并，不删除旧文件）。
    _prepare_share_cache(codes=list(dict.fromkeys(sh_codes + sz_codes)), cache_dir=cache_dir)

    snapshots = (#如果ETF池里存在上交所ETF，就提前获取上交所份额快照
        fetch_share_snapshots_sh(
            all_dates,
            codes=sh_codes,
            max_workers=sh_max_workers,
            cache_dir=cache_dir,
            request_interval=sh_request_interval,
            max_retries=sh_max_retries,
        )
        if sh_codes else None
    )
    sz_raw = (   # 深市份额按自然月请求一次，多只 ETF 复用；覆盖判断逐只 ETF 进行
        get_share_sz_raw(all_dates, cache_dir=cache_dir, codes=sz_codes)
        if sz_codes else None
    )

    # 深市：按 ETF 分别落盘（网络粒度仍是按自然月一次请求）。
    if sz_codes and sz_raw is not None and not sz_raw.empty:
        _persist_szse_snapshots(sz_raw, sz_codes, cache_dir=cache_dir)

    for idx, (name, code) in enumerate(etf_pool.items(), start=1):#遍历ETF，逐只计算资金流
        market = _market_of(code)
        print(f"[资金流] ({idx}/{len(etf_pool)}) {name} {code}")
        try:
            df = calc_etf_flow(
                code, all_dates, name=name, market=market,
                snapshots=snapshots, sz_raw=sz_raw, cache_dir=cache_dir,
            )
            columns.append(df["Flow"].reindex(show_dates).rename(name))
        except Exception as exc:
            print(
                f"[资金流] ({idx}/{len(etf_pool)}) {name} {code} "
                f"计算失败，该列全部填 NaN：{exc}"
            )
            failures.append(
                {"名称": name, "代码": code, "原因": f"{type(exc).__name__}: {exc}"}
            )
            columns.append(_empty_series(show_dates, name))

    board = pd.concat(columns, axis=1)#把37只ETF合并成一张表
    board.index.name = "日期"
    if include_total:
        board.insert(0, "合计", board.sum(axis=1, min_count=1))

    # 完整性信息只挂在 attrs 上，不新增列，避免影响 CSV 结构与下游计算。
    board.attrs["flow_integrity"] = {
        "total": len(etf_pool),
        "success_count": len(etf_pool) - len(failures),
        "failed_count": len(failures),
        "failures": failures,
        "complete": not failures,
    }
    if failures:
        print(
            f"[资金流] 本轮采集不完整：成功 {len(etf_pool) - len(failures)}"
            f"/{len(etf_pool)} 只，失败 {len(failures)} 只；"
            f"合计列为部分数据，不代表全市场总额。"
        )
    return board


def build_flow_category_board(detail_board):#接收已经计算好的ETF明细表，把37只ETF按照8个分类分别汇总
    """
    从37只ETF明细表直接生成8个分类和全部合计。
    不发起任何网络请求，避免分类阶段重复抓取历史数据。

    若 ``detail_board`` 带有 ``flow_integrity``（由 ``get_flow_board`` 写入），
    会把该信息转换为分类级完整性并写入 ``result.attrs["flow_integrity"]``：
    某分类内只要有 ETF 失败，该分类即标记为不完整；「全部合计」只要存在
    任何失败即标记为不完整。
    """
    if detail_board is None or detail_board.empty:
        raise ValueError("detail_board不能为空")

    category_columns = {}
    category_failures = {}
    for category, pool in FLOW_ETF_POOLS.items():
        names = [name for name in pool if name in detail_board.columns]
        category_failures[category] = [
            name for name in pool if name not in detail_board.columns
        ]
        if not names:
            category_columns[category] = _empty_series(detail_board.index, category)
        else:
            category_columns[category] = (
                detail_board[names].sum(axis=1, min_count=1).rename(category)
            )

    result = pd.concat(category_columns.values(), axis=1)
    result["全部合计"] = result.sum(axis=1, min_count=1)
    result.index.name = "日期"

    detail_integrity = get_flow_integrity(detail_board)
    if detail_integrity:
        failed_names = {
            item["名称"] for item in detail_integrity.get("failures", [])
        }
        category_status = {
            category: {
                "total": len(FLOW_ETF_POOLS[category]),
                "failed": [
                    name
                    for name in FLOW_ETF_POOLS[category]
                    if name in failed_names or name in category_failures[category]
                ],
            }
            for category in FLOW_ETF_POOLS
        }
        result.attrs["flow_integrity"] = {
            "total": detail_integrity.get("total"),
            "success_count": detail_integrity.get("success_count"),
            "failed_count": detail_integrity.get("failed_count"),
            "failures": list(detail_integrity.get("failures", [])),
            "complete": detail_integrity.get("complete"),
            "categories": category_status,
            "incomplete_categories": [
                category
                for category, status in category_status.items()
                if status["failed"]
            ],
        }
    return result


def get_flow_integrity(board):
    """返回资金流表的完整性信息；没有该信息时返回 None。

    返回字典字段：
        total / success_count / failed_count / failures / complete，
    由 ``build_flow_category_board`` 生成的分类表还会额外包含
    ``categories`` 与 ``incomplete_categories``。
    """
    if board is None:
        return None
    return getattr(board, "attrs", {}).get("flow_integrity")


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
    sh_max_workers=None,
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
