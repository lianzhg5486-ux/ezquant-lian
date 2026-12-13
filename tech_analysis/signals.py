"""
技术信号
========
把技术指标转换成可判读的形态标签，输出为 DataFrame。

用法：
    from ezquant.data import get_etf
    from tech_analysis import tech_signals

    df = get_etf("沪深300ETF", start="2023-01-01")
    print(tech_signals(df).tail())
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from tech_analysis.indicators import atr, bollinger, macd, rsi, sma

__all__ = [
    "cross_signal",
    "trend_signal",
    "tech_signals",
    "latest_snapshot",
    "REQUIRED_COLUMNS",
]

REQUIRED_COLUMNS = ("Close",)


def _close_frame(df) -> pd.DataFrame:
    """校验行情表，返回只含所需列的副本。"""
    if not isinstance(df, pd.DataFrame):
        raise TypeError("行情必须是 pandas.DataFrame")
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"行情缺少列：{missing}")
    frame = df.copy()
    if not isinstance(frame.index, pd.DatetimeIndex):
        frame.index = pd.to_datetime(frame.index)
    return frame.sort_index()


def cross_signal(close, fast: int = 20, slow: int = 60) -> pd.Series:
    """
    均线交叉状态。

    返回：
        Series，1 表示金叉当日，-1 表示死叉当日，0 表示无交叉。
        均线未形成（NaN 阶段）记为 0。
    """
    close = pd.Series(close).astype(float)
    ma_fast = sma(close, fast)
    ma_slow = sma(close, slow)

    above = (ma_fast > ma_slow).astype(float)
    above[ma_fast.isna() | ma_slow.isna()] = np.nan
    change = above.diff()

    result = pd.Series(0, index=close.index, name="cross")
    result[change > 0] = 1
    result[change < 0] = -1
    return result


def trend_signal(close, fast: int = 20, slow: int = 60) -> pd.Series:
    """
    趋势状态。

    返回：
        Series，取值 "up"（多头排列）、"down"（空头排列）、"flat"（震荡/数据不足）。
    """
    close = pd.Series(close).astype(float)
    ma_fast = sma(close, fast)
    ma_slow = sma(close, slow)

    result = pd.Series("flat", index=close.index, name="trend", dtype=object)
    valid = ma_fast.notna() & ma_slow.notna()
    result[valid & (close > ma_fast) & (ma_fast > ma_slow)] = "up"
    result[valid & (close < ma_fast) & (ma_fast < ma_slow)] = "down"
    return result


def tech_signals(
    df: pd.DataFrame,
    ma_periods=(5, 20, 60),
    rsi_period: int = 14,
    boll_period: int = 20,
    atr_period: int = 14,
) -> pd.DataFrame:
    """
    计算完整技术指标与形态标签。

    参数：
        df: 行情 DataFrame，至少含 Close 列（get_etf 的返回值即可）
        ma_periods: 需要输出的均线周期
        rsi_period: RSI 周期
        boll_period: 布林带周期
        atr_period: ATR 周期

    返回：
        DataFrame，包含：
        - 原始行情列（若存在 Open/High/Low/Volume/Amount）
        - MA{period}、RSI{rsi_period}、MACD 的 dif/dea/macd
        - 布林带 mid/upper/lower/width/percent_b
        - ATR{atr_period}（需 High/Low 列）
        - trend：趋势状态
        - cross：金叉/死叉（以 ma_periods 首尾两个周期计算）
        - rsi_state：超买/超卖/中性
        - boll_state：上轨外/中轨上/中轨/中轨下/下轨外
        - vol_ratio：成交量 / 20 日均量
    """
    frame = _close_frame(df)
    close = frame["Close"].astype(float)

    out = frame.copy()

    ma_periods = sorted({int(p) for p in ma_periods})
    for period in ma_periods:
        out[f"MA{period}"] = sma(close, period)

    out[f"RSI{rsi_period}"] = rsi(close, rsi_period)

    macd_df = macd(close)
    out["dif"] = macd_df["dif"]
    out["dea"] = macd_df["dea"]
    out["macd"] = macd_df["macd"]

    boll = bollinger(close, boll_period)
    out["boll_mid"] = boll["mid"]
    out["boll_upper"] = boll["upper"]
    out["boll_lower"] = boll["lower"]
    out["boll_width"] = boll["width"]
    out["percent_b"] = boll["percent_b"]

    if {"High", "Low"}.issubset(frame.columns):
        out[f"ATR{atr_period}"] = atr(
            frame["High"], frame["Low"], close, atr_period
        )

    fast = ma_periods[0] if ma_periods else 5
    slow = ma_periods[-1] if len(ma_periods) > 1 else 60
    out["trend"] = trend_signal(close, fast, slow)
    out["cross"] = cross_signal(close, fast, slow)

    rsi_series = out[f"RSI{rsi_period}"]
    rsi_state = pd.Series("中性", index=out.index, name="rsi_state", dtype=object)
    rsi_state[rsi_series >= 70] = "超买"
    rsi_state[rsi_series <= 30] = "超卖"
    rsi_state[rsi_series.isna()] = "数据不足"
    out["rsi_state"] = rsi_state

    boll_state = pd.Series("中轨上", index=out.index, name="boll_state", dtype=object)
    boll_state[close > out["boll_upper"]] = "上轨外"
    boll_state[close < out["boll_lower"]] = "下轨外"
    in_band = (close >= out["boll_lower"]) & (close <= out["boll_upper"])
    boll_state[in_band & (close < out["boll_mid"])] = "中轨下"
    boll_state[out["boll_mid"].isna()] = "数据不足"
    out["boll_state"] = boll_state

    if "Volume" in frame.columns:
        avg_vol = frame["Volume"].rolling(20).mean()
        out["vol_ratio"] = frame["Volume"] / avg_vol.replace(0, np.nan)

    return out


def latest_snapshot(df: pd.DataFrame, **kwargs) -> pd.Series:
    """
    取最后一根 K 线的技术指标快照（便于打印/入库）。

    参数：
        df: 行情 DataFrame
        **kwargs: 透传给 tech_signals

    返回：
        Series，索引为指标名，值保留原始精度。
    """
    signals = tech_signals(df, **kwargs)
    if signals.empty:
        raise ValueError("行情为空，无法生成快照")
    snapshot = signals.iloc[-1].copy()
    snapshot.name = signals.index[-1]
    return snapshot
