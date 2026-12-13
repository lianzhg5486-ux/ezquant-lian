"""
技术分析：指标计算与形态信号
============================
与 `ezquant`（基本面、资金面）并列的独立模块，专门存放技术分析相关程序。

依赖约定：
    只依赖 pandas / numpy 计算指标；
    行情来源有二：
      - tech_analysis.index_data（腾讯源，指数专用，本包内自带）
      - ezquant.data.get_etf / get_etfs（ETF，来自 ezquant）

用法：
    from tech_analysis import get_index_daily, tech_signals, latest_snapshot

    df = get_index_daily("sh000300", start="2023-01-01")
    print(latest_snapshot(df))
"""

from tech_analysis.indicators import (
    atr,
    bollinger,
    ema,
    macd,
    rsi,
    sma,
    true_range,
)
from tech_analysis.index_data import (
    BROAD_INDEX_POOL,
    DEFAULT_INDEX_POOL,
    INDEX_COLUMNS,
    INDUSTRY_INDEX_POOL,
    UNAVAILABLE_SYMBOLS,
    get_index_daily,
    get_index_etfs_daily,
    normalize_symbol,
)
from tech_analysis.signals import (
    REQUIRED_COLUMNS,
    cross_signal,
    latest_snapshot,
    tech_signals,
    trend_signal,
)

__version__ = "0.1.0"

__all__ = [
    # indicators
    "sma",
    "ema",
    "macd",
    "rsi",
    "bollinger",
    "true_range",
    "atr",
    # index data
    "get_index_daily",
    "get_index_etfs_daily",
    "normalize_symbol",
    "INDEX_COLUMNS",
    "BROAD_INDEX_POOL",
    "INDUSTRY_INDEX_POOL",
    "DEFAULT_INDEX_POOL",
    "UNAVAILABLE_SYMBOLS",
    # signals
    "tech_signals",
    "latest_snapshot",
    "cross_signal",
    "trend_signal",
    "REQUIRED_COLUMNS",
    "__version__",
]
