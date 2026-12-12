import json
from datetime import datetime, timedelta

import pandas as pd

import ezquant.industry_valuation as industry_valuation
from ezquant.industry_valuation import (
    INDUSTRY_CODE_MAP,
    INDUSTRY_INDEX_POOL,
    _extract_industry_indices,
    get_industry_history,
    get_industry_summary,
)


def _synthetic_indices():
    indices = []
    for index, name in enumerate(INDUSTRY_INDEX_POOL):
        meta = INDUSTRY_INDEX_POOL[name]
        indices.append(
            {
                "code": meta["code"],
                "name": name,
                "category": "industry",
                "pe_ttm": {
                    "median": 20.0 + index,
                    "mcw": 15.0 + index,
                },
                "pb": {
                    "median": 2.0 + index / 10,
                    "mcw": 1.5 + index / 10,
                },
                "pe_percentile_lxr": {
                    "median": {"3y": 10.0, "5y": 20.0, "10y": 30.0},
                    "mcw": {"3y": 40.0, "5y": 50.0, "10y": 60.0},
                },
                "pb_percentile_lxr": {
                    "median": {"3y": 11.0, "5y": 21.0, "10y": 31.0},
                    "mcw": {"3y": 41.0, "5y": 51.0, "10y": 61.0},
                },
                "percentile_coverage": {
                    "start_date": "2011-08-02",
                    "years": 15.35,
                },
            }
        )
    return indices


def _synthetic_snapshot(metric_values):
    calendar = ["2014-01-02", "2016-01-04", "2025-01-02"]
    histories = {}
    for code in INDUSTRY_CODE_MAP:
        histories[code] = {
            "d": [0, 1, 2],
            "v": [
                metric_values,
                [value / 10 for value in metric_values],
            ],
        }
    return {
        "api": {
            "calendar": calendar,
            "index_history": histories,
            "data_as_of": "2025-01-02",
        },
        "indices": _synthetic_indices(),
    }


def test_extract_industry_indices_from_next_flight():
    indices = _synthetic_indices()
    flight = (
        '17:["$","div",null,{"title":"行业指数估值图","indices":'
        + json.dumps(indices, ensure_ascii=False)
        + "}]"
    )
    encoded = json.dumps(flight, ensure_ascii=False)
    html = f"<script>self.__next_f.push([1,{encoded}])</script>"

    result = _extract_industry_indices(html)

    assert len(result) == 13
    assert [item["name"] for item in result] == list(INDUSTRY_INDEX_POOL)


def test_industry_history_supports_ten_year_window():
    snapshot = _synthetic_snapshot([12.0, 18.0, 24.0])

    full = get_industry_history("000991", "PE", data=snapshot)
    ten_year = get_industry_history(
        "全指医药",
        "PE",
        years=10,
        data=snapshot,
    )

    assert len(full) == 3
    assert ten_year["date"].min() == pd.Timestamp("2016-01-04")
    assert ten_year["value"].tolist() == [18.0, 24.0]
    assert ten_year["p50"].iloc[0] == 21.0


def test_industry_summary_market_cap_caliber():
    snapshot = _synthetic_snapshot([12.0, 18.0, 24.0])

    summary = get_industry_summary(snapshot, caliber="mcw")
    first = summary.iloc[0]

    assert summary["name"].tolist() == list(INDUSTRY_INDEX_POOL)
    assert first["PE"] == 15.0
    assert first["PB"] == 1.5
    assert first["PE_percentile_3y"] == 40.0
    assert first["PB_percentile_10y"] == 61.0
    assert first["valuation_date"] == "2025-01-02"


def test_fresh_local_cache_skips_network(monkeypatch):
    cached = {
        "fetched_at": datetime.now().astimezone().isoformat(),
        "api": {"data_as_of": "2026-12-07"},
        "indices": [{"code": meta["code"]} for meta in INDUSTRY_INDEX_POOL.values()],
    }
    monkeypatch.setattr(industry_valuation, "_read_cache", lambda: cached)
    monkeypatch.setattr(
        industry_valuation,
        "_fetch_snapshot",
        lambda timeout: (_ for _ in ()).throw(AssertionError("不应联网")),
    )

    result = industry_valuation.get_industry_valuation_data()

    assert result["cache_hit"] is True
    assert result["indices"] == cached["indices"]


def test_stale_cache_is_used_when_refresh_fails(monkeypatch):
    cached = {
        "fetched_at": (
            datetime.now().astimezone() - timedelta(days=2)
        ).isoformat(),
        "api": {"data_as_of": "2026-12-04"},
        "indices": [{"code": meta["code"]} for meta in INDUSTRY_INDEX_POOL.values()],
    }
    monkeypatch.setattr(industry_valuation, "_read_cache", lambda: cached)
    monkeypatch.setattr(
        industry_valuation,
        "_fetch_snapshot",
        lambda timeout: (_ for _ in ()).throw(RuntimeError("网络不可用")),
    )

    result = industry_valuation.get_industry_valuation_data()

    assert result["cache_hit"] is True
    assert result["api"]["data_as_of"] == "2026-12-04"
