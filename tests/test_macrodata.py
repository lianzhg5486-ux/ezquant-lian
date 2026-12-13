import pandas as pd
import pytest

from ezquant.macrodata import (
    get_margin_frame,
    get_ten_year_yield_frame,
    margin_frame_to_series,
    points_to_series,
    series_percentile,
    treasury_pe_from_yield,
)


def test_points_to_series_normalizes_dates_and_duplicates():
    series = points_to_series(
        [
            ["2026-12-02", "1.55"],
            ["2026-12-01", "1.56"],
            ["2026-12-02", "1.57"],
            ["bad-date", "9.99"],
        ],
        "中国10年期",
    )

    assert series.index.is_monotonic_increasing
    assert series.to_dict() == {
        pd.Timestamp("2026-12-01"): 1.56,
        pd.Timestamp("2026-12-02"): 1.57,
    }


def test_points_to_series_handles_empty_input():
    series = points_to_series([], "中国10年期")

    assert series.empty
    assert isinstance(series, pd.Series)


def test_ten_year_yield_frame_combines_and_calculates_spread(monkeypatch):
    import ezquant.macrodata as macrodata

    monkeypatch.setattr(
        macrodata,
        "get_macro_yield_data",
        lambda force_refresh=False, local_only=False: {
            "source": "test",
            "treasury_10y": [
                ["2026-12-01", 1.5],
                ["2026-12-02", 1.6],
            ],
            "us_treasury": {
                "ten_year": [
                    ["2026-12-01", 4.5],
                    ["2026-12-02", 4.7],
                ],
            },
        },
    )

    frame, source = macrodata.get_ten_year_yield_frame(
        years=10,
        force_refresh=False,
    )

    assert source == "test"
    assert frame["中国10年期"].tolist() == [1.5, 1.6]
    assert frame["美国10年期"].tolist() == [4.5, 4.7]
    assert frame["中美国债利差"].tolist() == [3.0, 3.1]
    assert frame["国债市盈率"].tolist() == [100 / 1.5, 100 / 1.6]


def test_treasury_pe_uses_percentage_points():
    series = pd.Series(
        [1.68, 2.0],
        index=pd.to_datetime(["2026-12-01", "2026-12-02"]),
    )

    pe = treasury_pe_from_yield(series)

    assert round(pe.iloc[0], 2) == 59.52
    assert round(pe.iloc[1], 2) == 50.00


def test_treasury_pe_drops_non_positive_yields():
    series = pd.Series(
        [1.5, 0.0, -1.0],
        index=pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03"]),
    )

    pe = treasury_pe_from_yield(series)

    assert pe.notna().tolist() == [True, False, False]


def test_treasury_pe_handles_empty_input():
    pe = treasury_pe_from_yield(pd.Series(dtype=float))

    assert pe.empty
    assert pe.name == "国债市盈率"


def test_series_percentile_counts_not_greater_than_current():
    series = pd.Series(
        [1.0, 2.0, 3.0, 4.0],
        index=pd.to_datetime(
            ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
        ),
    )

    assert series_percentile(series) == 100.0
    assert series_percentile(series.iloc[:3]) == 100.0
    zero_at_end = pd.Series(
        [3.0, 1.0],
        index=pd.to_datetime(["2026-12-01", "2026-12-02"]),
    )
    assert series_percentile(zero_at_end) == 50.0


def test_series_percentile_returns_nan_for_empty_input():
    assert pd.isna(series_percentile(pd.Series(dtype=float)))


def test_margin_frame_to_series_converts_yuan_to_yi():
    frame = pd.DataFrame(
        {
            "日期": ["2026-12-01", "2026-12-02", "2026-12-02"],
            "融资余额": [2_0181_1500_0000, 2_0328_4800_0000, 2_0400_0000_0000],
        }
    )

    series = margin_frame_to_series(frame, "融资余额")

    assert series.index.is_monotonic_increasing
    assert series.name == "融资余额"
    assert series.tolist() == [20181.15, 20400.0]


def test_margin_frame_to_series_rejects_missing_columns():
    frame = pd.DataFrame({"日期": ["2026-12-01"], "融资买入额": [1]})

    with pytest.raises(ValueError):
        margin_frame_to_series(frame, "融资余额")


def test_margin_frame_to_series_handles_empty_input():
    series = margin_frame_to_series(pd.DataFrame(), "融券余额")

    assert series.empty
    assert isinstance(series, pd.Series)


def test_margin_frame_combines_and_trims_window(monkeypatch):
    import ezquant.macrodata as macrodata

    monkeypatch.setattr(
        macrodata,
        "get_macro_margin_data",
        lambda force_refresh=False, local_only=False: {
            "source": "test",
            "margin_balance": [
                ["2016-12-01", 9400.0],
                ["2026-12-01", 20181.15],
                ["2026-12-02", 20328.48],
            ],
            "securities_balance": [
                ["2016-12-01", 40.0],
                ["2026-12-01", 229.08],
                ["2026-12-02", 230.34],
            ],
            "margin_to_mcap": [
                ["2016-12-01", 2.1],
                ["2026-12-01", 1.8426],
                ["2026-12-02", 1.8475],
            ],
        },
    )

    frame, source = macrodata.get_margin_frame(
        years=10,
        force_refresh=False,
    )

    assert source == "test"
    assert list(frame.columns) == [
        "融资余额（亿元）",
        "融券余额（亿元）",
        "融资额占流通市值（%）",
    ]
    # 近10年窗口以序列最新日期为终点，2016 年早期数据被裁掉。
    assert frame.index.tolist() == [
        pd.Timestamp("2026-12-01"),
        pd.Timestamp("2026-12-02"),
    ]
    assert frame["融券余额（亿元）"].tolist() == [229.08, 230.34]
    assert frame["融资额占流通市值（%）"].tolist() == [1.8426, 1.8475]


def test_margin_frame_keeps_empty_ratio_column(monkeypatch):
    import ezquant.macrodata as macrodata

    monkeypatch.setattr(
        macrodata,
        "get_macro_margin_data",
        lambda force_refresh=False, local_only=False: {
            "source": "AKShare 沪深交易所汇总",
            "margin_balance": [["2026-12-01", 20181.15]],
            "securities_balance": [["2026-12-01", 229.08]],
            "margin_to_mcap": [],
        },
    )

    frame, _ = macrodata.get_margin_frame(years=10)

    assert "融资额占流通市值（%）" in frame.columns
    assert frame["融资额占流通市值（%）"].isna().all()


def test_macro_margin_data_falls_back_when_target_site_fails(monkeypatch):
    import ezquant.macrodata as macrodata

    def raise_target(*args, **kwargs):
        raise RuntimeError("目标站不可用")

    monkeypatch.setattr(
        macrodata, "fetch_target_macro_history", raise_target
    )
    monkeypatch.setattr(
        macrodata,
        "fetch_akshare_margin",
        lambda: {
            "margin_to_mcap": [],
            "margin_balance": [["2026-12-01", 20181.15]],
            "securities_balance": [["2026-12-01", 229.08]],
        },
    )
    monkeypatch.setattr(
        macrodata, "_read_json_cache", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        macrodata, "_write_json_cache", lambda *args, **kwargs: None
    )

    data = macrodata.get_macro_margin_data(force_refresh=True)

    assert data["source"] == "AKShare 沪深交易所汇总"
    assert data["margin_balance"] == [["2026-12-01", 20181.15]]
    assert data["margin_to_mcap"] == []
