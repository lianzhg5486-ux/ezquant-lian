"""SSE / SZSE 份额缓存：按 ETF 独立保存的读写与迁移测试。

全部使用 pytest 的 tmp_path，不触碰真实 output/。
"""

import pandas as pd
import pytest

import ezquant.fundflow as ff


# ============================================================
# 构造旧版缓存
# ============================================================

def _legacy_sse(cache_dir, date, rows):
    root = cache_dir / "sse_daily"
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        rows, columns=["基金代码", "基金简称", "基金份额"]
    ).to_pickle(root / f"{date}.pkl")


def _legacy_szse(cache_dir, month, rows):
    root = cache_dir / "szse_monthly"
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        rows, columns=["日期", "基金代码", "基金简称", "基金份额"]
    ).to_pickle(root / f"{month}.pkl")


# ============================================================
# 迁移：SSE
# ============================================================

def test_migrate_sse_creates_per_etf_file(tmp_path):
    _legacy_sse(tmp_path, "2026-12-03", [["510300", "300ETF", 1.0e10]])
    _legacy_sse(tmp_path, "2026-12-04", [["510300", "300ETF", 1.1e10]])

    report = ff.migrate_share_cache(cache_dir=tmp_path, codes=["510300"])

    path = tmp_path / "sse_daily" / "510300.pkl"
    assert path.exists()

    frame = pd.read_pickle(path)
    assert list(frame.index) == ["2026-12-03", "2026-12-04"]
    assert frame.loc["2026-12-04", "Share"] == 1.1e10
    assert frame.attrs["exchange"] == "SH"
    assert frame.attrs["share_cache_version"] == 1

    assert report["SH"]["etfs_written"] == 1
    assert report["SH"]["rows_total"] == 2


def test_migrate_keeps_legacy_files_untouched(tmp_path):
    _legacy_sse(tmp_path, "2026-12-03", [["510300", "300ETF", 1.0e10]])
    legacy = tmp_path / "sse_daily" / "2026-12-03.pkl"
    before = legacy.read_bytes()

    ff.migrate_share_cache(cache_dir=tmp_path, codes=["510300"])

    assert legacy.exists()
    assert legacy.read_bytes() == before


def test_migrate_is_idempotent(tmp_path):
    _legacy_sse(tmp_path, "2026-12-03", [["510300", "300ETF", 1.0e10]])

    ff.migrate_share_cache(cache_dir=tmp_path, codes=["510300"])
    ff.migrate_share_cache(cache_dir=tmp_path, codes=["510300"])
    ff.migrate_share_cache(cache_dir=tmp_path, codes=["510300"])

    frame = pd.read_pickle(tmp_path / "sse_daily" / "510300.pkl")
    assert len(frame) == 1
    assert not frame.index.duplicated().any()


def test_migrate_dry_run_writes_nothing(tmp_path):
    _legacy_sse(tmp_path, "2026-12-03", [["510300", "300ETF", 1.0e10]])

    report = ff.migrate_share_cache(
        cache_dir=tmp_path, codes=["510300"], dry_run=True
    )

    assert report["SH"]["etfs_written"] == 1
    assert not (tmp_path / "sse_daily" / "510300.pkl").exists()


def test_migrate_ignores_new_per_etf_files(tmp_path):
    """旧文件扫描不能把已迁移的 510300.pkl 当成旧文件。"""
    ff._write_share_cache(
        "510300", "SH", pd.Series({"2026-12-03": 5.0}), cache_dir=tmp_path
    )
    _legacy_sse(tmp_path, "2026-12-04", [["510300", "300ETF", 6.0]])

    report = ff.migrate_share_cache(cache_dir=tmp_path, codes=["510300"])

    assert report["SH"]["legacy_files"] == 1
    frame = pd.read_pickle(tmp_path / "sse_daily" / "510300.pkl")
    assert list(frame.index) == ["2026-12-03", "2026-12-04"]
    assert frame.loc["2026-12-03", "Share"] == 5.0


# ============================================================
# 迁移：SZSE
# ============================================================

def test_migrate_szse_keeps_daily_points(tmp_path):
    _legacy_szse(tmp_path, "2026-12", [
        ["2026-12-03", "159915", "创业板ETF", 2.0e10],
        ["2026-12-04", "159915", "创业板ETF", 2.1e10],
    ])

    ff.migrate_share_cache(cache_dir=tmp_path, codes=["159915"])

    frame = pd.read_pickle(tmp_path / "szse_monthly" / "159915.pkl")
    assert len(frame) == 2
    assert frame.attrs["origin"] == "szse_monthly"
    assert frame.attrs["exchange"] == "SZ"


def test_migrate_szse_across_months(tmp_path):
    _legacy_szse(tmp_path, "2026-11", [
        ["2026-11-28", "159915", "创业板ETF", 1.0e10],
    ])
    _legacy_szse(tmp_path, "2026-12", [
        ["2026-12-01", "159915", "创业板ETF", 1.5e10],
    ])

    ff.migrate_share_cache(cache_dir=tmp_path, codes=["159915"])

    frame = pd.read_pickle(tmp_path / "szse_monthly" / "159915.pkl")
    assert list(frame.index) == ["2026-11-28", "2026-12-01"]


# ============================================================
# 增量写入
# ============================================================

def test_write_share_cache_merges_without_duplicates(tmp_path):
    ff._write_share_cache(
        "510300", "SH",
        pd.Series({"2026-12-03": 1.0, "2026-12-04": 2.0}),
        cache_dir=tmp_path,
    )
    ff._write_share_cache(
        "510300", "SH",
        pd.Series({"2026-12-04": 9.9, "2026-12-07": 3.0}),
        cache_dir=tmp_path,
    )

    frame = pd.read_pickle(tmp_path / "sse_daily" / "510300.pkl")
    assert list(frame.index) == ["2026-12-03", "2026-12-04", "2026-12-07"]
    assert frame.loc["2026-12-04", "Share"] == 9.9


def test_write_share_cache_keeps_nan_not_zero(tmp_path):
    ff._write_share_cache(
        "510300", "SH",
        pd.Series({"2026-12-03": 1.0, "2026-12-04": float("nan")}),
        cache_dir=tmp_path,
    )

    frame = pd.read_pickle(tmp_path / "sse_daily" / "510300.pkl")
    assert pd.isna(frame.loc["2026-12-04", "Share"])


def test_read_share_cache_returns_none_when_missing(tmp_path):
    assert ff._read_share_cache("510300", "SH", cache_dir=tmp_path) is None


# ============================================================
# 单只失败不影响其他
# ============================================================

def test_one_etf_write_failure_does_not_affect_others(tmp_path, monkeypatch):
    real = ff._write_share_cache

    def flaky(code, exchange, frame, cache_dir=None, origin=None):
        if code == "510500":
            raise RuntimeError("模拟写入失败")
        return real(
            code, exchange, frame, cache_dir=cache_dir, origin=origin
        )

    monkeypatch.setattr(ff, "_write_share_cache", flaky)

    snapshots = {
        "2026-12-04": pd.DataFrame(
            [["510300", "300ETF", 1.0], ["510500", "500ETF", 2.0]],
            columns=["基金代码", "基金简称", "基金份额"],
        )
    }

    # 不抛异常，仅打印
    ff._persist_sse_snapshots(
        snapshots, ["510300", "510500"], cache_dir=tmp_path
    )

    assert (tmp_path / "sse_daily" / "510300.pkl").exists()


# ============================================================
# 统一读取接口
# ============================================================

def test_get_share_history_reads_cache_without_network(tmp_path, monkeypatch):
    ff._write_share_cache(
        "510300", "SH", pd.Series({"2026-12-03": 1.0e10}), cache_dir=tmp_path
    )

    def boom(*args, **kwargs):
        raise AssertionError("不应联网")

    monkeypatch.setattr(ff, "fetch_share_snapshots_sh", boom)
    monkeypatch.setattr(ff, "get_share_sz_raw", boom)

    series = ff.get_share_history(
        "510300", ["2026-12-03"], cache_dir=tmp_path
    )
    assert series.iloc[0] == 1.0e10
    assert series.name == "基金份额"


def test_get_share_history_missing_date_is_nan(tmp_path, monkeypatch):
    """缓存未覆盖的日期应返回 NaN；这里让联网补齐失败，验证不填 0。"""
    ff._write_share_cache(
        "510300", "SH", pd.Series({"2026-12-03": 1.0e10}), cache_dir=tmp_path
    )

    def fail_fetch(*args, **kwargs):
        raise RuntimeError("模拟接口不可用")

    monkeypatch.setattr(ff, "fetch_share_snapshots_sh", fail_fetch)

    series = ff.get_share_history(
        "510300", ["2026-12-03", "2026-12-04"], cache_dir=tmp_path
    )
    assert series.iloc[0] == 1.0e10
    assert pd.isna(series.iloc[1])
    assert not (series == 0).any()


def test_get_share_history_szse(tmp_path, monkeypatch):
    ff._write_share_cache(
        "159915", "SZ", pd.Series({"2026-12-03": 2.0e10}), cache_dir=tmp_path
    )

    def boom(*args, **kwargs):
        raise AssertionError("不应联网")

    monkeypatch.setattr(ff, "fetch_share_snapshots_sh", boom)
    monkeypatch.setattr(ff, "get_share_sz_raw", boom)

    series = ff.get_share_history(
        "159915", ["2026-12-03"], cache_dir=tmp_path
    )
    assert series.iloc[0] == 2.0e10


# ============================================================
# 路径与命名
# ============================================================

def test_share_cache_path_layout(tmp_path):
    assert (
        ff._share_cache_path("510300", "SH", tmp_path)
        == tmp_path / "sse_daily" / "510300.pkl"
    )
    assert (
        ff._share_cache_path("159915", "SZ", tmp_path)
        == tmp_path / "szse_monthly" / "159915.pkl"
    )


def test_legacy_file_detection():
    from pathlib import Path

    assert ff._is_legacy_share_file(Path("2026-12-03.pkl"), "SH")
    assert ff._is_legacy_share_file(Path("2026-12.pkl"), "SZ")
    assert not ff._is_legacy_share_file(Path("510300.pkl"), "SH")
    assert not ff._is_legacy_share_file(Path("159915.pkl"), "SZ")
