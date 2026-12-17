"""宽基分类池扩展 ETF 测试（创业板 / 创业板50 / 科创50 / 中证500 / 中证1000）。

全部使用 tmp_path 与 mock，不读写真实 output 缓存。
"""

import pandas as pd
import pytest

import ezquant.fundflow as ff
from ezquant.fundflow import (
    ALL_FLOW_ETF_POOL,
    CHINEXT50_EXTENDED_FLOW_ETF_POOL,
    CHINEXT50_FLOW_ETF_POOL,
    CHINEXT_EXTENDED_FLOW_ETF_POOL,
    CHINEXT_FLOW_ETF_POOL,
    CSI1000_EXTENDED_FLOW_ETF_POOL,
    CSI1000_FLOW_ETF_POOL,
    CSI500_EXTENDED_FLOW_ETF_POOL,
    CSI500_FLOW_ETF_POOL,
    FLOW_ETF_POOLS,
    HS300_FLOW_ETF_POOL,
    SSE50_FLOW_ETF_POOL,
    STAR50_EXTENDED_FLOW_ETF_POOL,
    STAR50_FLOW_ETF_POOL,
    _read_flow_pkl,
    build_flow_category_board,
    load_flow_board_pkl,
)

CHINEXT_NEW = ["159971", "159908"]
CHINEXT50_NEW = ["159681"]
STAR50_NEW = ["588940", "589360", "588870", "589850", "588460", "588950"]
CSI500_NEW = ["510510", "561550", "159820"]
CSI1000_NEW = ["159680"]
ALL_NEW = CHINEXT_NEW + CHINEXT50_NEW + STAR50_NEW + CSI500_NEW + CSI1000_NEW


# ============================================================
# 分类池数量
# ============================================================


def test_chinext_pool_gains_two():
    assert len(CHINEXT_EXTENDED_FLOW_ETF_POOL) == 2
    assert len(CHINEXT_FLOW_ETF_POOL) == 8
    for code in CHINEXT_NEW:
        assert CHINEXT_FLOW_ETF_POOL[f"创业板-{code}"] == code


def test_chinext50_pool_gains_one():
    assert len(CHINEXT50_EXTENDED_FLOW_ETF_POOL) == 1
    assert len(CHINEXT50_FLOW_ETF_POOL) == 3
    assert CHINEXT50_FLOW_ETF_POOL["创业板50-159681"] == "159681"


def test_star50_pool_gains_six():
    assert len(STAR50_EXTENDED_FLOW_ETF_POOL) == 6
    assert len(STAR50_FLOW_ETF_POOL) == 11
    for code in STAR50_NEW:
        assert STAR50_FLOW_ETF_POOL[f"科创50-{code}"] == code


def test_csi500_pool_gains_three():
    assert len(CSI500_EXTENDED_FLOW_ETF_POOL) == 3
    assert len(CSI500_FLOW_ETF_POOL) == 7
    for code in CSI500_NEW:
        assert CSI500_FLOW_ETF_POOL[f"中证500-{code}"] == code


def test_csi1000_pool_gains_one():
    assert len(CSI1000_EXTENDED_FLOW_ETF_POOL) == 1
    assert len(CSI1000_FLOW_ETF_POOL) == 6
    assert CSI1000_FLOW_ETF_POOL["中证1000-159680"] == "159680"


def test_sse50_pool_unchanged():
    assert len(SSE50_FLOW_ETF_POOL) == 2
    assert set(SSE50_FLOW_ETF_POOL.values()) == {"510050", "510100"}


def test_hs300_pool_unchanged():
    assert len(HS300_FLOW_ETF_POOL) == 14


def test_total_new_is_thirteen_without_duplicates():
    assert len(ALL_NEW) == 13
    assert len(set(ALL_NEW)) == 13

    values = list(ALL_FLOW_ETF_POOL.values())
    assert len(values) == len(set(values)), "总池存在重复代码"

    for code in ALL_NEW:
        assert code in values


def test_all_new_codes_land_in_expected_category():
    expected = {}
    for code in CHINEXT_NEW:
        expected[code] = "创业板"
    for code in CHINEXT50_NEW:
        expected[code] = "创业板50"
    for code in STAR50_NEW:
        expected[code] = "科创50"
    for code in CSI500_NEW:
        expected[code] = "中证500"
    for code in CSI1000_NEW:
        expected[code] = "中证1000"

    for code, category in expected.items():
        assert code in FLOW_ETF_POOLS[category].values(), code


def test_market_routing_matches_code_prefix():
    for code in STAR50_NEW + CSI500_NEW[:2]:
        assert ff._market_of(code) == "SH", code
    for code in CHINEXT_NEW + CHINEXT50_NEW + ["159820", "159680"]:
        assert ff._market_of(code) == "SZ", code


# ============================================================
# 采集 / 计算 / 缓存链路
# ============================================================


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    """隔离缓存目录并 mock 全部网络接口。"""
    dates = [
        d.strftime("%Y-%m-%d")
        for d in pd.bdate_range("2026-11-30", "2026-12-04")
    ]

    class FakeAk:
        def fund_etf_hist_sina(self, symbol):
            return pd.DataFrame({"date": dates})

        def fund_exchange_nav_hist_em(self, fund, start_date, end_date):
            days = pd.bdate_range(start_date, end_date)
            return pd.DataFrame(
                {"净值日期": days.strftime("%Y-%m-%d"), "单位净值": 2.0}
            )

        def fund_etf_scale_sse(self, **kwargs):
            raise AssertionError("应复用快照缓存，不应请求")

        def fund_scale_daily_szse(self, **kwargs):
            raise AssertionError("应复用月缓存，不应请求")

    monkeypatch.setattr(ff, "_get_akshare", lambda: FakeAk())
    monkeypatch.setattr(ff.time, "sleep", lambda _s: None)

    sh = [c for c in ALL_NEW if ff._market_of(c) == "SH"]
    sz = [c for c in ALL_NEW if ff._market_of(c) == "SZ"]

    sse_dir = tmp_path / "sse_daily"
    sse_dir.mkdir(parents=True)
    for date in dates:
        pd.DataFrame(
            [
                {"基金代码": code, "基金份额": 1000.0 + i}
                for i, code in enumerate(sh)
            ]
        ).to_pickle(sse_dir / f"{date}.pkl")

    szse_dir = tmp_path / "szse_monthly"
    szse_dir.mkdir(parents=True)
    for month in ("2026-11", "2026-12"):
        rows = [
            {"基金代码": code, "日期": date, "基金份额": 2000.0}
            for date in dates
            if date.startswith(month)
            for code in sz
        ]
        pd.DataFrame(rows).to_pickle(szse_dir / f"{month}.pkl")

    return tmp_path, dates


def test_each_new_etf_reaches_etf_daily_pkl(pipeline):
    cache_dir, dates = pipeline

    snapshots = ff.fetch_share_snapshots_sh(dates, cache_dir=cache_dir)
    sz_raw = ff.get_share_sz_raw(dates, cache_dir=cache_dir)

    for code in ALL_NEW:
        result = ff.calc_etf_flow(
            code,
            dates[:3],
            snapshots=snapshots,
            sz_raw=sz_raw,
            cache_dir=cache_dir,
        )

        assert list(result.columns) == ["Share", "NAV", "Scale"]
        assert (cache_dir / "etf_daily" / f"{code}.pkl").exists()
        assert (cache_dir / "nav" / f"{code}.pkl").exists()
        assert result["Scale"].notna().sum() >= 1


def test_new_etf_scale_uses_same_formula(pipeline):
    cache_dir, dates = pipeline
    snapshots = ff.fetch_share_snapshots_sh(dates, cache_dir=cache_dir)

    result = ff.calc_etf_flow(
        "510510", dates[:3], snapshots=snapshots, cache_dir=cache_dir
    )

    # 资金规模是时点存量：NAV × Share / 1e8，不需要前一交易日。
    expected = (
        result["NAV"].loc[dates[2]]
        * result["Share"].loc[dates[2]]
        / 1e8
    )
    assert result["Scale"].loc[dates[2]] == pytest.approx(expected)


def test_board_reads_new_etfs_from_pkl(pipeline):
    cache_dir, dates = pipeline
    snapshots = ff.fetch_share_snapshots_sh(dates, cache_dir=cache_dir)
    sz_raw = ff.get_share_sz_raw(dates, cache_dir=cache_dir)

    pool = {"创业板-159971": "159971", "科创50-588940": "588940"}
    for code in pool.values():
        ff.calc_etf_flow(
            code,
            dates[:3],
            snapshots=snapshots,
            sz_raw=sz_raw,
            cache_dir=cache_dir,
        )

    detail, status = load_flow_board_pkl(
        etf_pool=pool, cache_dir=cache_dir
    )

    assert set(detail.columns) == {"合计", "创业板-159971", "科创50-588940"}
    assert status["可用"].all()


def test_missing_new_etf_is_reported_not_faked(tmp_path):
    detail, status = load_flow_board_pkl(
        etf_pool={"创业板-159971": "159971"}, cache_dir=tmp_path
    )

    assert detail.empty
    assert status.loc[0, "可用"] == False  # noqa: E712
    assert "缺少" in status.loc[0, "原因"]


def test_category_board_includes_new_etfs(pipeline):
    cache_dir, dates = pipeline
    snapshots = ff.fetch_share_snapshots_sh(dates, cache_dir=cache_dir)
    sz_raw = ff.get_share_sz_raw(dates, cache_dir=cache_dir)

    pool = {"创业板-159971": "159971", "创业板-159908": "159908"}
    for code in pool.values():
        ff.calc_etf_flow(
            code,
            dates[:3],
            snapshots=snapshots,
            sz_raw=sz_raw,
            cache_dir=cache_dir,
        )

    detail, _ = load_flow_board_pkl(etf_pool=pool, cache_dir=cache_dir)
    category = build_flow_category_board(
        detail.drop(columns=["合计"], errors="ignore")
    )

    expected = detail["创业板-159971"] + detail["创业板-159908"]
    pd.testing.assert_series_equal(
        category["创业板"], expected.rename("创业板"), check_names=False
    )


def test_bak_is_not_loaded_for_new_etf(tmp_path):
    directory = tmp_path / "etf_daily"
    directory.mkdir(parents=True)
    pd.DataFrame(
        {
            "Share": [100.0],
            "NAV": [4.0],
            "Flow": [9.9],
        },
        index=pd.to_datetime(["2026-12-01"]),
    ).to_pickle(directory / "588940.pkl.bak")

    frame, reason = _read_flow_pkl("588940", cache_dir=tmp_path)

    assert frame is None
    assert "缺少" in reason


def test_existing_pkl_untouched_by_reading(pipeline):
    cache_dir, dates = pipeline
    snapshots = ff.fetch_share_snapshots_sh(dates, cache_dir=cache_dir)

    ff.calc_etf_flow(
        "159971", dates[:3], snapshots=snapshots, cache_dir=cache_dir
    )
    path = cache_dir / "etf_daily" / "159971.pkl"
    before = (path.stat().st_mtime_ns, path.read_bytes())

    load_flow_board_pkl(
        etf_pool={"创业板-159971": "159971"}, cache_dir=cache_dir
    )

    assert (path.stat().st_mtime_ns, path.read_bytes()) == before
