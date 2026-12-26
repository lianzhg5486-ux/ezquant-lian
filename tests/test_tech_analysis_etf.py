"""ETF 技术分析缓存扩充测试。"""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tech_analysis import generate_data as generate_data_module
from tech_analysis.generate_data import ETF_ALL_POOL
from tech_analysis.index_data import (
    ETF_TECH_POOL,
    get_etf_daily,
    get_etf_daily_qfq,
)


def test_etf_tech_pool_has_required_symbols():
    assert ETF_TECH_POOL == {
        "黄金ETF": "sz159934",
        "纳指100ETF": "sh513100",
        "沪深300ETF": "sh510300",
        "创业板ETF": "sz159915",
    }


def test_get_etf_daily_reuses_sina_and_keeps_column_contract(monkeypatch):
    dates = pd.bdate_range("2024-01-01", periods=3)
    source = pd.DataFrame(
        {
            "Open": [10.0, 11.0, 12.0],
            "High": [11.0, 12.0, 13.0],
            "Low": [9.0, 10.0, 11.0],
            "Close": [10.5, 11.5, 12.5],
            "Volume": [100.0, 110.0, 120.0],
            "Amount": [1000.0, 1100.0, 1200.0],
        },
        index=dates,
    )
    calls = []

    def fake_get_etf(name_or_ticker, start=None, end=None):
        calls.append((name_or_ticker, start, end))
        return source

    monkeypatch.setattr("ezquant.data.get_etf", fake_get_etf)
    frame = get_etf_daily("sz159934", start="2024-01-01", end="2024-01-03")

    assert calls == [("159934", "2024-01-01", "2024-01-03")]
    assert list(frame.columns) == [
        "Open", "High", "Low", "Close", "Volume", "Turnover", "Amount"
    ]
    assert frame["Turnover"].isna().all()
    assert frame.index.is_monotonic_increasing


def test_all_etf_pool_covers_project_universe():
    assert len(ETF_ALL_POOL) == 64
    for symbol in ("sh513100", "sz159934", "sh510300", "sz159915", "sh512880", "sh511010"):
        assert symbol in ETF_ALL_POOL.values()


def test_get_etf_daily_keeps_raw_prices(monkeypatch):
    dates = pd.to_datetime(["2022-01-12", "2022-01-14"])
    source = pd.DataFrame(
        {
            "Open": [5.160, 1.010],
            "High": [5.197, 1.016],
            "Low": [5.160, 1.007],
            "Close": [5.192, 1.015],
            "Volume": [21891900.0, 125644069.0],
            "Amount": [113410233.0, 126977793.0],
        },
        index=dates,
    )
    monkeypatch.setattr("ezquant.data.get_etf", lambda *a, **k: source)

    frame = get_etf_daily("sh513100", start="2022-01-12", end="2022-01-14")

    assert frame.loc[pd.Timestamp("2022-01-12"), "Close"] == pytest.approx(5.192)
    assert frame.loc[pd.Timestamp("2022-01-12"), "Volume"] == pytest.approx(21891900)
    assert frame.loc[pd.Timestamp("2022-01-14"), "Close"] == pytest.approx(1.015)


def test_get_etf_daily_qfq_uses_tencent_adjust(monkeypatch):
    dates = pd.to_datetime(["2022-01-12", "2022-01-14"])
    source = pd.DataFrame(
        {
            "date": dates,
            "open": [1.032, 1.010],
            "close": [1.038, 1.015],
            "high": [1.039, 1.016],
            "low": [1.032, 1.007],
            "volume": [21891900.0, 125644069.0],
            "turnover": [0.0, 0.0],
            "amount": [113410233.0, 126977793.0],
        }
    )
    calls = []

    def fake_hist_tx(symbol, start_date, end_date, adjust):
        calls.append((symbol, start_date, end_date, adjust))
        return source

    monkeypatch.setattr("akshare.stock_zh_a_hist_tx", fake_hist_tx)
    frame = get_etf_daily_qfq("sh513100", start="2022-01-12", end="2022-01-14")

    assert calls == [("sh513100", "20220112", "20220114", "qfq")]
    assert frame.loc[pd.Timestamp("2022-01-12"), "Close"] == pytest.approx(1.038)
    assert frame.loc[pd.Timestamp("2022-01-12"), "Volume"] == pytest.approx(21891900)
    assert frame.loc[pd.Timestamp("2022-01-12"), "Amount"] == pytest.approx(113410233)
    assert frame.loc[pd.Timestamp("2022-01-14"), "Close"] == pytest.approx(1.015)


def test_get_etf_daily_qfq_rebases_negative_qfq(monkeypatch):
    dates = pd.to_datetime(["2005-08-15", "2005-08-16"])
    qfq = pd.DataFrame(
        {
            "date": dates,
            "open": [-0.007, 1.010],
            "close": [-0.005, 1.015],
            "high": [-0.006, 1.016],
            "low": [-0.011, 1.007],
            "volume": [100.0, 110.0],
            "turnover": [0.0, 0.0],
            "amount": [1000.0, 1100.0],
        }
    )
    hfq = pd.DataFrame(
        {
            "date": dates,
            "open": [0.997, 1.010],
            "close": [1.000, 1.015],
            "high": [1.002, 1.016],
            "low": [0.992, 1.007],
            "volume": [100.0, 110.0],
            "turnover": [0.0, 0.0],
            "amount": [1000.0, 1100.0],
        }
    )

    def fake_hist_tx(symbol, start_date, end_date, adjust):
        return qfq if adjust == "qfq" else hfq

    monkeypatch.setattr("akshare.stock_zh_a_hist_tx", fake_hist_tx)
    frame = get_etf_daily_qfq("sh510050", start="20050815", end="20050816")

    assert (frame[["Open", "High", "Low", "Close"]] > 0).all().all()
    assert frame.loc[pd.Timestamp("2005-08-15"), "Close"] == pytest.approx(1.0)
    assert frame.loc[pd.Timestamp("2005-08-16"), "Close"] == pytest.approx(1.015)
    assert frame.loc[pd.Timestamp("2005-08-15"), "Volume"] == pytest.approx(100.0)


def test_generate_etf_data_uses_existing_cache_writer(tmp_path, monkeypatch):
    dates = pd.bdate_range("2024-01-01", periods=60)
    close = pd.Series(np.linspace(10, 20, len(dates)), index=dates)

    def fake_get_etf_daily(symbol, start=None, end=None):
        return pd.DataFrame(
            {
                "Open": close,
                "High": close + 0.5,
                "Low": close - 0.5,
                "Close": close,
                "Volume": 1000.0,
                "Turnover": np.nan,
                "Amount": close * 1000.0,
            },
            index=dates,
        )

    monkeypatch.setattr(generate_data_module, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(generate_data_module, "get_etf_daily", fake_get_etf_daily)
    generate_data_module.generate_etf_data(today=date(2024, 1, 31))

    written = sorted(path.name for path in tmp_path.glob("*.csv"))
    assert written == ["sh510300.csv", "sh513100.csv", "sz159915.csv", "sz159934.csv"]
    cache = pd.read_csv(tmp_path / "sz159934.csv")
    assert list(cache.columns) == [
        "date", "open", "close", "high", "low", "volume", "turnover", "amount", "cci"
    ]
    assert cache["cci"].notna().any()
