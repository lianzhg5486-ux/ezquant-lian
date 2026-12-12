import pandas as pd

from ezquant.fundflow import get_share_sz_raw


def _monthly(rows):
    return pd.DataFrame(
        rows,
        columns=["日期", "基金代码", "基金简称", "基金份额"],
    )


def test_missing_dates_do_not_abort(tmp_path, monkeypatch):
    """接口缺日期时只保留已取到的数据，不再整体中止。

    新架构下兜底数据来自按 ETF 缓存（szse_etf/{code}.pkl），
    旧按月缓存已废弃。这里预先写入按 ETF 缓存模拟兜底场景。
    """
    import ezquant.fundflow as ff

    # 预置按 ETF 缓存：159915 在 2026-12-04 有数据，2026-12-08 缺失。
    ff._write_share_cache(
        "159915", "SZ",
        pd.Series({"2026-12-04": 1.0e10}),
        cache_dir=tmp_path,
    )

    # 接口只返回 2026-12-04（缺 2026-12-08）。
    partial = _monthly(
        [["2026-12-04", "159915", "创业板ETF", 1.0e10]]
    )

    def fake_scale_daily_szse(**_kwargs):
        return partial

    monkeypatch.setattr(
        "akshare.fund_scale_daily_szse",
        fake_scale_daily_szse,
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    result = get_share_sz_raw(
        ["2026-12-04", "2026-12-08"],
        cache_dir=tmp_path,
    )

    # 2026-12-08 缺失被丢弃，只保留 2026-12-04。
    assert list(result["日期"]) == ["2026-12-04"]
    assert result.loc[0, "基金份额"] == 1.0e10


def test_szse_rebuild_from_etf_cache(tmp_path, monkeypatch):
    """按 ETF 缓存能覆盖全部所需日期时，不请求接口。"""
    import ezquant.fundflow as ff

    ff._write_share_cache(
        "159915", "SZ",
        pd.Series({"2026-12-04": 1.0e10, "2026-12-08": 1.1e10}),
        cache_dir=tmp_path,
    )

    def boom(**_kwargs):
        raise AssertionError("缓存已覆盖，不应联网")

    monkeypatch.setattr(
        "akshare.fund_scale_daily_szse",
        boom,
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    result = get_share_sz_raw(
        ["2026-12-04", "2026-12-08"],
        cache_dir=tmp_path,
    )

    assert sorted(result["日期"]) == ["2026-12-04", "2026-12-08"]
    assert len(result) == 2


def test_no_frames_returns_empty_instead_of_raising(tmp_path, monkeypatch):
    """完全没有可用数据时返回空表，由上层填 NaN。"""

    def fake_scale_daily_szse(**_kwargs):
        raise ValueError("接口返回空数据")

    monkeypatch.setattr(
        "akshare.fund_scale_daily_szse",
        fake_scale_daily_szse,
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    result = get_share_sz_raw(
        ["2026-12-08"],
        cache_dir=tmp_path,
    )

    assert result.empty
