"""沪深300 资金流分类池扩展 ETF 的测试。

全部使用 tmp_path 与 mock，不读写真实 output 缓存。
"""

import pandas as pd
import pytest

from ezquant.fundflow import (
    ALL_FLOW_ETF_POOL,
    FLOW_ETF_POOLS,
    FLOW_CACHE_VERSION,
    HS300_FLOW_ETF_POOL,
    HS300_EXTENDED_FLOW_ETF_POOL,
    _update_flow_cache,
    _write_cache,
    build_flow_category_board,
    flow_coverage,
)

NEW_CODES = [
    "515380", "515390", "510350", "159925",
    "515660", "159673", "159300", "510380",
]
ORIGINAL_HS300 = ["510300", "510310", "510330", "159919", "515330", "510360"]


# ============================================================
# 池结构
# ============================================================


def test_all_eight_etfs_are_in_hs300_category():
    values = list(HS300_FLOW_ETF_POOL.values())
    for code in NEW_CODES:
        assert code in values, f"{code} 未进入沪深300分类"


def test_no_etf_missing_or_duplicated():
    values = list(HS300_FLOW_ETF_POOL.values())
    assert len(values) == len(set(values))

    added = [
        code for code in NEW_CODES
        if code in HS300_EXTENDED_FLOW_ETF_POOL.values()
    ]
    assert sorted(added) == sorted(NEW_CODES)
    assert len(HS300_EXTENDED_FLOW_ETF_POOL) == 8


def test_original_etfs_are_unchanged():
    for code in ORIGINAL_HS300:
        assert code in HS300_FLOW_ETF_POOL.values()

    assert len(HS300_FLOW_ETF_POOL) == len(ORIGINAL_HS300) + 8


def test_hs300_pool_is_shared_with_category_board():
    assert FLOW_ETF_POOLS["沪深300"] is HS300_FLOW_ETF_POOL
    for code in NEW_CODES:
        assert code in ALL_FLOW_ETF_POOL.values()


def test_new_etf_names_follow_existing_convention():
    for code in NEW_CODES:
        assert f"沪深300-{code}" in HS300_FLOW_ETF_POOL
        assert HS300_FLOW_ETF_POOL[f"沪深300-{code}"] == code


# ============================================================
# 分类汇总
# ============================================================


def test_category_board_includes_new_etfs_in_hs300_total():
    index = pd.to_datetime(["2026-12-01", "2026-12-02"])
    data = {"300ETF": [1.0, 2.0]}
    for code in NEW_CODES:
        data[f"沪深300-{code}"] = [0.5, 0.25]

    board = pd.DataFrame(data, index=index)
    category = build_flow_category_board(board)

    expected = 2.0 + 0.25 * len(NEW_CODES)
    assert category.loc[index[1], "沪深300"] == pytest.approx(expected)
    assert category.loc[index[0], "沪深300"] == pytest.approx(
        1.0 + 0.5 * len(NEW_CODES)
    )


def test_missing_new_etf_does_not_zero_fill_category():
    index = pd.to_datetime(["2026-12-01"])
    board = pd.DataFrame(
        {
            "300ETF": [1.0],
            "沪深300-515380": [float("nan")],
        },
        index=index,
    )

    category = build_flow_category_board(board)

    # 已知成分按已有值汇总，缺失项不补 0
    assert category.loc[index[0], "沪深300"] == pytest.approx(1.0)


def test_all_missing_yields_nan_not_zero():
    index = pd.to_datetime(["2026-12-01"])
    board = pd.DataFrame(
        {
            "300ETF": [float("nan")],
            "沪深300-515380": [float("nan")],
        },
        index=index,
    )

    category = build_flow_category_board(board)

    assert pd.isna(category.loc[index[0], "沪深300"])


# ============================================================
# 覆盖度：不得把不完整数据当成完整总额
# ============================================================


def test_flow_coverage_flags_incomplete_category():
    index = pd.to_datetime(["2026-12-01"])
    board = pd.DataFrame(
        {
            "300ETF": [1.0],
            "沪深300-515380": [float("nan")],
        },
        index=index,
    )

    coverage = flow_coverage(board).set_index("名称")
    assert coverage.loc["沪深300", "已覆盖"] == 1
    assert coverage.loc["沪深300", "应覆盖"] == 2
    assert coverage.loc["沪深300", "完整"] == False  # noqa: E712
    assert coverage.loc["全部合计", "完整"] == False  # noqa: E712


def test_flow_coverage_marks_complete_when_all_present():
    index = pd.to_datetime(["2026-12-01"])
    board = pd.DataFrame(
        {"300ETF": [1.0], "沪深300-515380": [2.0]},
        index=index,
    )

    coverage = flow_coverage(board).set_index("名称")
    assert coverage.loc["沪深300", "完整"] == True  # noqa: E712


def test_flow_coverage_handles_empty_board():
    coverage = flow_coverage(pd.DataFrame())
    assert coverage.empty


# ============================================================
# 增量合并：新增 ETF 独立文件，原有 ETF 不受影响
# ============================================================


def _flow_frame(dates, shares, navs):
    return pd.DataFrame(
        {"Share": shares, "NAV": navs},
        index=pd.to_datetime(dates),
    )


def test_new_etf_creates_own_cache_without_touching_original(tmp_path):
    original_frame = _flow_frame(
        ["2026-12-03", "2026-12-04"], [100.0, 110.0], [4.0, 4.1]
    )
    _update_flow_cache("510300", original_frame, cache_dir=tmp_path)
    original_path = tmp_path / "etf_daily" / "510300.pkl"
    original_bytes = original_path.read_bytes()
    original_mtime = original_path.stat().st_mtime_ns

    new_frame = _flow_frame(
        ["2026-12-03", "2026-12-04"], [200.0, 210.0], [1.0, 1.1]
    )
    result = _update_flow_cache("515380", new_frame, cache_dir=tmp_path)

    new_path = tmp_path / "etf_daily" / "515380.pkl"
    assert new_path.exists()
    assert len(result) == 2
    assert result.loc["2026-12-04", "Flow"] == pytest.approx(
        (210.0 - 200.0) * 1.1 / 1e8
    )

    # 原有 ETF 缓存字节与修改时间均未变化
    assert original_path.read_bytes() == original_bytes
    assert original_path.stat().st_mtime_ns == original_mtime


def test_existing_cache_is_extended_not_rebuilt(tmp_path):
    first = _flow_frame(
        ["2026-12-03", "2026-12-04"], [100.0, 110.0], [4.0, 4.1]
    )
    _update_flow_cache("515380", first, cache_dir=tmp_path)

    second = _flow_frame(
        ["2026-12-03", "2026-12-04", "2026-12-07"],
        [100.0, 110.0, 120.0],
        [4.0, 4.1, 4.2],
    )
    result = _update_flow_cache("515380", second, cache_dir=tmp_path)

    assert list(result.index) == ["2026-12-03", "2026-12-04", "2026-12-07"]
    assert result.loc["2026-12-07", "Flow"] == pytest.approx(
        (120.0 - 110.0) * 4.2 / 1e8
    )


def test_write_cache_creates_backup_and_keeps_original_on_failure(tmp_path):
    path = tmp_path / "etf_daily" / "515380.pkl"
    path.parent.mkdir(parents=True)
    original = _flow_frame(["2026-12-03"], [100.0], [4.0])
    original["Flow"] = 0.0
    original.attrs["flow_cache_version"] = FLOW_CACHE_VERSION
    original.to_pickle(path)
    original_bytes = path.read_bytes()

    _write_cache(path, original)
    backup = path.with_suffix(".pkl.bak")
    assert backup.exists()
    assert backup.read_bytes() == original_bytes

    class Broken:
        def to_pickle(self, _target):
            raise RuntimeError("模拟写入失败")

    with pytest.raises(RuntimeError):
        _write_cache(path, Broken())

    # 原缓存完好，且没有残留临时文件
    assert path.read_bytes() == original_bytes
    assert not path.with_suffix(".pkl.tmp").exists()


def test_missing_share_keeps_flow_nan_for_new_etf(tmp_path):
    frame = _flow_frame(
        ["2026-12-03", "2026-12-04"],
        [100.0, float("nan")],
        [4.0, 4.1],
    )

    result = _update_flow_cache("159925", frame, cache_dir=tmp_path)

    assert pd.isna(result.loc["2026-12-04", "Flow"])
    assert not (result["Flow"] == 0).any()
