import pandas as pd
import pytest

from ezquant.fundflow import (
    DEFAULT_START,
    FLOW_DISPLAY_START,
    FlowCacheError,
    _merge_csv_history,
    load_flow_cache,
)


def _frame(rows):
    frame = pd.DataFrame(
        {"合计": [value for value in rows.values()]},
        index=pd.to_datetime(list(rows)),
    )
    frame.index.name = "日期"
    return frame


def test_business_start_is_2024():
    assert DEFAULT_START == "2024-01-01"
    assert FLOW_DISPLAY_START == "2024-01-01"


def test_merge_keeps_earlier_history_and_overwrites_same_date(tmp_path):
    detail_path = tmp_path / "detail.csv"
    _frame({"2020-01-02": 1.0, "2024-01-03": 2.0}).to_csv(
        detail_path, encoding="utf-8-sig"
    )

    new = _frame({"2024-01-03": 5.0, "2024-01-04": 6.0})
    merged = _merge_csv_history(new, detail_path)

    assert pd.Timestamp("2020-01-02") in merged.index
    assert merged.loc[pd.Timestamp("2024-01-03"), "合计"] == 5.0
    assert merged.loc[pd.Timestamp("2024-01-04"), "合计"] == 6.0
    assert merged.index.is_monotonic_increasing


def test_merge_normalizes_string_index_from_live_calculation(tmp_path):
    detail_path = tmp_path / "detail.csv"
    _frame({"2020-01-02": 1.0, "2024-01-03": 2.0}).to_csv(
        detail_path, encoding="utf-8-sig"
    )

    new = pd.DataFrame(
        {"合计": [5.0, 6.0]},
        index=["2024-01-03", "2024-01-04"],
    )
    merged = _merge_csv_history(new, detail_path)

    assert merged.index.is_monotonic_increasing
    assert merged.loc[pd.Timestamp("2024-01-03"), "合计"] == 5.0
    assert merged.loc[pd.Timestamp("2024-01-04"), "合计"] == 6.0
    assert merged.loc[pd.Timestamp("2020-01-02"), "合计"] == 1.0


def test_load_flow_cache_trims_to_business_start(tmp_path):
    detail_path = tmp_path / "detail.csv"
    category_path = tmp_path / "category.csv"
    _frame({"2020-01-02": 1.0, "2024-01-03": 2.0}).to_csv(
        detail_path, encoding="utf-8-sig"
    )
    _frame({"2020-01-02": 1.0, "2024-01-03": 2.0}).to_csv(
        category_path, encoding="utf-8-sig"
    )

    detail, category = load_flow_cache(detail_path, category_path)

    assert detail.index.min() == pd.Timestamp("2024-01-03")
    assert category.index.min() == pd.Timestamp("2024-01-03")


def test_load_flow_cache_reports_missing_file(tmp_path):
    category_path = tmp_path / "category.csv"
    _frame({"2024-01-03": 2.0}).to_csv(category_path, encoding="utf-8-sig")

    with pytest.raises(FlowCacheError, match="明细"):
        load_flow_cache(tmp_path / "missing.csv", category_path)


def test_load_flow_cache_reports_corrupt_file(tmp_path):
    detail_path = tmp_path / "detail.csv"
    category_path = tmp_path / "category.csv"
    detail_path.write_text("not,a,flow,table", encoding="utf-8")
    _frame({"2024-01-03": 2.0}).to_csv(category_path, encoding="utf-8-sig")

    with pytest.raises(FlowCacheError):
        load_flow_cache(detail_path, category_path)
