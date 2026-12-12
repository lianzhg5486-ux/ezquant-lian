import pandas as pd

from ezquant.fundflow import get_etf_nav


def _nav_frame(dates, values):
    return pd.DataFrame(
        {"净值日期": dates, "单位净值": values}
    )


def test_left_probe_runs_once_then_is_remembered(
    tmp_path, monkeypatch
):
    """上市前无更早净值时，只探测一次，后续运行不再重复请求。"""
    calls = []

    def fake_nav(**kwargs):
        calls.append(
            (kwargs["start_date"], kwargs["end_date"])
        )
        # 基金 2024-10-08 才成立，更早区间没有净值。
        return _nav_frame(
            ["20241008", "20241009", "20241010"],
            [1.0, 1.01, 1.02],
        )

    monkeypatch.setattr(
        "akshare.fund_exchange_nav_hist_em",
        fake_nav,
    )

    first = get_etf_nav(
        "563360", "2019-12-31", "2024-10-10", cache_dir=tmp_path
    )
    assert len(first) == 3
    probe_calls = [
        c for c in calls if c[0] == "20191231"
    ]
    assert len(probe_calls) == 1

    calls.clear()
    second = get_etf_nav(
        "563360", "2019-12-31", "2024-10-10", cache_dir=tmp_path
    )
    assert len(second) == 3
    assert [c for c in calls if c[0] == "20191231"] == []


def test_invalid_nav_zero_is_stored_as_nan(tmp_path, monkeypatch):
    """接口返回 0 净值时必须按缺失存成 NaN，不能写进缓存当成 0。"""

    def fake_nav(**_kwargs):
        return _nav_frame(
            ["20241008", "20241009", "20241010"],
            [1.0, 0.0, 1.02],
        )

    monkeypatch.setattr(
        "akshare.fund_exchange_nav_hist_em",
        fake_nav,
    )

    result = get_etf_nav(
        "563360", "2024-10-08", "2024-10-10", cache_dir=tmp_path
    )

    assert pd.isna(result.loc["2024-10-09"])
    assert (result.fillna(-1) != 0).all()

    cached = pd.read_pickle(tmp_path / "nav" / "563360.pkl")
    assert pd.isna(cached.loc["2024-10-09"])
    assert not (cached == 0).any()

