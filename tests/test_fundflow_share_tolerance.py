import pandas as pd

from ezquant.fundflow import get_share_sz_raw


def _monthly(rows):
    return pd.DataFrame(
        rows,
        columns=["日期", "基金代码", "基金简称", "基金份额"],
    )


def test_missing_dates_do_not_abort(tmp_path, monkeypatch):
    """接口缺日期时只保留已取到的数据，不再整体中止。"""
    cache_dir = tmp_path / "szse_monthly"
    cache_dir.mkdir(parents=True)
    _monthly(
        [["2026-12-04", "159915", "创业板ETF", 1.0e10]]
    ).to_pickle(cache_dir / "2026-12.pkl")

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

    assert list(result["日期"]) == ["2026-12-04"]
    assert result.loc[0, "基金份额"] == 1.0e10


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
