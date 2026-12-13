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

import pandas as pd

__all__ = [
    "get_index_daily",
    "get_index_etfs_daily",
    "normalize_symbol",
    "INDEX_COLUMNS",
    "BROAD_INDEX_POOL",
    "INDUSTRY_INDEX_POOL",
    "DEFAULT_INDEX_POOL",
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
