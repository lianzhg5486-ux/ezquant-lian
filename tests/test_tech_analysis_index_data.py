import pandas as pd
import pytest

from tech_analysis.index_data import (
    BROAD_INDEX_POOL,
    DEFAULT_INDEX_POOL,
    INDEX_COLUMNS,
    INDUSTRY_INDEX_POOL,
    UNAVAILABLE_SYMBOLS,
    get_index_daily,
    normalize_symbol,
)


@pytest.mark.parametrize(
    "symbol,expected",
    [
        ("sh000300", "sh000300"),
        ("SZ399006", "sz399006"),
        ("  sh000905  ", "sh000905"),
    ],
)
def test_normalize_symbol_accepts_prefixed_codes(symbol, expected):
    assert normalize_symbol(symbol) == expected


@pytest.mark.parametrize(
    "symbol",
    ["000300", "399006", "sh00030", "sh0003000", "abc", "shabcdef", ""],
)
def test_normalize_symbol_rejects_invalid_codes(symbol):
    with pytest.raises(ValueError):
        normalize_symbol(symbol)


def test_normalize_symbol_rejects_non_string():
    with pytest.raises(TypeError):
        normalize_symbol(300)


def test_default_pool_symbols_are_valid():
    assert DEFAULT_INDEX_POOL
    for name, symbol in DEFAULT_INDEX_POOL.items():
        assert normalize_symbol(symbol) == symbol, name


def test_broad_pool_matches_dashboard_eight_indices():
    """宽基池必须与看板的 8 个指数分类一致。"""
    assert list(BROAD_INDEX_POOL) == [
        "沪深300",
        "中证A500",
        "创业板指",
        "创业板50",
        "科创50",
        "上证50",
        "中证500",
        "中证1000",
    ]
    assert len(BROAD_INDEX_POOL) == 8


def test_industry_pool_matches_industry_valuation_list():
    """行业池必须是 industry_valuation 13 个指数的有序子集。"""
    from ezquant.industry_valuation import INDUSTRY_ORDER

    assert list(INDUSTRY_INDEX_POOL) == [
        name for name in INDUSTRY_ORDER if name in INDUSTRY_INDEX_POOL
    ]
    assert 0 < len(INDUSTRY_INDEX_POOL) <= len(INDUSTRY_ORDER)


def test_industry_pool_codes_match_industry_valuation():
    from ezquant.industry_valuation import INDUSTRY_INDEX_POOL as VALUATION_POOL

    for name, symbol in INDUSTRY_INDEX_POOL.items():
        assert symbol[2:] == VALUATION_POOL[name]["code"], name


def test_default_pool_is_union_of_broad_and_industry():
    assert DEFAULT_INDEX_POOL == {**BROAD_INDEX_POOL, **INDUSTRY_INDEX_POOL}
    assert len(DEFAULT_INDEX_POOL) == (
        len(BROAD_INDEX_POOL) + len(INDUSTRY_INDEX_POOL)
    )


def test_unavailable_symbols_are_documented_and_valid():
    assert UNAVAILABLE_SYMBOLS
    for symbol in UNAVAILABLE_SYMBOLS:
        assert normalize_symbol(symbol) == symbol


def test_get_index_daily_rejects_unavailable_symbol(monkeypatch):
    """已知取不到数据的代码应直接报错，不发起网络请求。"""
    import akshare as ak

    called = []
    monkeypatch.setattr(
        ak, "index_zh_daily_tx", lambda **kw: called.append(kw) or pd.DataFrame()
    )

    with pytest.raises(ValueError, match="腾讯源不支持"):
        get_index_daily("sh931139")

    assert called == []


def test_index_columns_contract():
    assert INDEX_COLUMNS == [
        "date",
        "open",
        "close",
        "high",
        "low",
        "volume",
        "turnover",
        "amount",
    ]


def _fake_akshare(monkeypatch, payload):
    """把 akshare.index_zh_daily_tx 替换成返回固定数据。"""
    import akshare as ak

    captured = {}

    def fake(symbol, start_date="", end_date=""):
        captured.update(
            symbol=symbol, start_date=start_date, end_date=end_date
        )
        return payload.copy()

    monkeypatch.setattr(ak, "index_zh_daily_tx", fake)
    return captured


def test_get_index_daily_normalizes_output(monkeypatch):
    payload = pd.DataFrame(
        {
            "date": ["2026-12-08", "2026-12-09", "2026-12-09"],
            "open": [1.0, 2.0, 2.5],
            "close": [1.1, 2.1, 2.6],
            "high": [1.2, 2.2, 2.7],
            "low": [0.9, 1.9, 2.4],
            "volume": [100, 200, 250],
            "turnover": [0.01, 0.02, 0.025],
            "amount": [1000, 2000, 2500],
        }
    )
    captured = _fake_akshare(monkeypatch, payload)

    frame = get_index_daily("sh000300", start="2026-12-01", end="2026-12-09")

    assert captured == {
        "symbol": "sh000300",
        "start_date": "20261201",
        "end_date": "20261209",
    }
    assert list(frame.columns) == [
        "Open",
        "High",
        "Low",
        "Close",
        "Volume",
        "Turnover",
        "Amount",
    ]
    assert frame.index.name == "日期"
    assert isinstance(frame.index, pd.DatetimeIndex)
    assert frame.index.is_monotonic_increasing
    # 重复日期保留最后一条
    assert len(frame) == 2
    assert frame.loc["2026-12-09", "Close"] == pytest.approx(2.6)


def test_get_index_daily_accepts_various_date_formats(monkeypatch):
    payload = pd.DataFrame(
        {
            "date": ["2026-12-09"],
            "open": [1.0],
            "close": [1.0],
            "high": [1.0],
            "low": [1.0],
            "volume": [1.0],
            "turnover": [0.01],
            "amount": [1.0],
        }
    )
    captured = _fake_akshare(monkeypatch, payload)

    get_index_daily("sh000300", start="20261201", end=pd.Timestamp("2026-12-09"))

    assert captured["start_date"] == "20261201"
    assert captured["end_date"] == "20261209"


def test_get_index_daily_empty_raises(monkeypatch):
    _fake_akshare(monkeypatch, pd.DataFrame())

    with pytest.raises(ValueError):
        get_index_daily("sh000300")


def test_get_index_daily_rejects_bare_code_before_request(monkeypatch):
    import akshare as ak

    called = []
    monkeypatch.setattr(
        ak, "index_zh_daily_tx", lambda **kw: called.append(kw) or pd.DataFrame()
    )

    with pytest.raises(ValueError):
        get_index_daily("000300")

    assert called == []
