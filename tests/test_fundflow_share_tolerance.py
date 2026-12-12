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


# ============================================================
# 按 ETF 判断覆盖：老 ETF 有缓存不能掩盖新 ETF 的缺失
# ============================================================

def _long_frame(values):
    """values: {(date, code): share} → 深交所接口原始长表。"""
    return pd.DataFrame(
        [
            [date, code, f"ETF-{code}", share]
            for (date, code), share in values.items()
        ],
        columns=["日期", "基金代码", "基金简称", "基金份额"],
    )


def test_new_etf_without_cache_triggers_request(tmp_path, monkeypatch):
    """老 ETF 缓存完整、新 ETF 无缓存时，仍必须请求该自然月。"""
    import ezquant.fundflow as ff

    dates = ["2026-12-03", "2026-12-04"]
    ff._write_share_cache(
        "159915", "SZ",
        pd.Series({d: 1.0e10 for d in dates}),
        cache_dir=tmp_path,
    )

    calls = []
    payload = _long_frame({
        (d, code): base
        for d in dates
        for code, base in (("159915", 1.0e10), ("159680", 5.0e9))
    })

    def fake_scale_daily_szse(**kwargs):
        calls.append(kwargs)
        return payload

    monkeypatch.setattr(
        "akshare.fund_scale_daily_szse", fake_scale_daily_szse
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    result = get_share_sz_raw(
        dates, cache_dir=tmp_path, codes=["159915", "159680"]
    )

    assert len(calls) == 1, "新 ETF 缺缓存时必须请求接口"
    assert set(result["基金代码"]) == {"159915", "159680"}

    new_cache = pd.read_pickle(tmp_path / "szse_etf" / "159680.pkl")
    assert list(new_cache.index) == dates
    # 老 ETF 缓存未被破坏。
    old_cache = pd.read_pickle(tmp_path / "szse_etf" / "159915.pkl")
    assert list(old_cache.index) == dates


def test_mixed_cache_missing_single_date_triggers_request(tmp_path, monkeypatch):
    """新 ETF 缓存只覆盖部分日期时，该月份仍判定为不完整。"""
    import ezquant.fundflow as ff

    dates = ["2026-12-03", "2026-12-04"]
    ff._write_share_cache(
        "159915", "SZ",
        pd.Series({d: 1.0e10 for d in dates}),
        cache_dir=tmp_path,
    )
    ff._write_share_cache(
        "159680", "SZ",
        pd.Series({dates[0]: 5.0e9}),
        cache_dir=tmp_path,
    )

    def fake_scale_daily_szse(**kwargs):
        return _long_frame({
            (d, code): base
            for d in dates
            for code, base in (("159915", 1.0e10), ("159680", 5.0e9))
        })

    monkeypatch.setattr(
        "akshare.fund_scale_daily_szse", fake_scale_daily_szse
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    result = get_share_sz_raw(
        dates, cache_dir=tmp_path, codes=["159915", "159680"]
    )

    assert len(result) == 4
    assert not result.duplicated(["基金代码", "日期"]).any()
    new_cache = pd.read_pickle(tmp_path / "szse_etf" / "159680.pkl")
    assert list(new_cache.index) == dates


def test_covered_month_is_not_requested_twice(tmp_path, monkeypatch):
    """补齐后重复运行不再请求，也不产生重复行。"""
    import ezquant.fundflow as ff

    dates = ["2026-12-03", "2026-12-04"]
    ff._write_share_cache(
        "159915", "SZ",
        pd.Series({d: 1.0e10 for d in dates}),
        cache_dir=tmp_path,
    )

    first = _long_frame({
        (d, code): base
        for d in dates
        for code, base in (("159915", 1.0e10), ("159680", 5.0e9))
    })

    monkeypatch.setattr(
        "akshare.fund_scale_daily_szse", lambda **kwargs: first
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    get_share_sz_raw(dates, cache_dir=tmp_path, codes=["159915", "159680"])

    def boom(**kwargs):
        raise AssertionError("缓存已覆盖，不应再次请求")

    monkeypatch.setattr("akshare.fund_scale_daily_szse", boom)

    result = get_share_sz_raw(
        dates, cache_dir=tmp_path, codes=["159915", "159680"]
    )

    assert len(result) == 4
    assert not result.duplicated(["基金代码", "日期"]).any()


def test_date_before_new_etf_inception_is_covered(tmp_path, monkeypatch):
    """新 ETF 缓存起点晚于查询日期时视为当时尚未上市，不重复请求。"""
    import ezquant.fundflow as ff

    ff._write_share_cache(
        "159915", "SZ",
        pd.Series({"2026-12-03": 1.0e10, "2026-12-04": 1.1e10}),
        cache_dir=tmp_path,
    )
    ff._write_share_cache(
        "159680", "SZ",
        pd.Series({"2026-12-04": 5.0e9}),
        cache_dir=tmp_path,
    )

    def boom(**kwargs):
        raise AssertionError("成立前的日期不应触发请求")

    monkeypatch.setattr("akshare.fund_scale_daily_szse", boom)
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    result = get_share_sz_raw(
        ["2026-12-03", "2026-12-04"],
        cache_dir=tmp_path,
        codes=["159915", "159680"],
    )

    assert len(result) == 3


def test_single_etf_history_detects_own_missing_cache(tmp_path, monkeypatch):
    """单只 ETF 历史查询也要识别自身缓存缺失，不能被老 ETF 缓存掩盖。"""
    import ezquant.fundflow as ff

    dates = ["2026-12-03", "2026-12-04"]
    ff._write_share_cache(
        "159915", "SZ",
        pd.Series({d: 1.0e10 for d in dates}),
        cache_dir=tmp_path,
    )

    calls = []

    def fake_scale_daily_szse(**kwargs):
        calls.append(kwargs)
        return _long_frame({
            (d, "159680"): 5.0e9 + i * 1.0e8
            for i, d in enumerate(dates)
        })

    monkeypatch.setattr(
        "akshare.fund_scale_daily_szse", fake_scale_daily_szse
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    series = ff.get_share_history("159680", dates, cache_dir=tmp_path)

    assert len(calls) == 1
    assert series.iloc[0] == 5.0e9
    assert series.iloc[1] == 5.1e9
    assert (tmp_path / "szse_etf" / "159680.pkl").exists()
    # 只写本次查询的 ETF，不触碰老 ETF 缓存。
    assert pd.read_pickle(
        tmp_path / "szse_etf" / "159915.pkl"
    ).loc[dates[0], "Share"] == 1.0e10
