"""ETF 资金规模口径专项测试（全部 mock / tmp_path，不联网、不碰真实 output）。

覆盖：
1. 规模公式 = NAV × Share / 1e8（时点存量，非流量、非累计）。
2. 历史一次性迁移：只用本地 Share/NAV 重算，不调用任何行情接口。
3. 增量更新：只补缺失日期，已有历史不被重复下载或改动。
4. 旧缓存（只有 Flow 列）在只读层用 Share×NAV 现场兜底计算规模。
5. 缺失份额/净值保留 NaN，不补零。
"""

import pandas as pd
import pytest

import ezquant.fundflow as ff
from ezquant.fundflow import (
    FLOW_CACHE_VERSION,
    _update_flow_cache,
    calc_scale,
    load_flow_board_pkl,
)


def _frame(dates, shares, navs):
    return pd.DataFrame(
        {"Share": shares, "NAV": navs},
        index=pd.Index(dates, name="Date"),
    )


# ============================================================
# 口径公式
# ============================================================


def test_calc_scale_formula_scalar_and_nan():
    assert calc_scale(1e8, 4.0) == pytest.approx(4.0)
    # 净值 0/负数按缺失处理
    assert pd.isna(calc_scale(1e8, 0.0))
    assert pd.isna(calc_scale(1e8, -1.0))
    # 份额或净值缺失 → NaN，不补零
    assert pd.isna(calc_scale(float("nan"), 4.0))


def test_scale_is_stock_not_cumulative(tmp_path):
    """相邻两日规模相同则规模序列不累积，末日规模=当日 NAV×Share。"""
    frame = _frame(
        ["2026-12-01", "2026-12-02"],
        [1e8, 1e8],
        [4.0, 4.0],
    )
    res = _update_flow_cache("510300", frame, cache_dir=tmp_path)
    assert res["Scale"].tolist() == pytest.approx([4.0, 4.0])
    # 不是 diff 口径（否则第二日会是 0）
    assert res.loc["2026-12-02", "Scale"] == pytest.approx(4.0)


# ============================================================
# 历史迁移：纯本地，不联网
# ============================================================


def test_migration_uses_only_local_share_nav(tmp_path, monkeypatch):
    """旧版 Flow 缓存迁移时，任何联网接口被调用都会失败。"""
    dates = ["2026-12-01", "2026-12-02", "2026-12-03"]

    def forbid(*_args, **_kwargs):
        raise AssertionError("历史迁移不允许调用任何联网接口")

    monkeypatch.setattr(ff, "_get_akshare", forbid)
    monkeypatch.setattr(ff, "get_etf_share", forbid)
    monkeypatch.setattr(ff, "get_etf_nav", forbid)

    old = pd.DataFrame(
        {
            "Share": [1e8, 2e8, 3e8],
            "NAV": [4.0, 5.0, 6.0],
            "Flow": [0.0, 0.0, 0.0],  # 旧流量列，故意全 0
        },
        index=pd.Index(dates, name="Date"),
    )
    old.attrs["flow_cache_version"] = 2
    path = tmp_path / "etf_daily" / "510300.pkl"
    path.parent.mkdir(parents=True)
    old.to_pickle(path)

    current = _frame(dates, [1e8, 2e8, 3e8], [4.0, 5.0, 6.0])
    result = _update_flow_cache("510300", current, cache_dir=tmp_path)

    assert list(result.columns) == ["Share", "NAV", "Scale"]
    assert result.attrs["flow_cache_version"] == FLOW_CACHE_VERSION
    assert result["Scale"].tolist() == pytest.approx([4.0, 10.0, 18.0])
    assert path.with_suffix(".pkl.bak").exists(), "迁移应产生安全备份"


def test_migration_preserves_original_share_nav(tmp_path):
    dates = ["2026-12-01", "2026-12-02"]
    old = pd.DataFrame(
        {
            "Share": [1e8, 2e8],
            "NAV": [4.0, 5.0],
            "Flow": [1.0, 2.0],
        },
        index=pd.Index(dates, name="Date"),
    )
    old.attrs["flow_cache_version"] = 2
    path = tmp_path / "etf_daily" / "510300.pkl"
    path.parent.mkdir(parents=True)
    old.to_pickle(path)

    current = _frame(dates, [1e8, 2e8], [4.0, 5.0])
    result = _update_flow_cache("510300", current, cache_dir=tmp_path)

    assert result["Share"].tolist() == pytest.approx([1e8, 2e8])
    assert result["NAV"].tolist() == pytest.approx([4.0, 5.0])


# ============================================================
# 增量更新：只补缺失日期
# ============================================================


def test_incremental_only_adds_missing_dates(tmp_path, monkeypatch):
    """本轮只有新日期时，历史规模不变，只计算新增日期。"""
    dates = ["2026-12-01", "2026-12-02"]
    frame = _frame(dates, [1e8, 2e8], [4.0, 5.0])
    first = _update_flow_cache("510300", frame, cache_dir=tmp_path)

    def forbid(*_args, **_kwargs):
        raise AssertionError("增量更新不应请求历史数据")

    monkeypatch.setattr(ff, "get_etf_share", forbid)
    monkeypatch.setattr(ff, "get_etf_nav", forbid)

    new = _frame(["2026-12-03"], [3e8], [6.0])
    second = _update_flow_cache("510300", new, cache_dir=tmp_path)

    assert len(second) == 3
    assert second.loc["2026-12-01", "Scale"] == first.loc["2026-12-01", "Scale"]
    assert second.loc["2026-12-02", "Scale"] == first.loc["2026-12-02", "Scale"]
    assert second.loc["2026-12-03", "Scale"] == pytest.approx(18.0)


# ============================================================
# 只读兜底 + 缺失处理
# ============================================================


def test_readonly_falls_back_to_local_scale_for_old_cache(tmp_path):
    """未迁移的旧 Flow 缓存，只读层用 Share×NAV 现场算规模，不写文件。"""
    old = pd.DataFrame(
        {
            "Share": [1e8],
            "NAV": [4.0],
            "Flow": [999.0],
        },
        index=pd.to_datetime(["2026-12-01"]),
    )
    path = tmp_path / "etf_daily" / "510300.pkl"
    path.parent.mkdir(parents=True)
    old.to_pickle(path)
    before = path.read_bytes()

    detail, _ = load_flow_board_pkl(
        etf_pool={"300ETF": "510300"}, cache_dir=tmp_path
    )

    assert detail.loc[pd.Timestamp("2026-12-01"), "300ETF"] == pytest.approx(4.0)
    assert path.read_bytes() == before, "只读兜底不得改写缓存"


def test_missing_nav_keeps_nan_not_zero(tmp_path):
    frame = _frame(["2026-12-01", "2026-12-02"], [1e8, 2e8], [4.0, 0.0])
    result = _update_flow_cache("510300", frame, cache_dir=tmp_path)
    assert pd.isna(result.loc["2026-12-02", "Scale"])
    assert not (result["Scale"] == 0).any()
