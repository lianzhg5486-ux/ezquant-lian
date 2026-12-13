"""SSE 第二阶段：全局请求节流 + 中断取消未开始任务 + 历史证据审计。

全部使用 pytest + tmp_path + Mock，不联网、不触碰真实 output/。
所有节流断言基于「mock 请求函数真实进入时刻」，而不是 sleep 调用次数。
"""

import json
import threading
import time

import pandas as pd
import pytest

import ezquant.fundflow as ff


DATES = [
    "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04",
    "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10",
]
CODES = ["510300", "510500"]
_REAL_SLEEP = time.sleep   # fixture 会替换 time.sleep，这里保存真实实现


def _snapshot():
    return pd.DataFrame({
        "基金代码": list(CODES), "基金份额": [1.0e10, 2.0e10],
    })


class _Probe:
    """记录每次真正进入请求函数的时刻与并发数。"""

    def __init__(self, cost=0.0, interrupt_on=None, fail_times=None):
        self.starts = []
        self.active = 0
        self.peak = 0
        self.cost = cost
        self.interrupt_on = interrupt_on
        self.fail_times = dict(fail_times or {})
        self.lock = threading.Lock()
        self.attempts = []

    def __call__(self, date):
        key = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
        with self.lock:
            self.starts.append(time.monotonic())
            self.attempts.append(key)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.interrupt_on is not None and key == self.interrupt_on:
                raise KeyboardInterrupt("模拟 Ctrl+C")
            left = self.fail_times.get(key, 0)
            if left > 0:
                self.fail_times[key] = left - 1
                raise RuntimeError("Read timed out.")
            if self.cost:
                _REAL_SLEEP(self.cost)
            return _snapshot()
        finally:
            with self.lock:
                self.active -= 1

    def gaps(self):
        return [b - a for a, b in zip(self.starts, self.starts[1:])]


@pytest.fixture(autouse=True)
def _reset_throttle(monkeypatch):
    """每个用例重置全局节流状态，避免相互影响（不替换 sleep）。"""
    monkeypatch.setattr(ff, "_SSE_NEXT_START_AT", 0.0)
    yield


def _run(tmp_path, probe, dates=None, **kwargs):
    params = dict(
        codes=list(CODES), cache_dir=tmp_path, max_workers=3,
        max_retries=0, progress_every=100,
    )
    params.update(kwargs)
    try:
        ff.fetch_share_snapshots_sh(list(dates or DATES), **params)
        return "ok"
    except KeyboardInterrupt:
        return "interrupted"


# ============================================================
# 全局节流
# ============================================================

def test_throttle_3_workers_interval_1(tmp_path, monkeypatch):
    probe = _Probe(cost=0.0)
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)
    # 真实 sleep，只在节流内部使用

    dates = DATES[:4]
    t0 = time.monotonic()
    _run(tmp_path, probe, dates=dates, max_workers=3, request_interval=1.0)
    elapsed = time.monotonic() - t0

    gaps = probe.gaps()
    assert len(probe.starts) == 4
    assert min(gaps) >= 0.9, gaps
    assert elapsed >= 0.9 * (len(dates) - 1)


def test_throttle_6_workers_interval_half(tmp_path, monkeypatch):
    probe = _Probe()
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)

    dates = DATES[:5]
    _run(tmp_path, probe, dates=dates, max_workers=6, request_interval=0.5)

    gaps = probe.gaps()
    assert min(gaps) >= 0.45, gaps


def test_interval_zero_adds_no_wait(tmp_path, monkeypatch):
    probe = _Probe()
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)

    t0 = time.monotonic()
    _run(tmp_path, probe, dates=DATES[:6], max_workers=3, request_interval=0)
    elapsed = time.monotonic() - t0

    assert elapsed < 1.0           # interval=0 时不引入人为等待
    assert len(probe.starts) == 6


def test_retry_also_goes_through_throttle(tmp_path, monkeypatch):
    probe = _Probe(cost=0.0, fail_times={DATES[0]: 2})
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)

    assert ff._sse_throttle.__name__ == "_sse_throttle"

    _run(tmp_path, probe, dates=DATES[:1], max_workers=1,
         request_interval=0.5, max_retries=2)

    # 1 次初始 + 2 次重试 = 3 次尝试，全部经节流
    assert probe.attempts == [DATES[0]] * 3
    gaps = probe.gaps()
    assert len(gaps) == 2
    assert min(gaps) >= 0.45, gaps


def test_requests_still_run_concurrently(tmp_path, monkeypatch):
    probe = _Probe(cost=0.15)
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)

    _run(tmp_path, probe, dates=DATES[:6], max_workers=3, request_interval=0)

    assert probe.peak == 3, probe.peak


def test_szse_path_not_throttled(tmp_path, monkeypatch):
    """SSE 节流状态不能影响深交所请求节奏。"""
    monkeypatch.setattr(ff, "_SSE_NEXT_START_AT", time.monotonic() + 30)
    start = time.monotonic()

    def fake_szse(**_kwargs):
        return pd.DataFrame(
            [["2026-12-01", "159915", "创业板ETF", 2.0e10]],
            columns=["日期", "基金代码", "基金简称", "基金份额"],
        )

    monkeypatch.setattr("akshare.fund_scale_daily_szse", fake_szse)
    ff.get_share_sz_raw(["2026-12-01"], cache_dir=tmp_path, codes=["159915"])

    assert time.monotonic() - start < 2.0


# ============================================================
# 中断后取消未开始任务
# ============================================================

def test_interrupt_cancels_pending_tasks(tmp_path, monkeypatch):
    probe = _Probe(interrupt_on=DATES[2])
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)

    state = _run(tmp_path, probe, max_workers=3)

    assert state == "interrupted"
    # batch_size = workers*2 = 6：中断只会影响当前批，后续批次不得提交
    assert len(probe.attempts) <= 6, probe.attempts
    assert not (set(probe.attempts) & set(DATES[6:])), probe.attempts


def test_interrupt_keeps_completed_evidence(tmp_path, monkeypatch):
    probe = _Probe(interrupt_on=DATES[2])
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)

    _run(tmp_path, probe, max_workers=1)

    evidence = json.loads(
        (tmp_path / ff.SSE_COVERAGE_FILENAME).read_text(encoding="utf-8")
    )["dates"]
    # 中断前完成的日期必须有证据；中断点与之后不得有
    assert DATES[0] in evidence
    assert DATES[1] in evidence
    for key in (DATES[2], DATES[3], DATES[4]):
        assert key not in evidence


def test_second_run_only_requests_remaining(tmp_path, monkeypatch):
    probe = _Probe(interrupt_on=DATES[2])
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)
    _run(tmp_path, probe, max_workers=1)
    completed = set(json.loads(
        (tmp_path / ff.SSE_COVERAGE_FILENAME).read_text(encoding="utf-8")
    )["dates"])

    resumed = _Probe()
    monkeypatch.setattr("akshare.fund_etf_scale_sse", resumed)
    _run(tmp_path, resumed, max_workers=1)

    assert set(resumed.attempts) == set(DATES) - completed
    assert not (set(resumed.attempts) & completed)

    third = _Probe()
    monkeypatch.setattr("akshare.fund_etf_scale_sse", third)
    _run(tmp_path, third, max_workers=1)
    assert third.attempts == []


def test_sse_executor_cancels_pending_on_interrupt():
    """_sse_executor 在中断时置位 cancel_event 并取消尚未开始的任务。"""
    import concurrent.futures as cf

    event = threading.Event()
    ran = []

    def work(i):
        if i == 0:
            raise KeyboardInterrupt("模拟 Ctrl+C")
        ran.append(i)
        return i

    with pytest.raises(KeyboardInterrupt):
        with ff._sse_executor(max_workers=1, cancel_event=event) as executor:
            futures = [executor.submit(work, i) for i in range(4)]
            for future in cf.as_completed(futures):
                future.result()

    assert event.is_set()
    assert ran == [], "未开始的任务应被取消，不应继续执行"


# ============================================================
# 历史证据审计
# ============================================================

def _entry(present=("510300",), no_record=(), invalid=(), checked=None):
    return {
        "status": "complete",
        "request_ok": True, "fields_ok": True,
        "code_parse_ok": True, "share_parse_ok": True,
        "rows": 1,
        "present": list(present),
        "no_record": list(no_record),
        "invalid": list(invalid),
        "checked": list(checked if checked is not None
                        else set(present) | set(no_record) | set(invalid)),
    }


def test_audit_of_valid_legacy_evidence(tmp_path):
    payload = {
        "version": ff.SSE_COVERAGE_VERSION,
        "dates": {DATES[0]: _entry(present=("510300",),
                                   no_record=("510500",))},
    }
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps(payload), encoding="utf-8"
    )

    report = ff.audit_sse_coverage(tmp_path)
    assert report["version_ok"] is True
    assert report["dates"] == 1
    assert report["valid_dates"] == 1
    assert report["invalid_dates"] == []
    assert report["incomplete_entries"] == []
    assert report["suspicious_boundaries"] == []


def test_audit_flags_incomplete_and_invalid(tmp_path):
    bad_checked = _entry(present=("510300",), checked=("510300",))
    bad_checked["no_record"] = ["510500"]          # no_record 不在 checked 内
    overlap = _entry(present=("510300",), no_record=("510300",))
    invalid_entry = _entry(present=("510300",), invalid=("510500",))

    payload = {
        "version": ff.SSE_COVERAGE_VERSION,
        "dates": {
            DATES[0]: bad_checked,
            DATES[1]: overlap,
            DATES[2]: invalid_entry,
        },
    }
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps(payload), encoding="utf-8"
    )
    ff._save_sse_status(
        {"no_data_before": {"510500": {"from": "2026-12-01",
                                       "before": "2026-12-10"}}},
        tmp_path,
    )

    report = ff.audit_sse_coverage(tmp_path)
    assert sorted(report["incomplete_entries"]) == sorted([DATES[0], DATES[1]])
    assert report["valid_dates"] == 1
    assert report["invalid_dates"] == [DATES[2]]
    assert report["invalid_codes"] == ["510500"]
    # 边界区间内出现 invalid → 报告为可疑边界（只报告，不修改）
    assert report["suspicious_boundaries"][0]["code"] == "510500"
    assert report["suspicious_boundaries"][0]["reason"] == "invalid_before_boundary"


def test_audit_detects_version_mismatch(tmp_path):
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps({"version": 999, "dates": {}}), encoding="utf-8"
    )
    report = ff.audit_sse_coverage(tmp_path)
    assert report["version_ok"] is False


def test_incomplete_evidence_does_not_skip_date(tmp_path, monkeypatch):
    """checked 不完整的历史证据不能直接让日期跳过。"""
    payload = {
        "version": ff.SSE_COVERAGE_VERSION,
        "dates": {DATES[0]: _entry(present=("510300",), checked=("510300",))},
    }
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps(payload), encoding="utf-8"
    )

    probe = _Probe()
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)
    _run(tmp_path, probe, dates=DATES[:1], max_workers=1)

    assert probe.attempts == [DATES[0]]


def test_new_etf_not_skipped_by_legacy_evidence(tmp_path, monkeypatch):
    payload = {
        "version": ff.SSE_COVERAGE_VERSION,
        "dates": {
            DATES[0]: _entry(present=("510300",), no_record=("510500",)),
        },
    }
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps(payload), encoding="utf-8"
    )
    # 510300 有缓存，515380 是新增 ETF
    ff._write_share_cache(
        "510300", "SH", pd.Series({DATES[0]: 1.0e10}), cache_dir=tmp_path
    )

    probe = _Probe()
    monkeypatch.setattr("akshare.fund_etf_scale_sse", probe)
    _run(tmp_path, probe, dates=DATES[:1], max_workers=1,
         codes=["510300", "515380"])

    assert probe.attempts == [DATES[0]]
