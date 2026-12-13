"""验证新增 ETF 完整接入原有资金流链路（全部 mock，不联网、不碰真实 output）。"""

import pandas as pd
import pytest

import ezquant.fundflow as ff


NEW_CODES = [
    "515380", "515390", "510350", "159925",
    "515660", "159673", "159300", "510380",
]


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """把缓存目录隔离到 tmp_path，并 mock 掉所有网络接口。"""
    calls = {"sse": [], "szse": [], "nav": []}

    class FakeAk:
        def fund_etf_hist_sina(self, symbol):
            dates = pd.bdate_range("2026-11-30", "2026-12-04")
            return pd.DataFrame({"date": dates.strftime("%Y-%m-%d")})

        def fund_exchange_nav_hist_em(self, fund, start_date, end_date):
            calls["nav"].append(fund)
            days = pd.bdate_range(start_date, end_date)
            return pd.DataFrame(
                {"净值日期": days.strftime("%Y-%m-%d"), "单位净值": 1.5}
            )

        def fund_etf_scale_sse(self, **kwargs):
            calls["sse"].append(kwargs.get("date"))
            raise AssertionError("应由快照缓存提供，不应请求")

        def fund_scale_daily_szse(self, **kwargs):
            calls["szse"].append(kwargs)
            raise AssertionError("应由月缓存提供，不应请求")

    monkeypatch.setattr(ff, "_get_akshare", lambda: FakeAk())
    monkeypatch.setattr(ff.time, "sleep", lambda _s: None)

    # 上交所：为每个交易日预置快照缓存（含新增标的）
    sse_dir = tmp_path / "sse_daily"
    sse_dir.mkdir(parents=True)
    dates = [
        d.strftime("%Y-%m-%d")
        for d in pd.bdate_range("2026-11-30", "2026-12-04")
    ]
    for date in dates:
        rows = [
            {"基金代码": code, "基金份额": 1000.0 + i}
            for i, code in enumerate(["510300", "510310", "515380", "515390",
                                      "510350", "515660", "510380"])
        ]
        pd.DataFrame(rows).to_pickle(sse_dir / f"{date}.pkl")

    # 深交所：为 2026-11 / 2026-12 预置月度缓存（含新增标的）
    szse_dir = tmp_path / "szse_monthly"
    szse_dir.mkdir(parents=True)
    for month in ("2026-11", "2026-12"):
        rows = []
        for date in dates:
            if not date.startswith(month):
                continue
            for code in ("159919", "159925", "159673", "159300"):
                rows.append(
                    {"基金代码": code, "日期": date, "基金份额": 2000.0}
                )
        pd.DataFrame(rows).to_pickle(szse_dir / f"{month}.pkl")

    return tmp_path, calls


def test_new_etfs_use_same_share_nav_and_cache_pipeline(isolated):
    cache_dir, calls = isolated

    result = ff.calc_etf_flow(
        "515380",
        ["2026-11-28", "2026-12-01", "2026-12-02"],
        cache_dir=cache_dir,
    )

    # 走的是原有份额 / NAV / 资金流缓存三件套
    assert (cache_dir / "etf_daily" / "515380.pkl").exists()
    assert (cache_dir / "nav" / "515380.pkl").exists()
    assert list(result.columns) == ["Share", "NAV", "Flow"]
    assert calls["nav"] == ["515380"]


def test_sh_and_sz_new_etfs_both_resolve_market(isolated):
    cache_dir, _ = isolated

    assert ff._market_of("515380") == "SH"
    assert ff._market_of("159925") == "SZ"

    # 显式传入隔离目录的上交所快照与深交所原始表，避免回落到真实缓存。
    dates = ["2026-12-01"]
    snapshots = ff.fetch_share_snapshots_sh(dates, cache_dir=cache_dir)
    sz_raw = ff.get_share_sz_raw(dates, cache_dir=cache_dir)

    sh = ff.calc_etf_flow(
        "510350", dates, snapshots=snapshots, cache_dir=cache_dir
    )
    sz = ff.calc_etf_flow(
        "159673", dates, sz_raw=sz_raw, cache_dir=cache_dir
    )

    # 上交所快照里 510350 排第 5 位（index=4），份额 = 1000 + 4
    assert sh.loc["2026-12-01", "Share"] == pytest.approx(1004.0)
    assert sz.loc["2026-12-01", "Share"] == pytest.approx(2000.0)


def test_flow_formula_identical_to_original_etfs(isolated):
    cache_dir, _ = isolated

    for code in ("510300", "515380"):
        result = ff.calc_etf_flow(
            code,
            ["2026-12-01", "2026-12-02"],
            cache_dir=cache_dir,
        )
        share = result["Share"]
        nav = result["NAV"]
        expected = (share.loc["2026-12-02"] - share.loc["2026-12-01"]) * (
            nav.loc["2026-12-02"]
        ) / 1e8
        assert result.loc["2026-12-02", "Flow"] == pytest.approx(expected)


def test_board_includes_new_etfs_and_category_total(isolated):
    cache_dir, _ = isolated

    pool = {
        "300ETF": "510300",
        "沪深300-515380": "515380",
        "沪深300-159925": "159925",
    }
    board = ff.get_flow_board(
        etf_pool=pool,
        start="2026-12-01",
        end="2026-12-02",
        cache_dir=cache_dir,
    )

    assert "沪深300-515380" in board.columns
    assert "沪深300-159925" in board.columns
    assert "合计" in board.columns

    category = ff.build_flow_category_board(
        board.drop(columns=["合计"], errors="ignore")
    )
    assert "沪深300" in category.columns


def test_failed_new_etf_does_not_break_others(isolated, monkeypatch):
    cache_dir, _ = isolated

    original_calc = ff.calc_etf_flow

    def flaky(code, dates, **kwargs):
        if code == "515380":
            raise RuntimeError("模拟采集失败")
        return original_calc(code, dates, **kwargs)

    monkeypatch.setattr(ff, "calc_etf_flow", flaky)

    board = ff.get_flow_board(
        etf_pool={"300ETF": "510300", "沪深300-515380": "515380"},
        start="2026-12-01",
        end="2026-12-02",
        cache_dir=cache_dir,
    )

    # 失败列全 NaN，成功列正常
    assert board["沪深300-515380"].isna().all()
    assert board["300ETF"].notna().any()

    # 覆盖度明确标记不完整，不会被当成完整总额
    coverage = ff.flow_coverage(board).set_index("名称")
    assert coverage.loc["沪深300", "完整"] == False  # noqa: E712
    assert coverage.loc["沪深300", "已覆盖"] == 1
