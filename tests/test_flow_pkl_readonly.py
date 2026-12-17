"""etf_daily PKL 只读读取链路与备份文件管理测试。

全部使用 tmp_path 与 mock，不读写真实 output 缓存。
"""

import pandas as pd
import pytest
from pathlib import Path

import ezquant.fundflow as ff
from ezquant.fundflow import (
    HS300_FLOW_ETF_POOL,
    FlowCacheError,
    _read_flow_pkl,
    _write_cache,
    load_flow_board_pkl,
    load_flow_category_pkl,
    load_flow_dashboard_data,
)

NEW_CODES = [
    "515380", "515390", "510350", "159925",
    "515660", "159673", "159300", "510380",
]


def _frame(dates, scale=1.0):
    return pd.DataFrame(
        {
            "Share": [100.0] * len(dates),
            "NAV": [4.0] * len(dates),
            "Scale": [scale] * len(dates),
        },
        index=pd.to_datetime(dates),
    )


def _write_pkl(cache_dir, code, dates, scale=1.0):
    directory = Path(cache_dir) / "etf_daily"
    directory.mkdir(parents=True, exist_ok=True)
    _frame(dates, scale).to_pickle(directory / f"{code}.pkl")


# ============================================================
# PKL 读取
# ============================================================


def test_reads_existing_and_new_etfs(tmp_path):
    _write_pkl(tmp_path, "510300", ["2026-12-01", "2026-12-02"])
    _write_pkl(tmp_path, "515380", ["2026-12-01", "2026-12-02"])

    detail, status = load_flow_board_pkl(
        etf_pool={"300ETF": "510300", "沪深300-515380": "515380"},
        cache_dir=tmp_path,
    )

    assert set(detail.columns) == {"合计", "300ETF", "沪深300-515380"}
    assert status["可用"].all()


def test_hs300_pool_has_14_and_all_detected(tmp_path):
    assert len(HS300_FLOW_ETF_POOL) == 14

    dates = ["2026-12-01"]
    for code in HS300_FLOW_ETF_POOL.values():
        _write_pkl(tmp_path, code, dates)

    detail, status = load_flow_board_pkl(
        etf_pool=HS300_FLOW_ETF_POOL, cache_dir=tmp_path
    )

    assert len(detail.columns) == 15  # 14 只 + 合计
    assert int(status["可用"].sum()) == 14
    for code in NEW_CODES:
        assert f"沪深300-{code}" in detail.columns


def test_does_not_depend_on_csv(tmp_path):
    """只有 PKL、没有 CSV 时仍能构建明细。"""
    _write_pkl(tmp_path, "515380", ["2026-12-01"])

    detail, _ = load_flow_board_pkl(
        etf_pool={"沪深300-515380": "515380"}, cache_dir=tmp_path
    )

    assert not detail.empty
    assert "沪深300-515380" in detail.columns


def test_missing_pkl_is_reported_not_faked(tmp_path):
    detail, status = load_flow_board_pkl(
        etf_pool={"沪深300-515380": "515380"}, cache_dir=tmp_path
    )

    assert detail.empty
    assert status.loc[0, "可用"] == False  # noqa: E712
    assert "缺少" in status.loc[0, "原因"]


def test_corrupt_pkl_is_not_deleted(tmp_path):
    directory = tmp_path / "etf_daily"
    directory.mkdir(parents=True)
    bad = directory / "515380.pkl"
    bad.write_bytes(b"not a pickle")

    frame, reason = _read_flow_pkl("515380", cache_dir=tmp_path)

    assert frame is None
    assert reason
    assert bad.exists(), "损坏的 PKL 不能被删除"


def test_merge_aligns_by_date_without_zero_fill(tmp_path):
    _write_pkl(tmp_path, "510300", ["2026-12-01", "2026-12-02"])
    _write_pkl(tmp_path, "515380", ["2026-12-02"])

    detail, _ = load_flow_board_pkl(
        etf_pool={"a": "510300", "b": "515380"}, cache_dir=tmp_path
    )

    assert pd.isna(detail.loc["2026-12-01", "b"])
    assert detail.loc["2026-12-02", "b"] == 1.0
    assert detail.index.is_monotonic_increasing


def test_category_follows_pool_dynamically(tmp_path):
    dates = ["2026-12-01"]
    _write_pkl(tmp_path, "510300", dates, scale=1.0)
    _write_pkl(tmp_path, "515380", dates, scale=2.0)

    detail, _ = load_flow_board_pkl(
        etf_pool={"300ETF": "510300", "沪深300-515380": "515380"},
        cache_dir=tmp_path,
    )
    category = load_flow_category_pkl(detail)

    assert category.loc[pd.Timestamp("2026-12-01"), "沪深300"] == pytest.approx(3.0)


def test_dashboard_data_raises_without_any_cache(tmp_path):
    with pytest.raises(FlowCacheError, match="etf_daily"):
        load_flow_dashboard_data(cache_dir=tmp_path)


def test_nav_zero_is_treated_as_missing(tmp_path):
    directory = tmp_path / "etf_daily"
    directory.mkdir(parents=True)
    frame = _frame(["2026-12-01"])
    frame["NAV"] = 0.0
    frame.to_pickle(directory / "515380.pkl")

    loaded, reason = _read_flow_pkl("515380", cache_dir=tmp_path)

    assert reason == ""
    assert pd.isna(loaded.loc["2026-12-01", "NAV"])


# ============================================================
# 备份文件
# ============================================================


def test_bak_is_never_loaded(tmp_path):
    directory = tmp_path / "etf_daily"
    directory.mkdir(parents=True)
    _frame(["2026-12-01"]).to_pickle(directory / "515380.pkl.bak")

    frame, reason = _read_flow_pkl("515380", cache_dir=tmp_path)

    assert frame is None
    assert "缺少" in reason


def test_bak_does_not_cause_duplicate_or_wrong_data(tmp_path):
    directory = tmp_path / "etf_daily"
    directory.mkdir(parents=True)
    _frame(["2026-12-01"], scale=1.0).to_pickle(directory / "515380.pkl")
    _frame(["2026-12-01"], scale=99.0).to_pickle(directory / "515380.pkl.bak")

    detail, _ = load_flow_board_pkl(
        etf_pool={"沪深300-515380": "515380"}, cache_dir=tmp_path
    )

    assert len(detail.columns) == 2  # 1 只 + 合计
    assert detail["沪深300-515380"].iloc[0] == 1.0


def test_write_cache_creates_single_bak(tmp_path):
    path = tmp_path / "etf_daily" / "515380.pkl"
    _write_pkl(tmp_path, "515380", ["2026-12-01"])

    _write_cache(path, _frame(["2026-12-01", "2026-12-02"]))
    _write_cache(path, _frame(["2026-12-01", "2026-12-02", "2026-12-03"]))

    baks = list((tmp_path / "etf_daily").glob("*.pkl.bak"))
    assert len(baks) == 1, "备份必须单槽，不累积"


def test_write_cache_failure_keeps_original(tmp_path):
    path = tmp_path / "etf_daily" / "515380.pkl"
    _write_pkl(tmp_path, "515380", ["2026-12-01"])
    original = path.read_bytes()

    class Broken:
        def to_pickle(self, target):
            raise RuntimeError("模拟序列化失败")

    with pytest.raises(RuntimeError):
        _write_cache(path, Broken())

    assert path.read_bytes() == original
    assert not path.with_suffix(".pkl.tmp").exists()


def test_write_cache_rejects_empty_before_replace(tmp_path):
    path = tmp_path / "etf_daily" / "515380.pkl"
    _write_pkl(tmp_path, "515380", ["2026-12-01"])
    original = path.read_bytes()

    with pytest.raises(RuntimeError, match="校验失败"):
        _write_cache(path, pd.DataFrame())

    assert path.read_bytes() == original
    assert not path.with_suffix(".pkl.tmp").exists()


def test_write_cache_success_keeps_backup(tmp_path):
    path = tmp_path / "etf_daily" / "515380.pkl"
    _write_pkl(tmp_path, "515380", ["2026-12-01"])

    _write_cache(path, _frame(["2026-12-01", "2026-12-02"]))

    backup = path.with_suffix(".pkl.bak")
    assert backup.exists()
    assert len(pd.read_pickle(backup)) == 1  # 备份是上一版本


# ============================================================
# 只读保证
# ============================================================


def test_read_path_never_creates_directories(tmp_path):
    missing = tmp_path / "does_not_exist"

    frame, reason = _read_flow_pkl("515380", cache_dir=missing)

    assert frame is None
    assert not missing.exists(), "只读路径不能创建目录"


def test_load_board_does_not_write_anything(tmp_path):
    _write_pkl(tmp_path, "515380", ["2026-12-01"])
    before = {
        p.name: (p.stat().st_mtime_ns, p.read_bytes())
        for p in (tmp_path / "etf_daily").iterdir()
    }

    load_flow_board_pkl(
        etf_pool={"沪深300-515380": "515380"}, cache_dir=tmp_path
    )

    after = {
        p.name: (p.stat().st_mtime_ns, p.read_bytes())
        for p in (tmp_path / "etf_daily").iterdir()
    }
    assert before == after
