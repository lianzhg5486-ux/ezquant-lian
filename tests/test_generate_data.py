from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from tech_analysis import generate_data as generate_data_module


def test_cache_directory_is_under_output():
    project_root = Path(__file__).resolve().parents[1]
    assert generate_data_module.OUTPUT_DIR == (
        project_root / "output" / "index_data_tech_analysis"
    )


def _market_data(days):
    index = pd.DatetimeIndex(days)
    return pd.DataFrame(
        {
            "Open": [1.0] * len(index),
            "Close": [2.0] * len(index),
            "High": [3.0] * len(index),
            "Low": [0.5] * len(index),
            "Volume": [100.0] * len(index),
            "Turnover": [0.0125] * len(index),
            "Amount": [200.0] * len(index),
        },
        index=index,
    )


def test_incremental_update_fills_internal_and_trailing_gaps(tmp_path, monkeypatch):
    pool = {"Index A": "sh000001", "Index B": "sz399001"}
    monkeypatch.setattr(generate_data_module, "DEFAULT_INDEX_POOL", pool)
    monkeypatch.setattr(generate_data_module, "OUTPUT_DIR", tmp_path)

    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-04"],
            "open": [1.0, 1.0],
            "close": [2.0, 2.0],
            "high": [3.0, 3.0],
            "low": [0.5, 0.5],
            "volume": [100.0, 100.0],
            "turnover": [0.0125, 0.0125],
            "amount": [200.0, 200.0],
        }
    ).to_csv(tmp_path / "sh000001.csv", index=False)
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-04"],
            "open": [1.0, 1.0, 1.0],
            "close": [2.0, 2.0, 2.0],
            "high": [3.0, 3.0, 3.0],
            "low": [0.5, 0.5, 0.5],
            "volume": [100.0, 100.0, 100.0],
            "turnover": [0.0125, 0.0125, 0.0125],
            "amount": [200.0, 200.0, 200.0],
        }
    ).to_csv(tmp_path / "sz399001.csv", index=False)

    calls = []

    def fake_get_index_daily(symbol, start=None, end=None):
        calls.append((symbol, start, end))
        return _market_data([start])

    monkeypatch.setattr(generate_data_module, "get_index_daily", fake_get_index_daily)
    generate_data_module.generate_data(today=date(2024, 1, 5))

    assert calls == [
        ("sh000001", date(2024, 1, 3), date(2024, 1, 3)),
        ("sh000001", date(2024, 1, 5), date(2024, 1, 5)),
        ("sz399001", date(2024, 1, 5), date(2024, 1, 5)),
    ]

    cache = pd.read_csv(tmp_path / "sh000001.csv")
    assert cache["date"].tolist() == [
        "2024-01-02",
        "2024-01-03",
        "2024-01-04",
        "2024-01-05",
    ]
    assert cache["turnover"].dtype == "float64"
    assert cache["cci"].dtype == "float64"
    assert cache.columns.tolist() == [
        "date",
        "open",
        "close",
        "high",
        "low",
        "volume",
        "turnover",
        "amount",
        "cci",
    ]


def test_first_run_creates_one_full_history_file_per_index(tmp_path, monkeypatch):
    pool = {"Index A": "sh000001", "Index B": "sz399001"}
    monkeypatch.setattr(generate_data_module, "DEFAULT_INDEX_POOL", pool)
    monkeypatch.setattr(generate_data_module, "OUTPUT_DIR", tmp_path)
    calls = []

    def fake_get_index_daily(symbol, start=None, end=None):
        calls.append((symbol, start, end))
        return _market_data(["2024-01-02", "2024-01-03"])

    monkeypatch.setattr(generate_data_module, "get_index_daily", fake_get_index_daily)
    generate_data_module.generate_data(today=date(2024, 1, 3))

    assert calls == [
        ("sh000001", None, None),
        ("sz399001", None, None),
    ]
    assert sorted(path.name for path in tmp_path.glob("*.csv")) == [
        "sh000001.csv",
        "sz399001.csv",
    ]


def test_cache_writer_calculates_60_day_cci(tmp_path):
    dates = pd.date_range("2024-01-01", periods=60, freq="B")
    close = pd.Series(range(1, 61), index=dates, dtype="float64")
    market_data = pd.DataFrame(
        {
            "Open": close,
            "Close": close,
            "High": close + 1,
            "Low": close - 1,
            "Volume": 100.0,
            "Turnover": 0.01,
            "Amount": 200.0,
        },
        index=dates,
    )
    cache = generate_data_module._as_cache_frame(market_data)
    path = tmp_path / "sh000001.csv"

    generate_data_module._write_cache(path, cache)

    written = pd.read_csv(path)
    assert written.columns.tolist()[-1] == "cci"
    assert written["cci"].dtype == "float64"
    assert written["cci"].iloc[:-1].isna().all()
    assert written["cci"].iloc[-1] == pytest.approx(131.1111111111)


def test_existing_cache_is_upgraded_with_cci_without_refetch(tmp_path, monkeypatch):
    pool = {"Index A": "sh000001"}
    monkeypatch.setattr(generate_data_module, "DEFAULT_INDEX_POOL", pool)
    monkeypatch.setattr(generate_data_module, "OUTPUT_DIR", tmp_path)
    dates = pd.date_range("2024-01-01", periods=60, freq="B")
    close = pd.Series(range(1, 61), index=dates, dtype="float64")
    market_data = pd.DataFrame(
        {
            "Open": close,
            "Close": close,
            "High": close + 1,
            "Low": close - 1,
            "Volume": 100.0,
            "Turnover": 0.01,
            "Amount": 200.0,
        },
        index=dates,
    )
    path = tmp_path / "sh000001.csv"
    generate_data_module._as_cache_frame(market_data).to_csv(path, index=False)

    def unexpected_fetch(*args, **kwargs):
        raise AssertionError("unexpected fetch")

    monkeypatch.setattr(generate_data_module, "get_index_daily", unexpected_fetch)

    generate_data_module.generate_data(today=dates[-1].date())

    upgraded = pd.read_csv(path)
    assert upgraded.columns.tolist()[-1] == "cci"
    assert upgraded["cci"].iloc[-1] == pytest.approx(131.1111111111)


def test_bounded_update_only_checks_window_and_preserves_history(tmp_path, monkeypatch):
    """有界更新只检查/获取区间内日期，区间外历史缓存原样保留。"""
    pool = {"Index A": "sh000001", "Index B": "sz399001"}
    monkeypatch.setattr(generate_data_module, "DEFAULT_INDEX_POOL", pool)
    monkeypatch.setattr(generate_data_module, "OUTPUT_DIR", tmp_path)

    # A 缓存中已有 2020 年历史与 2024-01-02、2024-01-04；B 提供 2024-01-03 作为已知交易日。
    # 2020 年存在历史缺口（known_dates 也含 2020 年日期），但有界更新不应重复检查这些历史日期。
    history = pd.DataFrame(
        {
            "date": ["2020-01-02", "2020-01-03", "2024-01-02", "2024-01-04"],
            "open": [1.0] * 4,
            "close": [2.0] * 4,
            "high": [3.0] * 4,
            "low": [0.5] * 4,
            "volume": [100.0] * 4,
            "turnover": [0.0125] * 4,
            "amount": [200.0] * 4,
            "cci": [float("nan")] * 4,
        }
    )
    path = tmp_path / "sh000001.csv"
    history.to_csv(path, index=False)
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
            "open": [1.0] * 4,
            "close": [2.0] * 4,
            "high": [3.0] * 4,
            "low": [0.5] * 4,
            "volume": [100.0] * 4,
            "turnover": [0.0125] * 4,
            "amount": [200.0] * 4,
            "cci": [float("nan")] * 4,
        }
    ).to_csv(tmp_path / "sz399001.csv", index=False)

    calls = []

    def fake_get_index_daily(symbol, start=None, end=None):
        calls.append((symbol, start, end))
        return _market_data([start])

    monkeypatch.setattr(generate_data_module, "get_index_daily", fake_get_index_daily)

    generate_data_module.generate_data(
        today=date(2024, 1, 5),
        start_date=date(2024, 1, 3),
        end_date=date(2024, 1, 5),
    )

    # 只请求窗口内的 2024-01-03 与 2024-01-05，绝不触碰 2020 年历史缺口
    assert calls == [
        ("sh000001", date(2024, 1, 3), date(2024, 1, 3)),
        ("sh000001", date(2024, 1, 5), date(2024, 1, 5)),
    ]

    cache = pd.read_csv(path)
    assert cache["date"].tolist() == [
        "2020-01-02",
        "2020-01-03",
        "2024-01-02",
        "2024-01-03",
        "2024-01-04",
        "2024-01-05",
    ]
    # 区间外历史数值保持不变
    assert cache.loc[cache["date"] == "2020-01-02", "close"].iloc[0] == 2.0


def test_bounded_update_no_historical_missing_logs(tmp_path, monkeypatch, capsys):
    """跨标的已知历史日期很多、但当前标的有多年缺口时，有界更新不重复打印历史缺失日志。"""
    pool = {"Index A": "sh000001", "Index B": "sz399001"}
    monkeypatch.setattr(generate_data_module, "DEFAULT_INDEX_POOL", pool)
    monkeypatch.setattr(generate_data_module, "OUTPUT_DIR", tmp_path)

    # B 有 2015 年数据，A 从 2024 才开始；A 的 2015 年日期都在 known_dates 中
    base = {
        "open": [1.0],
        "close": [2.0],
        "high": [3.0],
        "low": [0.5],
        "volume": [100.0],
        "turnover": [0.0125],
        "amount": [200.0],
        "cci": [float("nan")],
    }
    pd.DataFrame({"date": ["2024-01-02"], **base}).to_csv(tmp_path / "sh000001.csv", index=False)
    pd.DataFrame({"date": ["2015-01-05", "2015-01-06", "2024-01-02"], **{k: v * 3 for k, v in base.items()}}).to_csv(
        tmp_path / "sz399001.csv", index=False
    )

    def fake_get_index_daily(symbol, start=None, end=None):
        raise AssertionError(f"不应请求任何数据：{symbol} {start} {end}")

    monkeypatch.setattr(generate_data_module, "get_index_daily", fake_get_index_daily)

    generate_data_module.generate_data(
        today=date(2024, 1, 2),
        start_date=date(2024, 1, 2),
        end_date=date(2024, 1, 2),
    )

    output = capsys.readouterr().out
    assert "当日无行情数据" not in output


def test_default_recent_window_is_20_days():
    today = date(2026, 12, 23)
    start, end = generate_data_module._resolve_date_window(None, None, today)
    assert end == today
    assert (end - start).days == generate_data_module.DEFAULT_RECENT_DAYS - 1
