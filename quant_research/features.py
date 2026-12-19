"""创业板指数 X 特征与 Y 标签计算。

所有 X 仅使用 t 日及之前的数据；Y 使用 t 日之后真实收盘价。
信号在 t 日收盘后生成，实际可执行成交价另用 t+1 日开盘价计算诊断收益。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from quant_research.config import (
    CACHE_FILE,
    EXEC_RETURNS,
    HORIZONS,
    REQUIRED_COLUMNS,
    TRADING_DAYS,
)


def load_price_frame(path: Path = CACHE_FILE) -> pd.DataFrame:
    """只读加载本地行情 CSV，返回日期索引的数值表。"""
    path = Path(path)
    frame = pd.read_csv(path)
    missing = [c for c in REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        raise ValueError(f"缓存缺少必需字段：{missing}")

    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    if frame["date"].isna().any():
        raise ValueError("缓存存在无效日期")
    frame = frame.set_index("date").sort_index()
    if frame.index.has_duplicates:
        raise ValueError("缓存存在重复日期")

    for column in ("open", "high", "low", "close", "volume", "amount", "turnover"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    for column in ("open", "high", "low", "close", "volume", "amount"):
        if not np.isfinite(frame[column]).all() or (frame[column] <= 0).any():
            raise ValueError(f"缓存字段 {column} 存在缺失、非有限或非正值")
    return frame


def rolling_regression(close: pd.Series, window: int) -> tuple[pd.Series, pd.Series, pd.Series]:
    """滚动对数价格线性回归，返回 slope、R²、score=slope×R²×252。"""
    raw = close.to_numpy(dtype=float)
    log_values = np.full(len(raw), np.nan)
    valid = np.isfinite(raw) & (raw > 0)
    log_values[valid] = np.log(raw[valid])

    slope = np.full(len(raw), np.nan)
    r2 = np.full(len(raw), np.nan)
    score = np.full(len(raw), np.nan)
    if len(raw) < window:
        return (
            pd.Series(slope, index=close.index, name="slope"),
            pd.Series(r2, index=close.index, name="r2"),
            pd.Series(score, index=close.index, name="score"),
        )

    values = sliding_window_view(log_values, window)
    usable = np.isfinite(values).all(axis=1)
    x = np.arange(window, dtype=float)
    x_centered = x - x.mean()
    denominator = float((x_centered ** 2).sum())

    slopes = np.full(len(values), np.nan)
    r2s = np.full(len(values), np.nan)
    if usable.any():
        y = values[usable]
        y_mean = y.mean(axis=1, keepdims=True)
        slopes[usable] = ((y - y_mean) * x_centered).sum(axis=1) / denominator
        predicted = y_mean + slopes[usable][:, None] * x_centered
        ss_res = ((y - predicted) ** 2).sum(axis=1)
        ss_tot = ((y - y_mean) ** 2).sum(axis=1)
        r2s[usable] = np.where(ss_tot > 0, 1 - ss_res / ss_tot, 0.0)

    slope[window - 1:] = slopes
    r2[window - 1:] = r2s
    score[window - 1:] = slopes * r2s * TRADING_DAYS
    return (
        pd.Series(slope, index=close.index, name="slope"),
        pd.Series(r2, index=close.index, name="r2"),
        pd.Series(score, index=close.index, name="score"),
    )


def build_panel(path: Path = CACHE_FILE) -> pd.DataFrame:
    """计算全部 X、Y 与诊断列；不删除原始样本，仅将不可用值置 NaN。"""
    frame = load_price_frame(path)
    close, open_, amount = frame["close"], frame["open"], frame["amount"]

    panel = pd.DataFrame(index=frame.index)
    for window, score_col, slope_col, r2_col in (
        (25, "X1", "mom25_slope", "mom25_r2"),
        (60, "X2", "mom60_slope", "mom60_r2"),
    ):
        slope, r2, score = rolling_regression(close, window)
        panel[slope_col] = slope
        panel[r2_col] = r2
        panel[score_col] = score

    daily_return = close.pct_change()
    panel["X3"] = close / close.shift(5) - 1
    panel["X4"] = close / close.shift(20) - 1
    panel["X5"] = daily_return.rolling(20).std() * np.sqrt(TRADING_DAYS)
    panel["X6"] = close / close.rolling(20).mean() - 1
    panel["X7"] = close / close.rolling(60).mean() - 1
    panel["X8"] = amount / amount.rolling(60).mean() - 1

    for target, horizon in HORIZONS.items():
        panel[target] = close.shift(-horizon) / close - 1
        panel[f"ExecRet{horizon}"] = close.shift(-horizon) / open_.shift(-1) - 1

    panel["close"] = close
    panel["open"] = open_
    panel["amount"] = amount
    return panel.replace([np.inf, -np.inf], np.nan)
