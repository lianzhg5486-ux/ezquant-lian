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
    """上市日期已核实时，上市前日期不要求份额；上市后缺失仍算缺失。"""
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
    listing = {"563360": "2024-10-08"}

    # 2020-01-02：563360 上市前 → 视为无需数据
    assert ff._sse_date_covered(
        per_etf, codes, "2020-01-02", listing_dates=listing
    ) is True
    # 2024-10-08：两者都有 → 已覆盖
    assert ff._sse_date_covered(
        per_etf, codes, "2024-10-08", listing_dates=listing
    ) is True
    # 2024-10-09：563360 已上市但缺该日 → 未覆盖
    assert ff._sse_date_covered(
        per_etf, codes, "2024-10-09", listing_dates=listing
    ) is False


def test_date_without_metadata_is_not_silently_skipped():
    """上市日期未知时，不能用缓存起点推断「未上市」，缺失日期必须请求。"""
    per_etf = {
        "510300": pd.DataFrame(
            {"Share": [1.0]},
            index=pd.Index(["2020-01-02"], name="Date"),
        ),
        "563360": pd.DataFrame(
            {"Share": [3.0]},
            index=pd.Index(["2024-10-08"], name="Date"),
        ),
    }
    codes = ["510300", "563360"]

    # 无任何元数据/证据 → 2020-01-02 判为缺失
    assert ff._sse_date_covered(per_etf, codes, "2020-01-02") is False

    # 有「已确认无数据」证据时，窗口内且边界之前的日期才可跳过
    evidence = {"563360": {"from": "2019-12-31", "before": "2024-10-08"}}
    assert ff._sse_date_covered(
        per_etf, ["563360"], "2020-01-02", no_data_before=evidence
    ) is True
    # 边界当天已有数据，一天后缺失仍需请求
    assert ff._sse_date_covered(
        per_etf, ["563360"], "2024-10-08", no_data_before=evidence
    ) is True
    assert ff._sse_date_covered(
        per_etf, ["563360"], "2024-10-09", no_data_before=evidence
    ) is False
    # 窗口之外的日期不接受「无数据」结论
    assert ff._sse_date_covered(
        per_etf,
        ["563360"],
        "2019-06-01",
        no_data_before={"563360": {"from": "2020-01-01", "before": "2024-10-08"}},
    ) is False
    # 证据格式不完整（如旧版字符串）时不作为跳过依据
    assert ff._sse_date_covered(
        per_etf, ["563360"], "2020-01-02",
        no_data_before={"563360": "2024-10-08"},
    ) is False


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


# ============================================================
# 13. 每个交易日成功后立即落盘
# ============================================================

def test_success_is_persisted_immediately(tmp_path, monkeypatch):
    """某个日期失败不影响其他日期已经落盘的数据。"""
    def fake_sse(date):
        if date == "20261204":
            raise RuntimeError("Read timed out.")
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-03", "2026-12-04"], codes=["510300"],
        cache_dir=tmp_path, max_workers=1, max_retries=0,
        progress_every=100,
    )

    # 成功日期已落盘，失败日期没有写入任何内容。
    frame = pd.read_pickle(tmp_path / "sse_etf" / "510300.pkl")
    assert list(frame.index) == ["2026-12-03"]


def test_persist_failure_is_not_counted_as_success(tmp_path, monkeypatch):
    """落盘失败不能计为成功，否则断点续跑会错误跳过该日。"""
    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    def fail_write(code, values, cache_dir=None):
        raise OSError("模拟落盘失败")

    monkeypatch.setattr(ff, "_write_sse_share_series", fail_write)

    result = ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert result["2026-12-01"] is None
    status = json.loads(
        (tmp_path / ff.SSE_STATUS_FILENAME).read_text(encoding="utf-8")
    )
    assert status["failed"]["2026-12-01"] == "persist"
    assert not (tmp_path / "sse_etf" / "510300.pkl").exists()


# ============================================================
# 14. 新增 ETF 无缓存时，日期不能被误判为已覆盖
# ============================================================

def test_new_etf_missing_cache_triggers_request(tmp_path, monkeypatch):
    """老 ETF 已覆盖全部日期，新 ETF 无缓存时仍要请求缺失日期。"""
    _seed_cache(
        tmp_path, "510300",
        {"2026-12-01": 1.0e10, "2026-12-02": 1.1e10},
    )

    requested = []

    def fake_sse(date):
        requested.append(date)
        return _sse_frame([
            ["510300", "300ETF", 1.0e10],
            ["515380", "300ETF", 2.0e10],
        ])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = ["2026-12-01", "2026-12-02"]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300", "515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert sorted(requested) == ["20261201", "20261202"]
    assert (tmp_path / "sse_etf" / "515380.pkl").exists()

    # 补齐后再次运行：两天都已覆盖，不再请求。
    def boom(date):
        raise AssertionError(f"不应再次请求 {date}")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", boom)

    ff.fetch_share_snapshots_sh(
        dates, codes=["510300", "515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )


# ============================================================
# 15. 超时参数真正作用于 HTTP 请求层
# ============================================================

def test_sse_timeout_is_applied_to_http_layer():
    ak_context = pytest.importorskip("akshare.utils.context")
    if not hasattr(ak_context, "set_timeout"):
        pytest.skip("当前 AkShare 版本不支持设置请求超时")

    before = ak_context.get_timeout()
    with ff._sse_request_timeout(5, 15) as applied:
        assert applied is True
        assert ak_context.get_timeout() == (5.0, 15.0)
    assert ak_context.get_timeout() == before


# ============================================================
# 16. 旧目录中的有效缓存能被识别
# ============================================================

def test_legacy_sse_dir_is_recognized(tmp_path, monkeypatch):
    """旧目录 sse_daily 中按 ETF 命名的有效缓存会被识别并复制。"""
    legacy = tmp_path / "sse_daily" / "510300.pkl"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {"Share": [1.0e10]},
        index=pd.Index(["2026-12-01"], name="Date"),
    ).to_pickle(legacy)

    ff._prepare_share_cache(codes=["510300"], cache_dir=tmp_path)

    assert (tmp_path / "sse_etf" / "510300.pkl").exists()
    assert legacy.exists(), "旧缓存文件不能被删除或移动"

    def boom(date):
        raise AssertionError("旧缓存已识别，不应请求")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", boom)
    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )


# ============================================================
# 17. 统计口径：请求 / 快照 / 提取 / 写入 分离
# ============================================================

def _read_status(tmp_path):
    return json.loads(
        (tmp_path / ff.SSE_STATUS_FILENAME).read_text(encoding="utf-8")
    )


def test_empty_target_date_not_counted_as_extracted(tmp_path, monkeypatch):
    """接口成功但没有目标 ETF 数据时，不能算作已提取。"""
    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    status = _read_status(tmp_path)
    assert status["request_success"] == 1
    assert status["snapshot_success"] == 1
    assert status["extracted_codes"] == []
    assert status["saved_codes"] == []
    assert status["rows_written"] == 0
    assert status["empty_target_dates"] == 1
    assert not (tmp_path / "sse_etf" / "515380.pkl").exists()


def test_partial_extraction_statistics(tmp_path, monkeypatch):
    """只提取到部分目标 ETF 时，统计按只计数。"""
    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01", "2026-12-04"],
        codes=["510300", "515380"],
        cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    status = _read_status(tmp_path)
    assert status["request_success"] == 2
    assert status["extracted_codes"] == ["510300"]
    assert status["saved_codes"] == ["510300"]
    assert status["rows_written"] == 2
    assert status["empty_target_dates"] == 0


def test_write_failure_counted_separately(tmp_path, monkeypatch):
    """写入失败必须单独统计，且不计为已保存。"""
    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    def fail_write(code, values, cache_dir=None):
        raise OSError("模拟落盘失败")

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(ff, "_write_sse_share_series", fail_write)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    status = _read_status(tmp_path)
    assert status["request_success"] == 1
    assert status["saved_codes"] == []
    assert status["rows_written"] == 0
    assert status["failed"]["2026-12-01"] == "persist"


# ============================================================
# 18. 状态文件：定期写入 / 原子写入 / 中断恢复
# ============================================================

def test_status_written_per_batch(tmp_path, monkeypatch):
    """每批结束都会写状态文件，中途可见进度。"""
    payloads = []
    real_save = ff._save_sse_status

    def record(status, cache_dir=None):
        payloads.append(dict(status))
        return real_save(status, cache_dir)

    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(ff, "_save_sse_status", record)

    dates = [f"2026-12-{d:02d}" for d in range(1, 9)]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    # 2 批 + 收尾
    assert len(payloads) >= 3
    assert payloads[-1]["status"] == "finished"
    assert payloads[-1]["completed_dates"] == dates


def test_status_atomic_write_keeps_previous_on_error(tmp_path):
    ff._save_sse_status({"status": "ok", "total_dates": 1}, tmp_path)
    path = tmp_path / ff.SSE_STATUS_FILENAME
    before = path.read_text(encoding="utf-8")

    with pytest.raises(TypeError):
        ff._save_sse_status({"bad": {1, 2}}, tmp_path)

    assert path.read_text(encoding="utf-8") == before
    assert not list(tmp_path.glob("*.tmp"))


def test_interrupt_marks_status_interrupted(tmp_path, monkeypatch):
    def fake_sse(date):
        if date == "20261204":
            raise KeyboardInterrupt
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    with pytest.raises(KeyboardInterrupt):
        ff.fetch_share_snapshots_sh(
            ["2026-12-01", "2026-12-04"], codes=["510300"],
            cache_dir=tmp_path, max_workers=1, max_retries=0,
            progress_every=100,
        )

    status = _read_status(tmp_path)
    assert status["status"] == "interrupted"


def test_resume_uses_cache_not_status(tmp_path, monkeypatch):
    """恢复以缓存为准：状态文件缺失也不影响跳过已保存日期。"""
    _seed_cache(tmp_path, "510300", {"2026-12-01": 1.0e10})
    assert not (tmp_path / ff.SSE_STATUS_FILENAME).exists()

    requested = []

    def fake_sse(date):
        requested.append(date)
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01", "2026-12-04"], codes=["510300"],
        cache_dir=tmp_path, max_workers=1, max_retries=0,
        progress_every=100,
    )

    assert requested == ["20261204"]


# ============================================================
# 19. 0 / 负份额处理
# ============================================================

def test_zero_share_is_not_written_and_recorded(tmp_path, monkeypatch):
    def fake_sse(date):
        return _sse_frame([["515380", "300ETF", 0.0]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    assert ff.SSE_KEEP_ZERO_SHARE is False

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert not (tmp_path / "sse_etf" / "515380.pkl").exists()
    status = _read_status(tmp_path)
    assert status["zero_share_events"][0]["code"] == "515380"
    assert status["zero_share_events"][0]["date"] == "2026-12-01"
    assert status["extracted_codes"] == []


def test_negative_share_is_invalid_and_not_written(tmp_path, monkeypatch):
    snapshot = _sse_frame([["515380", "300ETF", -100.0]])
    value, reason, raw = ff._share_row_from_snapshot(snapshot, "515380")
    assert value is None
    assert reason == "negative"
    assert raw == -100.0
    assert ff._share_value_from_snapshot(snapshot, "515380") is None

    def fake_sse(date):
        return snapshot

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01"], codes=["515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert not (tmp_path / "sse_etf" / "515380.pkl").exists()
    status = _read_status(tmp_path)
    assert status["zero_share_events"] == []


def test_zero_share_rule_can_be_switched(monkeypatch):
    snapshot = _sse_frame([["515380", "300ETF", 0.0]])
    monkeypatch.setattr(ff, "SSE_KEEP_ZERO_SHARE", True)
    assert ff._share_value_from_snapshot(snapshot, "515380") == 0.0


def test_invalid_share_text_is_ignored(tmp_path):
    snapshot = _sse_frame([["515380", "300ETF", "--"]])
    value, reason, raw = ff._share_row_from_snapshot(snapshot, "515380")
    assert value is None
    assert reason == "invalid"
    assert raw == "--"


# ============================================================
# 20. 上市日期元数据
# ============================================================

def test_dates_before_verified_listing_are_not_requested(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ff, "SSE_ETF_LISTING_DATES", {"515380": "2026-12-02"}
    )
    requested = []

    def fake_sse(date):
        requested.append(date)
        return _sse_frame([["515380", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = ["2026-12-01", "2026-12-02", "2026-12-03"]
    ff.fetch_share_snapshots_sh(
        dates, codes=["515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert requested == ["20261202", "20261203"]

    # 上市日期已核实，不应写入「确认无数据」边界
    status = _read_status(tmp_path)
    assert "515380" not in status["no_data_before"]

    # 再跑一次：上市前日期与已缓存日期都不再请求
    requested.clear()
    ff.fetch_share_snapshots_sh(
        dates, codes=["515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    assert requested == []


def test_missing_after_listing_is_requested(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ff, "SSE_ETF_LISTING_DATES", {"515380": "2026-12-02"}
    )
    _seed_cache(tmp_path, "515380", {"2026-12-02": 1.0e10})

    requested = []

    def fake_sse(date):
        requested.append(date)
        return _sse_frame([["515380", "300ETF", 1.1e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01", "2026-12-02", "2026-12-03"],
        codes=["515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert requested == ["20261203"]


def test_confirmed_no_data_marker_stops_repeat_requests(tmp_path, monkeypatch):
    """完整成功后记录「确认无数据」边界，避免永久重复请求。"""
    monkeypatch.setattr(ff, "SSE_ETF_LISTING_DATES", {})

    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    dates = ["2026-12-01", "2026-12-02"]
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300", "515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    status = _read_status(tmp_path)
    entry = status["no_data_before"].get("515380")
    assert entry == {"from": "2026-12-01", "before": "2026-12-03"}

    requested = []

    def fake_sse2(date):
        requested.append(date)
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse2)
    ff.fetch_share_snapshots_sh(
        dates, codes=["510300", "515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    # 510300 两天都已缓存；515380 这两天已确认无数据 → 不再请求
    assert requested == []


def test_marker_not_written_when_dates_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(ff, "SSE_ETF_LISTING_DATES", {})

    def fake_sse(date):
        if date == "20261202":
            raise RuntimeError("Read timed out.")
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01", "2026-12-02"],
        codes=["510300", "515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    status = _read_status(tmp_path)
    assert status["status"] == "partial"
    assert status["no_data_before"] == {}


def test_narrow_window_does_not_overclaim_no_data(tmp_path, monkeypatch):
    """窄窗口查询只为窗口内日期建立「确认无数据」证据。"""
    monkeypatch.setattr(ff, "SSE_ETF_LISTING_DATES", {})

    def fake_sse(date):
        return _sse_frame([["510300", "300ETF", 1.0e10]])

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("time.sleep", lambda s: None)

    ff.fetch_share_snapshots_sh(
        ["2026-12-01", "2026-12-02"],
        codes=["510300", "515380"], cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    status = _read_status(tmp_path)
    entry = status["no_data_before"]["515380"]
    assert entry["from"] == "2026-12-01"
    assert entry["before"] == "2026-12-03"

    # 2019 年的日期不在确认窗口内，仍应判定为缺失
    per_etf = {
        "510300": ff._read_share_cache(
            "510300", "SH", cache_dir=tmp_path
        ),
        "515380": ff._read_share_cache(
            "515380", "SH", cache_dir=tmp_path
        ),
    }
    assert ff._sse_date_covered(
        per_etf, ["515380"], "2026-12-01",
        no_data_before=status["no_data_before"],
    ) is True
    # 2019 年的日期不在确认窗口内，仍应判定为缺失
    assert ff._sse_date_covered(
        per_etf, ["515380"], "2019-12-31",
        no_data_before=status["no_data_before"],
    ) is False
