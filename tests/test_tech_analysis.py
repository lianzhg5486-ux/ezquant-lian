import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

# 直接运行本文件时（python tests/test_tech_analysis.py）把项目根目录加入路径，
# 与 conftest.py 在 pytest 下的行为保持一致。
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tech_analysis import (
    atr,
    bollinger,
    cross_signal,
    ema,
    latest_snapshot,
    macd,
    rsi,
    sma,
    tech_signals,
    true_range,
    trend_signal,
)


def _prices(values, start="2024-01-01"):
    return pd.Series(
        values,
        index=pd.date_range(start, periods=len(values), freq="B"),
        dtype=float,
    )


def _ohlcv(close_values):
    close = _prices(close_values)
    return pd.DataFrame(
        {
            "Open": close.shift(1).fillna(close.iloc[0]),
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": np.linspace(1_000_000, 2_000_000, len(close)),
        },
        index=close.index,
    )


def test_sma_and_ema_match_expected_values():
    close = _prices([1, 2, 3, 4, 5])

    ma3 = sma(close, 3)
    assert ma3.iloc[:2].isna().all()
    assert ma3.iloc[2] == pytest.approx(2.0)
    assert ma3.iloc[-1] == pytest.approx(4.0)
    assert ma3.name == "SMA3"

    ema3 = ema(close, 3)
    alpha = 2 / (3 + 1)
    expected = close.iloc[0]
    for value in close.iloc[1:]:
        expected = alpha * value + (1 - alpha) * expected
    assert ema3.iloc[-1] == pytest.approx(expected)


def test_invalid_period_raises():
    close = _prices([1, 2, 3])
    with pytest.raises(ValueError):
        sma(close, 0)
    with pytest.raises(ValueError):
        macd(close, fast=26, slow=12)


def test_macd_columns_and_rising_trend_is_positive():
    close = _prices(np.arange(1, 121, dtype=float))
    result = macd(close)

    assert list(result.columns) == ["dif", "dea", "macd"]
    assert result.index.equals(close.index)
    assert result["dif"].iloc[-1] > 0
    assert result["macd"].iloc[-1] == pytest.approx(
        (result["dif"].iloc[-1] - result["dea"].iloc[-1]) * 2
    )


def test_rsi_bounds_and_edge_cases():
    rising = rsi(_prices(np.arange(1, 61, dtype=float)))
    assert rising.iloc[-1] == pytest.approx(100.0)

    falling = rsi(_prices(np.arange(60, 0, -1, dtype=float)))
    assert falling.iloc[-1] == pytest.approx(0.0)

    flat = rsi(_prices([10.0] * 40))
    assert flat.iloc[-1] == pytest.approx(50.0)

    mixed = rsi(_prices(np.sin(np.arange(80)) + 10))
    valid = mixed.dropna()
    assert not valid.empty
    assert valid.between(0, 100).all()


def test_bollinger_bands_ordering_and_percent_b():
    close = _prices(np.sin(np.arange(60)) * 5 + 100)
    boll = bollinger(close, 20)

    assert list(boll.columns) == ["mid", "upper", "lower", "width", "percent_b"]
    valid = boll.dropna()
    assert (valid["upper"] >= valid["mid"]).all()
    assert (valid["mid"] >= valid["lower"]).all()
    assert (valid["width"] > 0).all()

    last = valid.iloc[-1]
    expected_b = (close.iloc[-1] - last["lower"]) / (last["upper"] - last["lower"])
    assert last["percent_b"] == pytest.approx(expected_b)


def test_true_range_and_atr():
    close = _prices([10, 11, 12, 11])
    high = close + 1
    low = close - 1

    tr = true_range(high, low, close)
    assert tr.iloc[0] == pytest.approx(2.0)
    # 第2根：max(2, |11-10|, |10-10|) = 2
    assert tr.iloc[1] == pytest.approx(2.0)

    result = atr(high, low, close, 2)
    assert result.iloc[:1].isna().all()
    assert result.iloc[-1] > 0


def test_cross_signal_detects_golden_and_dead_cross():
    v_shape = np.concatenate([np.linspace(20, 10, 12), np.linspace(11, 30, 12)])
    cross = cross_signal(_prices(v_shape), fast=3, slow=5)

    assert set(cross.unique()) <= {-1, 0, 1}
    assert (cross == 1).sum() >= 1
    assert (cross == -1).sum() == 0

    inverted = np.concatenate([np.linspace(10, 30, 12), np.linspace(29, 10, 12)])
    cross_down = cross_signal(_prices(inverted), fast=3, slow=5)
    assert (cross_down == -1).sum() >= 1


def test_trend_signal_labels():
    up = trend_signal(_prices(np.arange(1, 90, dtype=float)), 5, 20)
    assert up.iloc[-1] == "up"

    down = trend_signal(_prices(np.arange(90, 1, -1, dtype=float)), 5, 20)
    assert down.iloc[-1] == "down"

    short = trend_signal(_prices([10.0, 11.0]), 5, 20)
    assert (short == "flat").all()


def test_tech_signals_outputs_expected_columns():
    df = _ohlcv(np.linspace(10, 30, 120) + np.sin(np.arange(120)))
    result = tech_signals(df)

    for column in (
        "MA5",
        "MA20",
        "MA60",
        "RSI14",
        "dif",
        "dea",
        "macd",
        "boll_mid",
        "boll_upper",
        "boll_lower",
        "boll_width",
        "percent_b",
        "ATR14",
        "trend",
        "cross",
        "rsi_state",
        "boll_state",
        "vol_ratio",
    ):
        assert column in result.columns

    assert result.index.equals(df.index)
    assert result["RSI14"].iloc[-1] == pytest.approx(result["RSI14"].iloc[-1])
    assert result["rsi_state"].iloc[-1] in {"超买", "超卖", "中性"}
    assert result["boll_state"].iloc[-1] in {"上轨外", "中轨上", "中轨下", "下轨外"}
    assert result["vol_ratio"].iloc[-1] > 0


def test_tech_signals_without_high_low_skips_atr():
    df = _ohlcv(np.linspace(10, 20, 60))[["Close", "Volume"]]
    result = tech_signals(df)

    assert "ATR14" not in result.columns
    assert "vol_ratio" in result.columns


def test_tech_signals_requires_close_column():
    with pytest.raises(ValueError):
        tech_signals(pd.DataFrame({"Price": [1.0, 2.0]}))
    with pytest.raises(TypeError):
        tech_signals([1.0, 2.0])


def test_latest_snapshot_returns_last_row():
    df = _ohlcv(np.linspace(10, 20, 80))
    snapshot = latest_snapshot(df)

    assert snapshot.name == df.index[-1]
    assert snapshot["Close"] == pytest.approx(df["Close"].iloc[-1])


if __name__ == "__main__":
    # 支持直接运行：python tests/test_tech_analysis.py
    raise SystemExit(pytest.main([__file__, "-v"]))
