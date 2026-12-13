"""
技术分析指标
============
纯 pandas / numpy 向量化实现，不依赖网络与 AkShare。

约定：
    输入均为 pandas.Series（DatetimeIndex 或任意递增索引均可）；
    指标序列与输入同索引，前 period-1 个值为 NaN。

用法：
    from tech_analysis import sma, ema, macd, rsi, bollinger, atr

    ma20 = sma(close, 20)
    dif, dea, hist = macd(close)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

__all__ = [
    "sma",
    "ema",
    "macd",
    "rsi",
    "bollinger",
    "true_range",
    "atr",
]


def _as_series(data, name: str) -> pd.Series:
    """校验并标准化输入序列。"""
    if not isinstance(data, pd.Series):
        data = pd.Series(data, name=name)
    if data.empty:
        raise ValueError(f"{name} 为空序列")
    return data.astype(float)


def _check_period(period: int) -> int:
    period = int(period)
    if period < 1:
        raise ValueError(f"period 必须为正整数，当前为 {period}")
    return period


def sma(close, period: int = 20) -> pd.Series:
    """简单移动平均。"""
    close = _as_series(close, "close")
    period = _check_period(period)
    result = close.rolling(period).mean()
    result.name = f"SMA{period}"
    return result


def ema(close, period: int = 20) -> pd.Series:
    """指数移动平均（adjust=False，与行情软件口径一致）。"""
    close = _as_series(close, "close")
    period = _check_period(period)
    result = close.ewm(span=period, adjust=False).mean()
    result.name = f"EMA{period}"
    return result


def macd(
    close,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> pd.DataFrame:
    """
    MACD 指标。

    返回：
        DataFrame，列依次为 dif、dea、macd（柱 = (dif - dea) * 2）。
    """
    close = _as_series(close, "close")
    fast = _check_period(fast)
    slow = _check_period(slow)
    signal = _check_period(signal)
    if fast >= slow:
        raise ValueError(f"fast({fast}) 必须小于 slow({slow})")

    dif = ema(close, fast) - ema(close, slow)
    dea = dif.ewm(span=signal, adjust=False).mean()
    hist = (dif - dea) * 2

    return pd.DataFrame(
        {"dif": dif, "dea": dea, "macd": hist},
        index=close.index,
    )


def rsi(close, period: int = 14) -> pd.Series:
    """RSI（Wilder 平滑），取值范围 0~100。"""
    close = _as_series(close, "close")
    period = _check_period(period)

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    result = 100 - 100 / (1 + rs)
    # 只涨不跌记为 100；涨跌都为 0（横盘）记为 50
    result = result.where(avg_loss != 0, 100.0)
    result = result.where(~((avg_gain == 0) & (avg_loss == 0)), 50.0)
    result.name = f"RSI{period}"
    return result


def bollinger(
    close,
    period: int = 20,
    num_std: float = 2.0,
) -> pd.DataFrame:
    """
    布林带。

    返回：
        DataFrame，列依次为 mid、upper、lower、width、percent_b。
        width    = (upper - lower) / mid
        percent_b = (close - lower) / (upper - lower)
    """
    close = _as_series(close, "close")
    period = _check_period(period)
    num_std = float(num_std)
    if num_std <= 0:
        raise ValueError(f"num_std 必须为正数，当前为 {num_std}")

    mid = close.rolling(period).mean()
    std = close.rolling(period).std(ddof=0)
    upper = mid + num_std * std
    lower = mid - num_std * std
    band = (upper - lower).replace(0, np.nan)

    return pd.DataFrame(
        {
            "mid": mid,
            "upper": upper,
            "lower": lower,
            "width": band / mid,
            "percent_b": (close - lower) / band,
        },
        index=close.index,
    )


def true_range(high, low, close) -> pd.Series:
    """真实波幅 TR = max(高-低, |高-昨收|, |低-昨收|)。"""
    high = _as_series(high, "high")
    low = _as_series(low, "low")
    close = _as_series(close, "close")

    prev_close = close.shift(1)
    result = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    result.name = "TR"
    return result


def atr(high, low, close, period: int = 14) -> pd.Series:
    """ATR（TR 的 Wilder 平滑均值）。"""
    period = _check_period(period)
    tr = true_range(high, low, close)
    result = tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    result.name = f"ATR{period}"
    return result
