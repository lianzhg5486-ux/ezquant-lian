"""
指数行情数据源（腾讯）
======================
技术分析专用取数层，独立于 `ezquant.data`，不与其共享缓存或接口。

数据源：
    akshare.index_zh_daily_tx
    腾讯证券日频历史行情，支持自定义时间范围。
    前复权口径，与新浪接口不可混用。

代码格式：
    必须带市场标识，如 sh000300、sz399006、sz399975。
    传纯数字（000300）或错误前缀会抛 akshare.exceptions.APIError。

用法：
    from tech_analysis.index_data import get_index_daily

    df = get_index_daily("sh000300", start="2024-01-01")
    print(df.tail())
"""

from __future__ import annotations

import numpy as np
import pandas as pd

__all__ = [
    "get_index_daily",
    "get_etf_daily",
    "get_etf_daily_qfq",
    "etf_symbol_from_code",
    "get_index_etfs_daily",
    "normalize_symbol",
    "INDEX_COLUMNS",
    "BROAD_INDEX_POOL",
    "INDUSTRY_INDEX_POOL",
    "DEFAULT_INDEX_POOL",
    "ETF_TECH_POOL",
    "UNAVAILABLE_SYMBOLS",
]

# akshare 返回的原始列顺序
INDEX_COLUMNS = [
    "date",
    "open",
    "close",
    "high",
    "low",
    "volume",
    "turnover",
    "amount",
]

# 指数池：与看板的 8 个宽基 + 13 个行业/主题指数保持一致。
# 注意：腾讯源不支持 931xxx 系列（如 消费50 931139），
# 该指数在下方单独标注，get_index_daily 会明确报错而非静默返回空表。
BROAD_INDEX_POOL = {
    "沪深300": "sh000300",
    "中证A500": "sh000510",
    "创业板指": "sz399006",
    "创业板50": "sz399673",
    "科创50": "sh000688",
    "上证50": "sh000016",
    "中证500": "sh000905",
    "中证1000": "sh000852",
}

INDUSTRY_INDEX_POOL = {
    "全指医药": "sh000991",
    "全指消费": "sh000990",
    "中证消费": "sh000932",
    "全指金融": "sh000992",
    "证券公司": "sz399975",
    "养老产业": "sz399812",
}

DEFAULT_INDEX_POOL = {**BROAD_INDEX_POOL, **INDUSTRY_INDEX_POOL}

# ETF 技术分析池：行情来自新浪 fund_etf_hist_sina，缓存字段与指数池一致。
# 与指数池分开维护，避免改变 DEFAULT_INDEX_POOL 的既有测试口径。
ETF_TECH_POOL = {
    "黄金ETF": "sz159934",
    "纳指100ETF": "sh513100",
    "沪深300ETF": "sh510300",
    "创业板ETF": "sz159915",
}

# 腾讯源确认取不到数据的代码，调用时给出可读提示
UNAVAILABLE_SYMBOLS = {
    "sh931139": "腾讯源不支持 931xxx 系列（中证定制指数），消费50 暂无日线数据",
}


def normalize_symbol(symbol: str) -> str:
    """
    校验并标准化指数代码。

    只接受带 sh/sz 前缀的 8 位代码；纯数字会明确报错，
    避免把 000300 这类代码误传给腾讯接口后得到空结果。
    """
    if not isinstance(symbol, str):
        raise TypeError(f"symbol 必须是字符串，当前为 {type(symbol).__name__}")

    code = symbol.strip().lower()
    if not code:
        raise ValueError("symbol 不能为空")

    if not (code.startswith("sh") or code.startswith("sz")):
        raise ValueError(
            f"指数代码需带市场标识（sh/sz），当前为 {symbol!r}。"
            "例如沪深300 应写作 sh000300，创业板指应写作 sz399006。"
        )

    if len(code) != 8 or not code[2:].isdigit():
        raise ValueError(
            f"指数代码格式不正确：{symbol!r}，应为 sh/sz + 6 位数字，如 sh000300"
        )

    return code


def _to_akshare_date(value) -> str:
    """把多种日期写法统一成 akshare 需要的 YYYYMMDD。"""
    if value is None or value == "":
        return ""
    if isinstance(value, str) and value.strip().isdigit() and len(value.strip()) == 8:
        return value.strip()
    stamp = pd.Timestamp(value)
    return stamp.strftime("%Y%m%d")


def get_index_daily(
    symbol: str,
    start=None,
    end=None,
) -> pd.DataFrame:
    """
    获取单个指数的日频历史行情（腾讯源，前复权）。

    参数：
        symbol: 带市场标识的指数代码，如 sh000300
        start:  开始日期，支持 "2024-01-01" / "20240101" / Timestamp，空则取全部
        end:    结束日期，格式同上，空则到最新交易日

    返回：
        DataFrame，以交易日为索引，列为：
        Open、High、Low、Close、Volume、Turnover、Amount
        其中 Volume 单位为股，Amount 单位为元，Turnover 为小数换手率。
    """
    import akshare as ak

    code = normalize_symbol(symbol)

    if code in UNAVAILABLE_SYMBOLS:
        raise ValueError(f"{code} 无法获取：{UNAVAILABLE_SYMBOLS[code]}")

    raw = ak.index_zh_daily_tx(
        symbol=code,
        start_date=_to_akshare_date(start),
        end_date=_to_akshare_date(end),
    )

    if raw is None or raw.empty:
        raise ValueError(f"腾讯接口未返回 {code} 的行情数据")

    frame = raw.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.loc[frame["date"].notna()].sort_values("date")
    frame = frame.drop_duplicates(subset="date", keep="last")

    frame = frame.rename(
        columns={
            "open": "Open",
            "high": "High",
            "low": "Low",
            "close": "Close",
            "volume": "Volume",
            "turnover": "Turnover",
            "amount": "Amount",
        }
    ).set_index("date")

    frame.index.name = "日期"
    numeric = ["Open", "High", "Low", "Close", "Volume", "Turnover", "Amount"]
    for column in numeric:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

    return frame[numeric]


def get_etf_daily(
    symbol: str,
    start=None,
    end=None,
) -> pd.DataFrame:
    """
    获取单只 ETF 的原始不复权日频行情（新浪 fund_etf_hist_sina）。

    复用 ``ezquant.data.get_etf`` 的数据获取与字段整理逻辑，返回与
    ``get_index_daily`` 相同的列契约。新浪 ETF 接口不提供换手率，
    Turnover 保持 NaN，不做补零或伪造。复权行情请走 ``get_etf_daily_qfq``。
    """
    from ezquant.data import get_etf as sina_get_etf

    code = normalize_symbol(symbol)
    # generate_data 以 1990-01-01 作为全历史探测下界；get_etf 不接受 None 起点。
    if start is None:
        start = "1990-01-01"
    frame = sina_get_etf(code[2:], start=start, end=end)
    frame = frame.rename(columns={"Date": "date"}).copy()
    frame = frame.sort_index()
    frame["Turnover"] = float("nan")
    frame.index.name = "日期"
    return frame[["Open", "High", "Low", "Close", "Volume", "Turnover", "Amount"]]


def etf_symbol_from_code(code: str) -> str:
    """把 project 内的 6 位 ETF 代码转换为带市场标识的腾讯/新浪代码。"""
    value = str(code).strip().lower()
    if value.startswith(("sh", "sz")):
        return normalize_symbol(value)
    if len(value) != 6 or not value.isdigit():
        raise ValueError(f"ETF 代码格式不正确：{code!r}")
    return ("sh" if value[0] in {"5", "6", "9"} else "sz") + value


def _fetch_tx_adjusted(code: str, adjust: str, start_date: str, end_date: str) -> pd.DataFrame:
    """读取腾讯复权行情并统一为项目列契约。"""
    import akshare as ak

    raw = ak.stock_zh_a_hist_tx(
        symbol=code, start_date=start_date, end_date=end_date, adjust=adjust
    )
    if raw is None or raw.empty:
        raise ValueError(f"腾讯接口未返回 {code} 的 {adjust} 行情数据")
    frame = raw.rename(
        columns={
            "open": "Open", "close": "Close", "high": "High", "low": "Low",
            "volume": "Volume", "turnover": "Turnover", "amount": "Amount",
        }
    ).copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.loc[frame["date"].notna()].sort_values("date")
    frame = frame.drop_duplicates(subset="date", keep="last").set_index("date")
    numeric = ["Open", "High", "Low", "Close", "Volume", "Turnover", "Amount"]
    for column in numeric:
        if column not in frame.columns:
            frame[column] = float("nan")
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame.index.name = "日期"
    return frame[numeric]


def get_etf_daily_qfq(symbol: str, start=None, end=None) -> pd.DataFrame:
    """获取 ETF 前复权日线（腾讯 stock_zh_a_hist_tx，adjust='qfq'）。

    腾讯接口直接返回已复权的 OHLC；成交量、成交额按数据源原值返回，
    不得再次按复权因子调整。字段契约与 get_etf_daily 保持一致。
    个别长期分红 ETF 的 QFQ 历史价格可能为负，此时改用 HFQ 序列并按最新
    价格锚定到当前口径，得到等价的正值 QFQ 展示序列，不改变涨跌幅口径。
    """
    code = normalize_symbol(symbol)
    start_date = _to_akshare_date(start or "19900101")
    end_date = _to_akshare_date(end or "20500101")
    frame = _fetch_tx_adjusted(code, "qfq", start_date, end_date)

    price_columns = ["Open", "High", "Low", "Close"]
    if (frame[price_columns] <= 0).any().any():
        hfq = _fetch_tx_adjusted(code, "hfq", start_date, end_date)
        anchor = frame["Close"].dropna().iloc[-1]
        hfq_anchor = hfq["Close"].reindex(frame.index).dropna().iloc[-1]
        if not np.isfinite(anchor) or not np.isfinite(hfq_anchor) or anchor <= 0 or hfq_anchor <= 0:
            raise ValueError(f"{code} 的复权序列无法锚定到当前价格")
        scale = anchor / hfq_anchor
        aligned = hfq.reindex(frame.index)
        for column in price_columns:
            frame[column] = aligned[column] * scale
    return frame


def get_index_etfs_daily(symbols, start=None, end=None) -> pd.DataFrame:
    """
    批量获取多个指数的收盘价，返回宽表（列为指数代码）。

    单个代码失败时跳过并打印提示，不影响其他代码。
    """
    frames = {}
    for symbol in symbols:
        try:
            frames[normalize_symbol(symbol)] = get_index_daily(
                symbol, start=start, end=end
            )["Close"]
        except Exception as exc:
            print(f"⚠️ {symbol} 获取失败：{exc}")

    if not frames:
        return pd.DataFrame()

    return pd.DataFrame(frames).sort_index()
