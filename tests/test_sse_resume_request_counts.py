"""断点恢复验收：以 Mock 捕获的真实请求日期为准。

覆盖：
    1. 三轮运行的实际请求日期与次数（首轮中断）。
    2. 请求失败后的重试。
    3. 写盘失败后下次运行重新请求。
    4. 状态文件缺失 / 损坏时按缓存恢复。
    5. 多线程下不重复请求。
    6. 中断后是否仍有工作线程继续写入。

全部使用 tmp_path + mock，不联网、不触碰真实 output/。
"""

import json

import pandas as pd
import pytest

import ezquant.fundflow as ff


DATES = [
    "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04",
    "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10",
    "2026-12-11", "2026-12-14",
]
CODES = ["510300", "510500"]


def _snapshot(shares=(1.0e10, 2.0e10)):
    return pd.DataFrame({
        "基金代码": list(CODES),
        "基金份额": list(shares),
    })


class _Recorder:
    """记录每次真实发生的接口请求日期。"""

    def __init__(self, interrupt_on=None):
        self.calls = []
        self.interrupt_on = interrupt_on
        self.dead = False

    def __call__(self, date):
        key = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
        self.calls.append(key)
        if self.interrupt_on is not None and key == self.interrupt_on:
            self.dead = True
            raise KeyboardInterrupt("模拟 Ctrl+C")
        return _snapshot()

    def reset(self):
        self.calls = []


def _persisted(cache_dir, code="510300"):
    frame = ff._read_share_cache(code, "SH", cache_dir=cache_dir)
    return [] if frame is None else list(frame.index)


def _run(cache_dir, recorder, **kwargs):
    """执行一次采集；中断时吞掉 KeyboardInterrupt 以便检查现场。"""
    params = dict(
        codes=list(CODES),
        cache_dir=cache_dir,
        max_workers=1,
        max_retries=0,
        progress_every=100,
    )
    params.update(kwargs)
    try:
        ff.fetch_share_snapshots_sh(list(DATES), **params)
        return "ok"
    except KeyboardInterrupt:
        return "interrupted"


@pytest.fixture()
def mock_api(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    def install(recorder):
        monkeypatch.setattr(
            "akshare.fund_etf_scale_sse", recorder
        )
        return recorder

    return install


# ============================================================
# 1. 三轮运行：中断 → 恢复 → 零请求
# ============================================================

def test_three_round_resume_request_counts(tmp_path, mock_api):
    recorder = mock_api(_Recorder(interrupt_on=DATES[4]))
    rounds = []

    # ---- 第一次：第 5 个交易日中断 ----
    rounds.append(("第一次", _run(tmp_path, recorder), list(recorder.calls)))
    persisted_after_first = _persisted(tmp_path)

    # 前 4 个交易日必须真实落盘
    assert persisted_after_first == DATES[:4]
    status = json.loads(
        (tmp_path / ff.SSE_STATUS_FILENAME).read_text(encoding="utf-8")
    )
    assert status["status"] == "interrupted"
    assert status["completed_dates"] == DATES[:4]

    # ---- 第二次：恢复（不再注入中断） ----
    recorder.interrupt_on = None
    recorder.reset()
    rounds.append(("第二次", _run(tmp_path, recorder), list(recorder.calls)))
    persisted_after_second = _persisted(tmp_path)

    # ---- 第三次：应零请求 ----
    recorder.reset()
    rounds.append(("第三次", _run(tmp_path, recorder), list(recorder.calls)))
    persisted_after_third = _persisted(tmp_path)

    print("\n轮次 | 实际请求日期 | 次数")
    for name, state, calls in rounds:
        print("%s | %s | %d" % (name, calls, len(calls)))

    # 核心断言 1：第二次只请求尚未落盘的日期
    assert "2026-12-01" not in rounds[1][2]
    assert "2026-12-04" not in rounds[1][2]
    assert set(rounds[1][2]) == set(DATES) - set(DATES[:4])
    assert len(rounds[1][2]) == 6

    # 核心断言 2：第三次零请求
    assert rounds[2][2] == []

    # 核心断言 3：最终 10 天全覆盖，且无重复索引
    assert persisted_after_second == DATES
    assert persisted_after_third == DATES
    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    assert not frame.index.duplicated().any()
    assert len(frame) == len(DATES)
    # 第二次运行后不再改动已有数据
    assert frame.loc["2026-12-01", "Share"] == 1.0e10

    # 记录首轮中断后仍发生的请求（用于报告，不作为失败条件）
    wasted = [d for d in rounds[0][2] if d not in DATES[:4]]
    print("首轮中断后仍发生的请求：", wasted)


def test_first_round_requests_are_bounded_by_batch(tmp_path, mock_api):
    """首轮中断后不再发起「新批次」，仅可能完成已提交批次的请求。

    这是当前实现的已知行为：批内已提交的任务不会被取消，
    但主循环已退出，这些结果不会落盘。
    """
    recorder = mock_api(_Recorder(interrupt_on=DATES[4]))
    _run(tmp_path, recorder)

    per_batch = 4  # max_workers=1 -> batch_size = 1 * 4
    assert len(recorder.calls) <= per_batch * 2
    # 中断点之后的请求全部落在同一批次内（DATES[5:8]）
    assert set(recorder.calls[per_batch:]) <= set(DATES[4:8])
    # 且没有落盘
    assert _persisted(tmp_path) == DATES[:4]


# ============================================================
# 2. 请求失败后的重试
# ============================================================

def test_request_failure_is_retried(tmp_path, mock_api):
    attempts = []

    def flaky(date):
        key = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
        attempts.append(key)
        if attempts.count(key) == 1:
            raise RuntimeError("Read timed out.")
        return _snapshot()

    mock_api(flaky)

    ff.fetch_share_snapshots_sh(
        [DATES[0]], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=2, progress_every=100,
    )

    assert attempts == [DATES[0], DATES[0]]
    assert _persisted(tmp_path) == [DATES[0]]


def test_failed_date_is_requested_again_next_run(tmp_path, mock_api):
    state = {"fail": True}

    def fake(date):
        key = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
        if state["fail"] and key == DATES[0]:
            raise RuntimeError("Read timed out.")
        return _snapshot()

    mock_api(fake)
    ff.fetch_share_snapshots_sh(
        [DATES[0], DATES[1]], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    assert _persisted(tmp_path) == [DATES[1]]

    state["fail"] = False
    calls = []

    def fake2(date):
        calls.append("%s-%s-%s" % (date[:4], date[4:6], date[6:]))
        return _snapshot()

    mock_api(fake2)
    ff.fetch_share_snapshots_sh(
        [DATES[0], DATES[1]], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert calls == [DATES[0]]
    assert _persisted(tmp_path) == [DATES[0], DATES[1]]


# ============================================================
# 3. 写盘失败后下次运行重新请求
# ============================================================

def test_write_failure_is_requested_again_next_run(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    target = DATES[1]

    real_write = ff._write_sse_share_series
    state = {"fail": True}

    def flaky_write(code, values, cache_dir=None):
        if state["fail"] and max(values) == target:
            raise OSError("模拟写盘失败")
        return real_write(code, values, cache_dir=cache_dir)

    ff._write_sse_share_series = flaky_write
    try:
        ff.fetch_share_snapshots_sh(
            [DATES[0], DATES[1]], codes=list(CODES), cache_dir=tmp_path,
            max_workers=1, max_retries=0, progress_every=100,
        )
    finally:
        ff._write_sse_share_series = real_write

    # 写盘失败的日期不计入成功，也没有落盘
    assert _persisted(tmp_path) == [DATES[0]]
    status = json.loads(
        (tmp_path / ff.SSE_STATUS_FILENAME).read_text(encoding="utf-8")
    )
    assert status["failed"][target] == "persist"

    # 下次运行必须重新请求该日期
    state["fail"] = False
    recorder.reset()
    ff.fetch_share_snapshots_sh(
        [DATES[0], DATES[1]], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert recorder.calls == [target]
    assert _persisted(tmp_path) == [DATES[0], DATES[1]]


# ============================================================
# 4. 状态文件缺失 / 损坏时按缓存恢复
# ============================================================

def test_resume_without_status_file(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    ff.fetch_share_snapshots_sh(
        DATES[:4], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    (tmp_path / ff.SSE_STATUS_FILENAME).unlink()
    assert not (tmp_path / ff.SSE_STATUS_FILENAME).exists()

    recorder.reset()
    ff.fetch_share_snapshots_sh(
        DATES, codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert recorder.calls == DATES[4:]
    assert _persisted(tmp_path) == DATES


def test_resume_with_corrupt_status_file(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    ff.fetch_share_snapshots_sh(
        DATES[:4], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    (tmp_path / ff.SSE_STATUS_FILENAME).write_text("{bad json", encoding="utf-8")

    recorder.reset()
    ff.fetch_share_snapshots_sh(
        DATES, codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert recorder.calls == DATES[4:]
    assert _persisted(tmp_path) == DATES


def test_status_claims_complete_but_cache_missing(tmp_path, mock_api):
    """状态文件说完成、但缓存实际不存在时必须重新请求。"""
    recorder = mock_api(_Recorder())
    ff.fetch_share_snapshots_sh(
        DATES[:4], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    path = tmp_path / ff.SSE_STATUS_FILENAME
    status = json.loads(path.read_text(encoding="utf-8"))
    status["completed_dates"] = DATES
    status["success"] = DATES
    path.write_text(json.dumps(status), encoding="utf-8")

    # 缓存只保留前两天，模拟缓存丢失
    keep = DATES[:2]
    ff._write_sse_share_series(
        "510300", {d: 1.0e10 for d in keep}, cache_dir=tmp_path
    )
    ff._write_sse_share_series(
        "510500", {d: 2.0e10 for d in keep}, cache_dir=tmp_path
    )

    recorder.reset()
    ff.fetch_share_snapshots_sh(
        DATES, codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert recorder.calls == DATES[2:]
    assert _persisted(tmp_path) == DATES


def test_cache_complete_but_status_incomplete_is_skipped(tmp_path, mock_api):
    """状态文件说未完成、但缓存已有效时必须跳过请求。"""
    recorder = mock_api(_Recorder())
    ff.fetch_share_snapshots_sh(
        DATES[:4], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )
    path = tmp_path / ff.SSE_STATUS_FILENAME
    status = json.loads(path.read_text(encoding="utf-8"))
    status["status"] = "running"
    status["completed_dates"] = []
    status["success"] = []
    path.write_text(json.dumps(status), encoding="utf-8")

    recorder.reset()
    ff.fetch_share_snapshots_sh(
        DATES[:4], codes=list(CODES), cache_dir=tmp_path,
        max_workers=1, max_retries=0, progress_every=100,
    )

    assert recorder.calls == []


# ============================================================
# 5. 多线程下不重复请求
# ============================================================

def test_no_duplicate_requests_with_threads(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    ff.fetch_share_snapshots_sh(
        DATES, codes=list(CODES), cache_dir=tmp_path,
        max_workers=4, max_retries=0, progress_every=100,
    )

    assert sorted(recorder.calls) == sorted(DATES)
    assert len(recorder.calls) == len(set(recorder.calls))
    assert _persisted(tmp_path) == DATES

    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    assert not frame.index.duplicated().any()
    assert len(frame) == len(DATES)


def test_threads_do_not_lose_rows(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    ff.fetch_share_snapshots_sh(
        DATES, codes=list(CODES), cache_dir=tmp_path,
        max_workers=3, max_retries=0, progress_every=100,
    )

    for code in CODES:
        frame = ff._read_share_cache(code, "SH", cache_dir=tmp_path)
        assert list(frame.index) == DATES
        assert frame["Share"].notna().all()
    assert not list(tmp_path.glob("sse_etf/*.tmp"))


# ============================================================
# 6. 中断后是否仍有线程继续写入
# ============================================================

def test_no_write_after_interrupt(tmp_path, mock_api):
    """中断后即使批内仍有请求完成，也不得写入缓存。"""
    recorder = mock_api(_Recorder(interrupt_on=DATES[4]))
    _run(tmp_path, recorder)

    # 只允许中断前已完成的 4 天落盘
    assert _persisted(tmp_path) == DATES[:4]
    assert _persisted(tmp_path, "510500") == DATES[:4]

    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    assert not frame.index.duplicated().any()
    assert not list(tmp_path.glob("sse_etf/*.tmp"))
