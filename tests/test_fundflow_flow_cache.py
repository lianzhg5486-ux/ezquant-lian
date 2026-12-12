import pandas as pd

from ezquant.fundflow import _update_flow_cache


def _frame(dates, shares, navs):
    return pd.DataFrame(
        {"Share": shares, "NAV": navs},
        index=pd.to_datetime(dates),
    )


def test_appends_new_trading_day_to_existing_cache(tmp_path):
    first = _frame(
        ["2026-12-03", "2026-12-04"],
        [100.0, 110.0],
        [4.0, 4.1],
    )
    _update_flow_cache("510300", first, cache_dir=tmp_path)

    second = _frame(
        ["2026-12-03", "2026-12-04", "2026-12-07"],
        [100.0, 110.0, 120.0],
        [4.0, 4.1, 4.2],
    )
    result = _update_flow_cache("510300", second, cache_dir=tmp_path)

    assert list(result.index) == ["2026-12-03", "2026-12-04", "2026-12-07"]
    assert result.loc["2026-12-07", "Share"] == 120.0
    assert result.loc["2026-12-07", "Flow"] == (
        (120.0 - 110.0) * 4.2 / 1e8
    )


def test_missing_nav_keeps_flow_nan_not_zero(tmp_path):
    """净值缺失的日期，资金流必须是 NaN，不能算成 0。"""
    frame = _frame(
        ["2026-12-03", "2026-12-04", "2026-12-07"],
        [100.0, 110.0, 120.0],
        [4.0, 0.0, 4.2],
    )

    result = _update_flow_cache("510300", frame, cache_dir=tmp_path)

    assert pd.isna(result.loc["2026-12-04", "NAV"])
    assert pd.isna(result.loc["2026-12-04", "Flow"])
    assert not (result["Flow"] == 0).any()


def test_stale_zero_flow_with_missing_inputs_is_repaired(tmp_path):
    """旧缓存里残留的 0 资金流，在输入缺失时必须改回 NaN。"""
    path = tmp_path / "etf_daily" / "510300.pkl"
    path.parent.mkdir(parents=True, exist_ok=True)

    cached = pd.DataFrame(
        {
            "Share": [100.0, float("nan")],
            "NAV": [4.0, float("nan")],
            "Flow": [float("nan"), 0.0],
        },
        index=pd.to_datetime(["2026-12-03", "2026-12-04"]),
    )
    cached.attrs["flow_cache_version"] = 2
    cached.to_pickle(path)

    current = _frame(
        ["2026-12-03", "2026-12-04"],
        [100.0, float("nan")],
        [4.0, float("nan")],
    )
    result = _update_flow_cache("510300", current, cache_dir=tmp_path)

    assert pd.isna(result.loc["2026-12-04", "Flow"])

