"""SSE 份额请求优化：并发、超时、重试、熔断、断点续跑。

全部使用 pytest tmp_path 与模拟数据，不触碰真实 output/，不联网。
"""

import json
import threading
import time
from pathlib import Path

import pandas as pd
import pytest

import ezquant.fundflow as ff


# ============================================================
# 工具
# ============================================================

def _sse_frame(rows):
    return pd.DataFrame(rows, columns=["基金代码", "基金简称", "基金份额"])


def _seed_cache(cache_dir, code, mapping, exchange="SH"):
    ff._write_share_cache(
        code, exchange, pd.Series(mapping, dtype=float), cache_dir=cache_dir
    )


# ============================================================
# 1. 覆盖判断：ETF 成立前日期不算缺失
# ============================================================

def test_date_before_etf_inception_is_covered():
    """ETF 缓存起点晚于查询日期时，视为无需数据，不算缺失。"""
    per_etf = {
        "510300": pd.DataFrame(
            {"Share": [1.0, 2.0, 4.0]},
            index=pd.Index(
                ["2020-01-02", "2024-10-08", "2024-10-09"], name="Date"
            ),
        ),
        "563360": pd.DataFrame(
            {"Share": [3.0]},
            index=pd.Index(["2024-10-08"], name="Date"),
        ),
    }
    codes = ["510300", "563360"]

    # 2020-01-02：563360 尚未成立 → 视为已覆盖，不需请求
    assert ff._sse_date_covered(per_etf, codes, "2020-01-02") is True
    # 2024-10-08：两者都有 → 已覆盖
    assert ff._sse_date_covered(per_etf, codes, "2024-10-08") is True
    # 2024-10-09：563360 已成立但缺该日 → 未覆盖
    assert ff._sse_date_covered(per_etf, codes, "2024-10-09") is False


def test_date_covered_requires_all_codes():
    per_etf = {
        "510300": pd.DataFrame(
            {"Share": [1.0]},
            index=pd.Index(["2020-01-02"], name="Date"),
        ),
        "510500": pd.DataFrame(
            {"Share": [2.0]},
            index=pd.Index(["2020-01-02"], name="Date"),
        ),
    }
    assert ff._sse_date_covered(per_etf, ["510300", "510500"], "2020-01-02")
    assert not ff._sse_date_covered(per_etf, ["510300", "510500"], "2020-01-03")


# ============================================================
# 2. 错误分类
# ============================================================

@pytest.mark.parametrize("message,expected_kind,expected_retry", [
    ("Read timed out.", "timeout", True),
    ("ConnectTimeout: connect timeout", "timeout", True),
    ("HTTP 429 Too Many Requests", "rate_limit", True),
    ("HTTP 503 Service Unavailable", "server", True),
    ("HTTP 404 Not Found", "client", False),
    ("接口返回空数据", "empty", False),
    ("接口字段不完整：['a']", "format", False),
])
def test_classify_sse_error(message, expected_kind, expected_retry):
    exc = RuntimeError(message)
    kind, retryable = ff._classify_sse_error(exc)
    assert kind == expected_kind
    assert retryable is expected_retry


# ============================================================
# 3. 并发上限
# ============================================================

def test_concurrency_respects_limit(tmp_path, monkeypatch):
    """并发数不得超过配置上限。"""
    active = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def fake_sse(date):
        with lock:
            active["now"] += 1
            active["peak"] = max(active["peak"], active["now"])
        time.sleep(0.02)
        with lock:
            active["now"] -= 1
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = [f"2026-12-{d:02d}" for d in range(1, 13)]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=3, max_retries=0, progress_every=100,
    )

    assert active["peak"] <= 3, f"并发峰值 {active['peak']} 超过上限 3"


def test_concurrency_actually_parallel(tmp_path, monkeypatch):
    """确认确实并发执行（峰值 > 1）。"""
    active = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def fake_sse(date):
        with lock:
            active["now"] += 1
            active["peak"] = max(active["peak"], active["now"])
        time.sleep(0.03)
        with lock:
            active["now"] -= 1
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)

    dates = [f"2026-12-{d:02d}" for d in range(1, 7)]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=3, max_retries=0, progress_every=100,
    )

    assert active["peak"] > 1, "未观察到并发执行"


# ============================================================
# 4. 单日失败不影响其他
# ============================================================

def test_one_date_failure_does_not_block_others(tmp_path, monkeypatch):
    def fake_sse(date):
        if date == "20261203":
            raise RuntimeError("Read timed out.")
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    result = ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=2, max_retries=0, progress_every=100,
    )

    assert isinstance(result["2026-12-01"], pd.DataFrame)
    assert isinstance(result["2026-12-02"], pd.DataFrame)
    assert result["2026-12-03"] is None
    assert isinstance(result["2026-12-04"], pd.DataFrame)


# ============================================================
# 5. 重试次数受控
# ============================================================

def test_retry_count_is_bounded(tmp_path, monkeypatch):
    calls = {"n": 0}

    def fake_sse(date):
        calls["n"] += 1
        raise RuntimeError("Read timed out.")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=2, progress_every=100,
    )

    # 1 次初始 + 2 次重试 = 3
    assert calls["n"] == 3


def test_client_error_not_retried(tmp_path, monkeypatch):
    """4xx（非限流）不重试。"""
    calls = {"n": 0}

    def fake_sse(date):
        calls["n"] += 1
        raise RuntimeError("HTTP 404 Not Found")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=3, progress_every=100,
    )

    assert calls["n"] == 1, "4xx 不应重试"


# ============================================================
# 6. 熔断
# ============================================================

def test_breaker_opens_after_threshold(tmp_path, monkeypatch):
    calls = {"n": 0}

    def fake_sse(date):
        calls["n"] += 1
        raise RuntimeError("Read timed out.")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = [f"2026-12-{d:02d}" for d in range(1, 21)]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, breaker_threshold=5,
        progress_every=100,
    )

    # 熔断后不再发起新请求
    assert calls["n"] <= 6, f"熔断后仍请求了 {calls['n']} 次"

    status = json.loads(
        (tmp_path / ff.SSE_STATUS_FILENAME).read_text(encoding="utf-8")
    )
    assert status["stats"]["breaker_open"] is True


# ============================================================
# 7. 已缓存日期不重复请求
# ============================================================

def test_cached_dates_not_requested(tmp_path, monkeypatch):
    _seed_cache(tmp_path, "510300", {"2026-12-01": 1.0e10, "2026-12-02": 1.1e10})

    def boom(date):
        raise AssertionError(f"不应请求已缓存日期 {date}")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", boom)

    result = ff.fetch_share_snapshots_sh(
        ["2026-12-01", "2026-12-02"], codes=["510300"],
        cache_dir=tmp_path, max_workers=1, progress_every=100,
    )

    assert isinstance(result["2026-12-01"], pd.DataFrame)
    assert isinstance(result["2026-12-02"], pd.DataFrame)


# ============================================================
# 8. 断点续跑
# ============================================================

def test_status_file_records_failures(tmp_path, monkeypatch):
    def fake_sse(date):
        if date == "20261202":
            raise RuntimeError("Read timed out.")
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01", "2026-12-02"], codes=["510300"],
        cache_dir=tmp_path, max_workers=1, max_retries=0,
        progress_every=100,
    )

    status = json.loads(
        (tmp_path / ff.SSE_STATUS_FILENAME).read_text(encoding="utf-8")
    )
    assert "2026-12-01" in status["success"]
    assert "2026-12-02" in status["failed"]
    assert status["failed"]["2026-12-02"] == "timeout"


def test_resume_skips_successful_dates(tmp_path, monkeypatch):
    """第一次部分失败，第二次只请求失败日期。"""
    requested = []

    def fake_sse(date):
        requested.append(date)
        if date == "20261202":
            raise RuntimeError("Read timed out.")
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = ["2026-12-01", "2026-12-02", "2026-12-03"]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    first_round = set(requested)

    requested.clear()

    # 第二次：2026-12-02 已成功落盘，不应再请求
    def fake_sse2(date):
        requested.append(date)
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse2)

    ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert "20261201" not in requested
    assert "20261203" not in requested
    assert "20261202" in requested


# ============================================================
# 9. 失败不标记为成功
# ============================================================

def test_failed_date_not_marked_success(tmp_path, monkeypatch):
    def fake_sse(date):
        raise RuntimeError("Read timed out.")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    # 不应生成任何缓存文件
    cache_file = tmp_path / "sse_etf" / "510300.pkl"
    assert not cache_file.exists()


# ============================================================
# 10. 并发写入不损坏缓存
# ============================================================

def test_concurrent_writes_keep_cache_valid(tmp_path, monkeypatch):
    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = [f"2026-12-{d:02d}" for d in range(1, 11)]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=3, max_retries=0, progress_every=100,
    )

    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    assert frame is not None
    assert len(frame) == 10
    assert not frame.index.duplicated().any()


# ============================================================
# 11. 缓存结构不变
# ============================================================

def test_cache_structure_unchanged(tmp_path, monkeypatch):
    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    path = tmp_path / "sse_etf" / "510300.pkl"
    assert path.exists()

    frame = pd.read_pickle(path)
    assert list(frame.columns) == ["Share"]
    assert frame.index.name == "Date"
    assert frame.attrs["exchange"] == "SH"
    assert frame.attrs["share_cache_version"] == ff.SHARE_CACHE_VERSION


# ============================================================
# 12. 状态文件损坏不影响运行
# ============================================================

def test_corrupt_status_file_does_not_break(tmp_path, monkeypatch):
    (tmp_path / ff.SSE_STATUS_FILENAME).write_text("{bad json", encoding="utf-8")

    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    result = ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    assert isinstance(result["2026-12-01"], pd.DataFrame)
