"""SSE 逐日快照完成证据：断点续跑与缓存一致性测试。

覆盖任务要求的 9 个场景 + 10 天/39 只 ETF 的请求数量验证。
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


def _snapshot(codes=CODES, share=1.0e10):
    return pd.DataFrame({
        "基金代码": list(codes),
        "基金份额": [share] * len(codes),
    })


class _Recorder:
    def __init__(self, interrupt_on=None, payload=None):
        self.calls = []
        self.interrupt_on = interrupt_on
        self.payload = payload

    def __call__(self, date):
        key = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
        self.calls.append(key)
        if self.interrupt_on is not None and key == self.interrupt_on:
            raise KeyboardInterrupt("模拟 Ctrl+C")
        if self.payload is not None:
            return self.payload(key)
        return _snapshot()

    def reset(self):
        self.calls = []


def _coverage(tmp_path):
    path = tmp_path / ff.SSE_COVERAGE_FILENAME
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["dates"]


def _persisted(tmp_path, code="510300"):
    frame = ff._read_share_cache(code, "SH", cache_dir=tmp_path)
    return [] if frame is None else list(frame.index)


def _run(tmp_path, recorder, dates=None, **kwargs):
    params = dict(
        codes=list(CODES),
        cache_dir=tmp_path,
        max_workers=1,
        max_retries=0,
        progress_every=100,
    )
    params.update(kwargs)
    try:
        ff.fetch_share_snapshots_sh(list(dates or DATES), **params)
        return "ok"
    except KeyboardInterrupt:
        return "interrupted"


@pytest.fixture()
def mock_api(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    def install(recorder):
        monkeypatch.setattr("akshare.fund_etf_scale_sse", recorder)
        return recorder

    return install


# ============================================================
# 场景 1：正常完成
# ============================================================

def test_scenario1_all_dates_complete(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    _run(tmp_path, recorder)

    assert len(recorder.calls) == 10
    coverage = _coverage(tmp_path)
    assert sorted(coverage) == DATES
    for entry in coverage.values():
        assert entry["status"] == "complete"
        assert entry["present"] == sorted(CODES)
        assert entry["no_record"] == []
        assert entry["rows"] == 2
    assert _persisted(tmp_path) == DATES
    assert _persisted(tmp_path, "510500") == DATES


# ============================================================
# 场景 2：中途中断，下次只请求剩余日期
# ============================================================

def test_scenario2_interrupt_then_resume(tmp_path, mock_api):
    recorder = mock_api(_Recorder(interrupt_on=DATES[4]))
    assert _run(tmp_path, recorder) == "interrupted"

    # 前 4 天证据已落盘，其余未标记
    coverage = _coverage(tmp_path)
    assert sorted(coverage) == DATES[:4]
    # 中断点及之后的日期不得出现「完成」记录
    for key in DATES[4:]:
        assert key not in coverage
    assert _persisted(tmp_path) == DATES[:4]

    recorder.interrupt_on = None
    recorder.reset()
    _run(tmp_path, recorder)

    assert sorted(recorder.calls) == DATES[4:]
    assert _persisted(tmp_path) == DATES


# ============================================================
# 场景 3：快照成功但只有部分 ETF
# ============================================================

def test_scenario3_partial_snapshot_is_still_complete(tmp_path, mock_api):
    codes = ["510300", "510500", "510050", "510100", "588000", "512100",
             "510350", "515380", "515390", "515660"]

    def payload(key):
        if key == DATES[2]:
            return _snapshot(codes=codes[:6])
        return _snapshot(codes=codes)

    recorder = mock_api(_Recorder(payload=payload))
    _run(tmp_path, recorder, codes=codes)

    entry = _coverage(tmp_path)[DATES[2]]
    assert entry["status"] == "complete"
    assert entry["present"] == sorted(codes[:6])
    assert entry["no_record"] == sorted(codes[6:])
    assert entry["rows"] == 6

    # 6 只写入有效份额；另外 4 只不得写入 0 或任何记录
    for code in codes[:6]:
        frame = ff._read_share_cache(code, "SH", cache_dir=tmp_path)
        assert frame.loc[DATES[2], "Share"] == 1.0e10
    for code in codes[6:]:
        frame = ff._read_share_cache(code, "SH", cache_dir=tmp_path)
        assert frame is None or DATES[2] not in frame.index

    # 下次运行不再请求该日
    recorder.reset()
    _run(tmp_path, recorder, codes=codes)
    assert recorder.calls == []


# ============================================================
# 场景 4：请求失败
# ============================================================

def test_scenario4_request_failure_has_no_evidence(tmp_path, mock_api):
    def payload(key):
        raise RuntimeError("Read timed out.")

    recorder = mock_api(_Recorder(payload=payload))
    _run(tmp_path, recorder)

    assert _coverage(tmp_path) == {}
    assert _persisted(tmp_path) == []

    # 下次必须重新请求全部日期
    ok = mock_api(_Recorder())
    _run(tmp_path, ok)
    assert sorted(ok.calls) == DATES
    assert sorted(_coverage(tmp_path)) == DATES


# ============================================================
# 场景 5：字段不完整
# ============================================================

@pytest.mark.parametrize("frame", [
    pd.DataFrame({"基金代码": ["510300"], "其他": [1]}),
    pd.DataFrame({"基金份额": [1.0e10]}),
    pd.DataFrame({"基金代码": [], "基金份额": []}),
])
def test_scenario5_incomplete_fields_no_evidence(tmp_path, mock_api, frame):
    mock_api(lambda key: frame)
    _run(tmp_path, _Recorder())

    assert _coverage(tmp_path) == {}
    assert _persisted(tmp_path) == []


# ============================================================
# 场景 6：证据文件损坏
# ============================================================

def test_scenario6_corrupt_evidence_degrades_safely(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    _run(tmp_path, recorder, dates=DATES[:3])

    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        "{not a json", encoding="utf-8"
    )

    # 不删除、不覆盖已有缓存；损坏文件不被当作「全部完成」
    loaded = ff._load_sse_coverage(tmp_path)
    assert loaded["dates"] == {}

    # 份额缓存仍完整 → 依据缓存跳过请求（旧机制兜底）
    recorder.reset()
    _run(tmp_path, recorder, dates=DATES[:3])
    assert recorder.calls == []
    assert _persisted(tmp_path) == DATES[:3]

    # 损坏文件不被删除，也不被解释为「全部完成」
    assert (tmp_path / ff.SSE_COVERAGE_FILENAME).exists()
    assert ff._load_sse_coverage(tmp_path)["dates"] == {}


def test_scenario6_corrupt_evidence_and_missing_cache(tmp_path, mock_api):
    """证据损坏且缓存缺失时，必须重新请求而不是视为完成。"""
    recorder = mock_api(_Recorder())
    _run(tmp_path, recorder, dates=DATES[:3])

    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        "{not a json", encoding="utf-8"
    )
    # 删掉其中一天的缓存，制造「无法确认」的日期
    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    remaining = frame.drop(index=DATES[1])
    ff._write_sse_share_series(
        "510300", remaining["Share"].to_dict(), cache_dir=tmp_path
    )

    recorder.reset()
    _run(tmp_path, recorder, dates=DATES[:3])

    assert sorted(recorder.calls) == [DATES[1]]
    assert _persisted(tmp_path) == DATES[:3]


def test_scenario6_evidence_partially_corrupt(tmp_path, mock_api):
    """非法条目被忽略，合法条目保留。"""
    path = tmp_path / ff.SSE_COVERAGE_FILENAME
    payload = {
        "version": ff.SSE_COVERAGE_VERSION,
        "dates": {
            DATES[0]: {
                "status": "complete", "request_ok": True, "fields_ok": True,
                "code_parse_ok": True, "share_parse_ok": True, "rows": 2,
                "present": sorted(CODES), "no_record": [], "invalid": [],
                "checked": sorted(CODES),
            },
            DATES[1]: {"status": "complete", "request_ok": False},
            DATES[2]: "garbage",
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = ff._load_sse_coverage(tmp_path)
    assert list(loaded["dates"]) == [DATES[0]]


# ============================================================
# 场景 7：已有历史缓存不被破坏
# ============================================================

def test_scenario7_existing_cache_preserved(tmp_path, mock_api):
    ff._write_share_cache(
        "510300", "SH", pd.Series({"2026-11-30": 9.9e9}), cache_dir=tmp_path
    )

    def payload(key):
        return _snapshot(codes=["510500"])

    mock_api(_Recorder(payload=payload))
    _run(tmp_path, _Recorder(payload=payload))

    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    # 原有记录保留，既没有清零，也没有被写入新日期
    assert list(frame.index) == ["2026-11-30"]
    assert frame.loc["2026-11-30", "Share"] == 9.9e9


def test_existing_value_is_not_overwritten(tmp_path, mock_api):
    ff._write_share_cache(
        "510300", "SH", pd.Series({DATES[0]: 1.0e10}), cache_dir=tmp_path
    )

    def payload(key):
        return _snapshot(codes=["510300"], share=2.0e10)

    mock_api(_Recorder(payload=payload))
    _run(tmp_path, _Recorder(payload=payload), codes=["510300"])

    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    # 不覆盖已有有效值
    assert frame.loc[DATES[0], "Share"] == 1.0e10


# ============================================================
# 场景 8：重复运行零请求
# ============================================================

def test_scenario8_second_run_zero_requests(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    _run(tmp_path, recorder)
    assert len(recorder.calls) == 10

    recorder.reset()
    _run(tmp_path, recorder)
    assert recorder.calls == []

    # 不产生重复记录
    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    assert not frame.index.duplicated().any()
    assert len(frame) == len(DATES)


# ============================================================
# 场景 9：证据与缓存不一致
# ============================================================

def test_scenario9_evidence_present_but_cache_missing(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    _run(tmp_path, recorder, dates=DATES[:3])

    # 人为删除某只 ETF 的缓存，模拟「证据说存在、缓存却缺失」
    (tmp_path / "sse_etf" / "510500.pkl").unlink()

    recorder.reset()
    _run(tmp_path, recorder, dates=DATES[:3])

    # 必须重新核实（不能把缺失当成该 ETF 当天没有记录）
    assert sorted(recorder.calls) == DATES[:3]
    assert _persisted(tmp_path, "510500") == DATES[:3]


def test_scenario9_new_code_not_in_evidence_is_requested(tmp_path, mock_api):
    recorder = mock_api(_Recorder())
    _run(tmp_path, recorder, dates=DATES[:2], codes=["510300"])

    # 新增一只 ETF：旧证据没有检查过它 → 必须重新请求
    recorder.reset()
    _run(tmp_path, recorder, dates=DATES[:2], codes=["510300", "510500"])

    assert sorted(recorder.calls) == DATES[:2]
    coverage = _coverage(tmp_path)
    assert coverage[DATES[0]]["checked"] == sorted(["510300", "510500"])


def test_scenario9_no_record_evidence_is_trusted(tmp_path, mock_api):
    """证据明确记录「快照中没有该 ETF」时，不必重复请求。"""
    codes = ["510300", "515380"]

    def payload(key):
        return _snapshot(codes=["510300"])

    mock_api(_Recorder(payload=payload))
    _run(tmp_path, _Recorder(payload=payload), codes=codes)
    assert _coverage(tmp_path)[DATES[0]]["no_record"] == ["515380"]

    recorder = _Recorder(payload=payload)
    mock_api(recorder)
    _run(tmp_path, recorder, codes=codes)
    assert recorder.calls == []


# ============================================================
# 10 天 × 39 只 ETF：请求数量与写入次数
# ============================================================

def test_ten_days_39_etfs_request_and_write_counts(tmp_path, mock_api):
    codes = ["5%05d" % i for i in range(39)]
    # 其中 12 只在所有日期都不出现（模拟未知上市日）
    missing_codes = set(codes[:12])

    def payload(key):
        present = [c for c in codes if c not in missing_codes]
        return _snapshot(codes=present)

    recorder = mock_api(_Recorder(payload=payload))
    _run(tmp_path, recorder, codes=codes)

    assert len(recorder.calls) == 10
    coverage = _coverage(tmp_path)
    assert len(coverage) == 10
    entry = coverage[DATES[0]]
    assert len(entry["present"]) == 27
    assert sorted(entry["no_record"]) == sorted(missing_codes)
    assert entry["rows"] == 27

    # 只写入 present 的 27 只，缺失的 12 只不产生文件/0 值
    files = sorted(p.stem for p in (tmp_path / "sse_etf").glob("*.pkl"))
    assert files == sorted(set(codes) - missing_codes)
    for code in missing_codes:
        assert ff._read_share_cache(code, "SH", cache_dir=tmp_path) is None

    # 第二次运行：零请求、零重复写入
    recorder.reset()
    writes = {"n": 0}
    real_write = ff._write_sse_share_series

    def counting_write(code, values, cache_dir=None):
        writes["n"] += 1
        return real_write(code, values, cache_dir=cache_dir)

    ff._write_sse_share_series = counting_write
    try:
        _run(tmp_path, recorder, codes=codes)
    finally:
        ff._write_sse_share_series = real_write

    assert recorder.calls == []
    assert writes["n"] == 0
    for code in sorted(set(codes) - missing_codes):
        frame = ff._read_share_cache(code, "SH", cache_dir=tmp_path)
        assert list(frame.index) == DATES


def test_interrupted_three_round_request_counts(tmp_path, mock_api):
    """第一轮中断 → 第二轮只补剩余 → 第三轮 0 请求。"""
    recorder = mock_api(_Recorder(interrupt_on=DATES[4]))
    rounds = []
    rounds.append((_run(tmp_path, recorder), list(recorder.calls)))
    recorder.interrupt_on = None

    recorder.reset()
    rounds.append((_run(tmp_path, recorder), list(recorder.calls)))
    recorder.reset()
    rounds.append((_run(tmp_path, recorder), list(recorder.calls)))

    print("\n轮次 | 请求日期 | 次数")
    for i, (state, calls) in enumerate(rounds, start=1):
        print("第%d轮(%s) | %s | %d" % (i, state, calls, len(calls)))

    assert rounds[0][0] == "interrupted"
    assert rounds[1][1] == DATES[4:]
    assert rounds[2][1] == []
    assert _persisted(tmp_path) == DATES
