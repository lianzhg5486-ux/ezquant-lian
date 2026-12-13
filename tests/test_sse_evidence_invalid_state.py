"""SSE 快照证据复核：present / no_record / invalid 三态互斥与安全降级。

全部使用 tmp_path + mock，不联网、不触碰真实 output/。
"""

import json

import pandas as pd
import pytest

import ezquant.fundflow as ff


DATES = ["2026-12-01", "2026-12-02", "2026-12-03"]
CODES = ["510300", "510500", "515380"]


def _snapshot(rows):
    """rows: [(code, share), ...] -> 上交所快照结构。"""
    return pd.DataFrame({
        "基金代码": [c for c, _ in rows],
        "基金份额": [v for _, v in rows],
    })


class _Recorder:
    def __init__(self, payload):
        self.calls = []
        self.payload = payload

    def __call__(self, date):
        key = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
        self.calls.append(key)
        return self.payload(key)

    def reset(self):
        self.calls = []


def _coverage(tmp_path):
    path = tmp_path / ff.SSE_COVERAGE_FILENAME
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["dates"]


def _run(tmp_path, recorder, codes=None, dates=None):
    ff.fetch_share_snapshots_sh(
        list(dates or DATES),
        codes=list(codes or CODES),
        cache_dir=tmp_path,
        max_workers=1,
        max_retries=0,
        progress_every=100,
    )


@pytest.fixture()
def mock_api(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    def install(recorder):
        monkeypatch.setattr("akshare.fund_etf_scale_sse", recorder)
        return recorder

    return install


# ============================================================
# 测试 1/2/3：ETF 存在但份额为 0 / 负数 / 无法解析
# ============================================================

@pytest.mark.parametrize("bad_value,reason", [
    (0.0, "zero"),
    (-1000.0, "negative"),
    ("--", "invalid"),
])
def test_invalid_share_is_not_no_record(
    tmp_path, mock_api, bad_value, reason
):
    def payload(key):
        return _snapshot([
            ("510300", 1.0e10),
            ("510500", 2.0e10),
            ("515380", bad_value),
        ])

    recorder = mock_api(_Recorder(payload))
    _run(tmp_path, recorder)

    entry = _coverage(tmp_path)[DATES[0]]
    # 错误分类：invalid 独立，不得混入 no_record
    assert entry["invalid"] == ["515380"]
    assert entry["no_record"] == []
    assert entry["present"] == sorted(["510300", "510500"])
    assert entry["checked"] == sorted(CODES)

    # 不写入 0 / 负数 / 字符串
    frame = ff._read_share_cache("515380", "SH", cache_dir=tmp_path)
    assert frame is None or DATES[0] not in frame.index
    # 有效份额正常写入
    for code in ("510300", "510500"):
        assert ff._read_share_cache(
            code, "SH", cache_dir=tmp_path
        ).loc[DATES[0], "Share"] > 0

    # 统计分开计数
    status = json.loads(
        (tmp_path / ff.SSE_STATUS_FILENAME).read_text(encoding="utf-8")
    )
    stats = status["stats"]
    assert stats["present_count"] == 2
    assert stats["no_record_count"] == 0
    assert stats["invalid_count"] == 1
    assert status["invalid_share_events"][0]["reason"] == reason

    # 当天已取得完整快照 → 不重复请求（默认 SSE_RECHECK_INVALID_DATES=False）
    recorder.reset()
    _run(tmp_path, recorder)
    assert recorder.calls == []


# ============================================================
# 测试 4：ETF 根本不在快照中 → no_record
# ============================================================

def test_missing_etf_is_no_record_not_invalid(tmp_path, mock_api):
    def payload(key):
        return _snapshot([("510300", 1.0e10), ("510500", 2.0e10)])

    recorder = mock_api(_Recorder(payload))
    _run(tmp_path, recorder)

    entry = _coverage(tmp_path)[DATES[0]]
    assert entry["no_record"] == ["515380"]
    assert entry["invalid"] == []
    assert entry["present"] == sorted(["510300", "510500"])

    assert ff._read_share_cache("515380", "SH", cache_dir=tmp_path) is None

    recorder.reset()
    _run(tmp_path, recorder)
    assert recorder.calls == []


# ============================================================
# 测试 5：同一 ETF 同时进入两种状态 → 证据作废
# ============================================================

@pytest.mark.parametrize("field", ["no_record", "invalid"])
def test_overlapping_states_invalidate_entry(tmp_path, field):
    entry = {
        "status": "complete",
        "request_ok": True,
        "fields_ok": True,
        "code_parse_ok": True,
        "share_parse_ok": True,
        "rows": 3,
        "present": ["510300", "510500"],
        "no_record": [],
        "invalid": [],
        "checked": sorted(CODES),
    }
    entry[field] = ["510500"]  # 与 present 重叠

    payload = {"version": ff.SSE_COVERAGE_VERSION,
               "dates": {DATES[0]: entry}}
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps(payload), encoding="utf-8"
    )

    assert ff._load_sse_coverage(tmp_path)["dates"] == {}


def test_unknown_code_outside_checked_invalidates_entry(tmp_path):
    entry = {
        "status": "complete",
        "request_ok": True,
        "fields_ok": True,
        "code_parse_ok": True,
        "share_parse_ok": True,
        "rows": 1,
        "present": ["510300", "999999"],   # 999999 不在 checked 中
        "no_record": [],
        "invalid": [],
        "checked": ["510300"],
    }
    payload = {"version": ff.SSE_COVERAGE_VERSION,
               "dates": {DATES[0]: entry}}
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps(payload), encoding="utf-8"
    )

    assert ff._load_sse_coverage(tmp_path)["dates"] == {}


# ============================================================
# 测试 6：checked 未覆盖全部目标 ETF → 不算完整证据
# ============================================================

def test_checked_missing_target_is_not_covered(tmp_path, mock_api):
    # 先用单只 ETF 采集，证据只 checked 了 510300
    mock_api(_Recorder(lambda key: _snapshot([("510300", 1.0e10)])))
    _run(tmp_path, _Recorder(lambda key: _snapshot([("510300", 1.0e10)])),
         codes=["510300"], dates=DATES[:1])
    assert _coverage(tmp_path)[DATES[0]]["checked"] == ["510300"]

    # 目标扩到两只：515380 未被该日证据检查 → 必须重新请求
    recorder = mock_api(_Recorder(
        lambda key: _snapshot([("510300", 1.0e10), ("515380", 3.0e10)])
    ))
    _run(tmp_path, recorder, codes=["510300", "515380"], dates=DATES[:1])

    assert recorder.calls == [DATES[0]]
    entry = _coverage(tmp_path)[DATES[0]]
    assert entry["checked"] == sorted(["510300", "515380"])
    assert entry["present"] == sorted(["510300", "515380"])


# ============================================================
# 测试 7：新增 ETF 不能被旧证据跳过
# ============================================================

def test_new_etf_forces_recheck(tmp_path, mock_api):
    mock_api(_Recorder(
        lambda key: _snapshot([("510300", 1.0e10), ("510500", 2.0e10)])
    ))
    _run(tmp_path,
         _Recorder(lambda key: _snapshot(
             [("510300", 1.0e10), ("510500", 2.0e10)]
         )),
         codes=["510300", "510500"])

    recorder = _Recorder(
        lambda key: _snapshot([
            ("510300", 1.0e10), ("510500", 2.0e10), ("515380", 3.0e10),
        ])
    )
    mock_api(recorder)
    _run(tmp_path, recorder, codes=CODES)

    assert sorted(recorder.calls) == DATES
    assert ff._read_share_cache(
        "515380", "SH", cache_dir=tmp_path
    ) is not None


# ============================================================
# 测试 8：已有有效缓存 + 接口返回 invalid → 缓存保留
# ============================================================

def test_existing_cache_kept_when_invalid(tmp_path, mock_api):
    ff._write_share_cache(
        "515380", "SH", pd.Series({DATES[0]: 8.8e9}), cache_dir=tmp_path
    )

    def payload(key):
        return _snapshot([
            ("510300", 1.0e10),
            ("510500", 2.0e10),
            ("515380", 0.0),
        ])

    mock_api(_Recorder(payload))
    _run(tmp_path, _Recorder(payload))

    frame = ff._read_share_cache("515380", "SH", cache_dir=tmp_path)
    assert list(frame.index) == [DATES[0]]
    assert frame.loc[DATES[0], "Share"] == 8.8e9
    assert _coverage(tmp_path)[DATES[0]]["invalid"] == ["515380"]


# ============================================================
# 测试 9：重复运行不重复请求、不重复记录、invalid 仍可见
# ============================================================

def test_repeat_run_keeps_invalid_visible(tmp_path, mock_api):
    def payload(key):
        return _snapshot([
            ("510300", 1.0e10),
            ("510500", 2.0e10),
            ("515380", -1.0),
        ])

    recorder = mock_api(_Recorder(payload))
    _run(tmp_path, recorder)
    assert len(recorder.calls) == 3

    recorder.reset()
    _run(tmp_path, recorder)
    assert recorder.calls == []

    # invalid 状态仍保留在证据中
    for key in DATES:
        assert _coverage(tmp_path)[key]["invalid"] == ["515380"]
    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    assert list(frame.index) == DATES
    assert not frame.index.duplicated().any()


# ============================================================
# 附加：invalid 复核开关（预留扩展接口）
# ============================================================

def test_recheck_invalid_switch_forces_request(tmp_path, monkeypatch, mock_api):
    def payload(key):
        return _snapshot([
            ("510300", 1.0e10),
            ("510500", 2.0e10),
            ("515380", 0.0),
        ])

    recorder = mock_api(_Recorder(payload))
    _run(tmp_path, recorder)

    monkeypatch.setattr(ff, "SSE_RECHECK_INVALID_DATES", True)
    recorder.reset()
    _run(tmp_path, recorder)
    # 含 invalid 的日期重新请求
    assert sorted(recorder.calls) == DATES


# ============================================================
# 附加：证据版本不兼容 → 安全降级
# ============================================================

def test_incompatible_version_degrades_safely(tmp_path):
    entry = {
        "status": "complete",
        "request_ok": True, "fields_ok": True,
        "code_parse_ok": True, "share_parse_ok": True,
        "rows": 1, "present": ["510300"],
        "no_record": [], "invalid": [], "checked": ["510300"],
    }
    (tmp_path / ff.SSE_COVERAGE_FILENAME).write_text(
        json.dumps({"version": 999, "dates": {DATES[0]: entry}}),
        encoding="utf-8",
    )

    assert ff._load_sse_coverage(tmp_path)["dates"] == {}


# ============================================================
# 附加：证据写入失败不产生错误状态
# ============================================================

def test_evidence_save_failure_keeps_cache(tmp_path, monkeypatch, mock_api):
    ff._write_share_cache(
        "510300", "SH", pd.Series({"2026-11-30": 9.9e9}), cache_dir=tmp_path
    )

    def boom(*args, **kwargs):
        raise OSError("模拟证据写入失败")

    monkeypatch.setattr(ff, "_save_sse_coverage", boom)
    mock_api(_Recorder(lambda key: _snapshot([("510300", 1.0e10)])))
    _run(tmp_path, ["510300"], dates=DATES[:1])

    # 原有缓存不受影响
    frame = ff._read_share_cache("510300", "SH", cache_dir=tmp_path)
    assert frame.loc["2026-11-30", "Share"] == 9.9e9
    # 证据未落盘 → 下次会重新核实
    assert _coverage(tmp_path) == {}
