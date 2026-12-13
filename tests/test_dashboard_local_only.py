"""Ensure every cache-only entry point refuses to touch the network."""

import pandas as pd
import pytest

import ezquant.industry_valuation as industry_valuation
import ezquant.jiucaishuo_live as jiucaishuo_live
import ezquant.macrodata as macrodata
import ezquant.valuation as valuation
from ezquant.index_valuation_GPT import get_index_valuation_history


def _fail(*args, **kwargs):
    raise AssertionError("local_only 模式不应联网")


def test_index_valuation_local_only_raises_without_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "ezquant.index_valuation_GPT.HISTORY_CACHE_DIR",
        tmp_path,
    )
    monkeypatch.setattr(
        "ezquant.index_valuation_GPT._request_history",
        _fail,
    )

    with pytest.raises(RuntimeError, match="本地缓存"):
        get_index_valuation_history("沪深300", metric="PE", local_only=True)


def test_index_valuation_local_only_reads_cache(monkeypatch, tmp_path):
    history = pd.DataFrame(
        {
            "name": ["沪深300"],
            "index_code": ["000300.SH"],
            "date": pd.to_datetime(["2026-12-01"]),
            "metric": ["PE"],
            "value": [13.0],
            "close": [4000.0],
        }
    )
    history.attrs["fetched_at"] = "2000-01-01T00:00:00"
    history.to_pickle(tmp_path / "000300.SH_PE.pkl")

    monkeypatch.setattr(
        "ezquant.index_valuation_GPT.HISTORY_CACHE_DIR",
        tmp_path,
    )
    monkeypatch.setattr(
        "ezquant.index_valuation_GPT._request_history",
        _fail,
    )

    result = get_index_valuation_history("沪深300", metric="PE", local_only=True)

    assert result["value"].tolist() == [13.0]


def test_industry_local_only_raises_without_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(industry_valuation, "CACHE_PATH", tmp_path / "none.json")
    monkeypatch.setattr(industry_valuation, "_fetch_snapshot", _fail)

    with pytest.raises(RuntimeError, match="本地缓存"):
        industry_valuation.get_industry_valuation_data(local_only=True)


def test_macro_local_only_raises_without_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(macrodata, "CACHE_PATH", tmp_path / "none.json")
    monkeypatch.setattr(macrodata, "fetch_target_macro_history", _fail)
    monkeypatch.setattr(macrodata, "fetch_akshare_yields", _fail)

    with pytest.raises(macrodata.MacroCacheError):
        macrodata.get_macro_yield_data(local_only=True)


def test_macro_local_only_ignores_ttl(monkeypatch, tmp_path):
    path = tmp_path / "yield.json"
    path.write_text(
        '{"fetched_at": "2000-01-01T00:00:00", '
        '"data": {"source": "cache", "treasury_10y": []}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(macrodata, "CACHE_PATH", path)
    monkeypatch.setattr(macrodata, "fetch_target_macro_history", _fail)
    monkeypatch.setattr(macrodata, "fetch_akshare_yields", _fail)

    data = macrodata.get_macro_yield_data(local_only=True)

    assert data["source"] == "cache"


def test_danjuan_local_only_raises_without_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(valuation, "CACHE_PATH", tmp_path / "none.json")
    monkeypatch.setattr(valuation, "_request_data", _fail)

    with pytest.raises(valuation.ValuationCacheError):
        valuation.get_all_index_valuations(local_only=True)


def test_jiucaishuo_local_only_raises_without_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(
        jiucaishuo_live,
        "VALUATION_CACHE_PATH",
        tmp_path / "none.json",
    )
    monkeypatch.setattr(jiucaishuo_live, "_request_json", _fail)

    with pytest.raises(jiucaishuo_live.JiucaishuoCacheError):
        jiucaishuo_live.get_jiucaishuo_index_valuations(
            ["000300.SH"],
            local_only=True,
        )
