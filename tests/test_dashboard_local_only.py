"""看板纯本地模式 + 独立更新程序的测试。

全部使用 pytest tmp_path 与模拟数据，不触碰真实 output/，不联网。
"""

import json
from pathlib import Path

import pandas as pd
import pytest


# ============================================================
# 网络封锁工具
# ============================================================

@pytest.fixture
def block_network(monkeypatch):
    """把 requests / akshare 的网络调用替换为立即抛异常。"""

    def _blocked(*args, **kwargs):
        raise AssertionError("NETWORK BLOCKED: 不应发起网络请求")

    import requests

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)

    try:
        import akshare as ak
    except ImportError:
        return

    for name in dir(ak):
        if name.startswith(("fund_", "stock_", "index_")):
            monkeypatch.setattr(ak, name, _blocked)


# ============================================================
# 纯本地读取：宏观
# ============================================================

def test_macro_local_reads_cache_ignoring_ttl(tmp_path, monkeypatch):
    import ezquant.macrodata as md

    cache = tmp_path / "yield_history.json"
    cache.write_text(
        json.dumps({
            "fetched_at": "2020-01-01T00:00:00",
            "data": {
                "treasury_10y": [["2026-12-01", 2.1], ["2026-12-02", 2.2]],
                "us_treasury": {"ten_year": [["2026-12-01", 4.1]]},
                "source": "test",
            },
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(md, "CACHE_PATH", cache)

    data, meta = md.get_macro_yield_data_local()
    assert meta["status"] == "ok"
    assert len(data["treasury_10y"]) == 2


def test_macro_local_missing_returns_status(tmp_path, monkeypatch):
    import ezquant.macrodata as md

    monkeypatch.setattr(md, "CACHE_PATH", tmp_path / "nope.json")
    data, meta = md.get_macro_yield_data_local()
    assert data is None
    assert meta["status"] == "missing"


def test_macro_local_corrupt_returns_status(tmp_path, monkeypatch):
    import ezquant.macrodata as md

    cache = tmp_path / "bad.json"
    cache.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(md, "CACHE_PATH", cache)

    data, meta = md.get_macro_yield_data_local()
    assert data is None
    assert meta["status"] == "corrupt"


def test_macro_local_only_never_networks(tmp_path, monkeypatch, block_network):
    import ezquant.macrodata as md

    monkeypatch.setattr(md, "CACHE_PATH", tmp_path / "nope.json")

    with pytest.raises(LookupError):
        md.get_ten_year_yield_frame(local_only=True)


# ============================================================
# 纯本地读取：宽基估值
# ============================================================

def test_broad_valuation_local_reads_pickle(tmp_path, monkeypatch):
    import ezquant.index_valuation_GPT as iv

    history = pd.DataFrame({
        "name": ["沪深300"] * 3,
        "index_code": ["000300.SH"] * 3,
        "date": pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03"]),
        "metric": ["PE"] * 3,
        "value": [12.0, 13.0, 14.0],
        "close": [3500.0, 3550.0, 3600.0],
        "p25": [12.0] * 3,
        "p75": [14.0] * 3,
    })
    path = tmp_path / "000300.SH_PE.pkl"
    history.to_pickle(path)
    monkeypatch.setattr(iv, "_cache_path", lambda code, metric: path)

    result, meta = iv.get_index_valuation_history_local("沪深300", "PE")
    assert meta["status"] == "ok"
    assert len(result) == 3


def test_broad_valuation_local_missing(tmp_path, monkeypatch):
    import ezquant.index_valuation_GPT as iv

    monkeypatch.setattr(
        iv, "_cache_path", lambda code, metric: tmp_path / "nope.pkl"
    )
    result, meta = iv.get_index_valuation_history_local("沪深300", "PE")
    assert result is None
    assert meta["status"] == "missing"


def test_broad_valuation_local_corrupt(tmp_path, monkeypatch):
    import ezquant.index_valuation_GPT as iv

    path = tmp_path / "bad.pkl"
    path.write_bytes(b"not a pickle")
    monkeypatch.setattr(iv, "_cache_path", lambda code, metric: path)

    result, meta = iv.get_index_valuation_history_local("沪深300", "PE")
    assert result is None
    assert meta["status"] == "corrupt"


# ============================================================
# 纯本地读取：行业估值
# ============================================================

def test_industry_local_reads_snapshot(tmp_path, monkeypatch):
    import ezquant.industry_valuation as ind

    payload = {
        "fetched_at": "2026-12-12T10:00:00",
        "api": {"data_as_of": "2026-12-11", "calendar": [], "index_history": {}},
        "indices": [{"code": "000991"}],
    }
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(ind, "CACHE_PATH", path)

    result, meta = ind.get_industry_valuation_data_local()
    assert meta["status"] == "ok"
    assert result["indices"] == payload["indices"]


def test_industry_local_missing(tmp_path, monkeypatch):
    import ezquant.industry_valuation as ind

    monkeypatch.setattr(ind, "CACHE_PATH", tmp_path / "nope.json")
    result, meta = ind.get_industry_valuation_data_local()
    assert result is None
    assert meta["status"] == "missing"


# ============================================================
# 纯本地读取：韭圈儿
# ============================================================

def test_jiucaishuo_local_reads_cache(tmp_path, monkeypatch):
    import ezquant.jiucaishuo_live as jc

    path = tmp_path / "valuations.json"
    path.write_text(
        json.dumps({
            "fetched_at": "2026-12-12T10:00:00",
            "valuations": {"000300": {"pe": 13.0}},
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(jc, "VALUATION_CACHE_PATH", path)

    data, meta = jc.get_jiucaishuo_index_valuations_local()
    assert meta["status"] == "ok"
    assert data["000300"]["pe"] == 13.0


def test_jiucaishuo_local_missing(tmp_path, monkeypatch):
    import ezquant.jiucaishuo_live as jc

    monkeypatch.setattr(jc, "VALUATION_CACHE_PATH", tmp_path / "nope.json")
    data, meta = jc.get_jiucaishuo_index_valuations_local()
    assert data == {}
    assert meta["status"] == "missing"


def test_jiucaishuo_save_then_read(tmp_path, monkeypatch):
    import ezquant.jiucaishuo_live as jc

    monkeypatch.setattr(jc, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(jc, "VALUATION_CACHE_PATH", tmp_path / "v.json")

    jc.save_valuation_cache({"fetched_at": "x", "valuations": {"a": 1}})
    data, meta = jc.get_jiucaishuo_index_valuations_local()
    assert meta["status"] == "ok"
    assert data == {"a": 1}


# ============================================================
# 纯本地读取：蛋卷
# ============================================================

def test_danjuan_local_missing_returns_empty(tmp_path, monkeypatch):
    import ezquant.valuation as val

    monkeypatch.setattr(val, "DANJUAN_CACHE_PATH", tmp_path / "nope.json")
    frame = val.read_cached_snapshot_local()
    assert isinstance(frame, pd.DataFrame)
    assert frame.empty


def test_danjuan_save_then_read(tmp_path, monkeypatch):
    import ezquant.valuation as val

    monkeypatch.setattr(val, "DANJUAN_CACHE_DIR", tmp_path)
    monkeypatch.setattr(val, "DANJUAN_CACHE_PATH", tmp_path / "s.json")

    source = pd.DataFrame([{"index_code": "SH000300", "PE": 13.0}])
    val.save_snapshot_cache(source)

    frame = val.read_cached_snapshot_local()
    assert not frame.empty
    assert frame.loc[0, "index_code"] == "SH000300"


# ============================================================
# 更新状态文件
# ============================================================

def test_update_status_roundtrip(tmp_path, monkeypatch):
    sys_path = Path(r"D:\GithubProject\ezquant-lian")
    import sys
    if str(sys_path) not in sys.path:
        sys.path.insert(0, str(sys_path))

    from tools import update_local_cache as upd

    monkeypatch.setattr(upd, "OUTPUT", tmp_path)
    monkeypatch.setattr(upd, "STATUS_PATH", tmp_path / "cache_status.json")

    status = upd._load_status()
    assert status["modules"] == {}

    status["modules"]["flow"] = {"status": "ok", "data_until": "2026-12-11"}
    upd._save_status(status)

    reloaded = upd._load_status()
    assert reloaded["modules"]["flow"]["status"] == "ok"


def test_update_module_failure_isolation(tmp_path, monkeypatch):
    import sys
    sys_path = Path(r"D:\GithubProject\ezquant-lian")
    if str(sys_path) not in sys.path:
        sys.path.insert(0, str(sys_path))

    from tools import update_local_cache as upd

    monkeypatch.setattr(upd, "OUTPUT", tmp_path)
    monkeypatch.setattr(upd, "STATUS_PATH", tmp_path / "cache_status.json")

    def boom():
        raise RuntimeError("模拟模块失败")

    def ok():
        return {"status": "ok", "data_until": "2026-12-11", "detail": "ok"}

    monkeypatch.setitem(upd.MODULES, "flow", ("资金流", boom))
    monkeypatch.setitem(upd.MODULES, "macro", ("宏观", ok))

    rc = upd.main(["--only", "flow", "macro"])
    assert rc == 1  # 有失败

    status = json.loads(
        (tmp_path / "cache_status.json").read_text(encoding="utf-8")
    )
    assert status["modules"]["flow"]["status"] == "failed"
    assert status["modules"]["macro"]["status"] == "ok"
