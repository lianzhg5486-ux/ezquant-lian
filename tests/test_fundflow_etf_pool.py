"""ETF 资金流监控池配置测试。

只校验池子配置本身，不发起网络请求，不触碰真实 output/。
"""

import pandas as pd
import pytest

import ezquant.fundflow as ff


# ============================================================
# 池子结构
# ============================================================

EXPECTED_COUNTS = {
    "沪深300": 14,
    "中证A500": 20,
    "创业板": 8,
    "创业板50": 3,
    "科创50": 11,
    "上证50": 2,
    "中证500": 7,
    "中证1000": 6,
}

# 扩容前已纳入池中的 38 只，必须原样保留。
ORIGINAL_CODES = [
    # 沪深300
    "510300", "510310", "510330", "159919", "515330", "510360",
    # 中证A500
    "563360", "159352", "159338", "159361",
    "512050", "563800", "159351", "563220",
    # 创业板
    "159915", "159952", "159977", "159948", "159957", "159205",
    # 创业板50
    "159949", "159682",
    # 科创50
    "588000", "588080", "588060", "588050", "588090",
    # 上证50
    "510050", "510100",
    # 中证500
    "510500", "159922", "512500", "510580",
    # 中证1000
    "512100", "159845", "560010", "159633", "159629",
]

# 本次扩容新增的 33 只（规模 > 10 亿元）。
ADDED_CODES = [
    # 沪深300
    "515380", "515390", "510350", "159925",
    "515660", "159673", "159300", "510380",
    # 中证A500
    "560610", "159353", "560530", "560510",
    "159339", "159362", "563880", "159360",
    "159357", "512020", "159215", "159358",
    # 创业板
    "159971", "159908",
    # 创业板50
    "159681",
    # 科创50
    "588940", "589360", "588870", "589850", "588460", "588950",
    # 中证500
    "510510", "561550", "159820",
    # 中证1000
    "159680",
]


def test_pool_has_eight_categories():
    assert len(ff.FLOW_ETF_POOLS) == 8
    assert set(ff.FLOW_ETF_POOLS) == set(EXPECTED_COUNTS)


@pytest.mark.parametrize("category,count", EXPECTED_COUNTS.items())
def test_category_size(category, count):
    assert len(ff.FLOW_ETF_POOLS[category]) == count


def test_total_etf_count_is_71():
    total = sum(len(pool) for pool in ff.FLOW_ETF_POOLS.values())
    assert total == 71
    assert len(ff.ALL_FLOW_ETF_POOL) == 71


def test_no_duplicate_codes():
    codes = list(ff.ALL_FLOW_ETF_POOL.values())
    assert len(codes) == len(set(codes))


def test_original_38_codes_kept():
    codes = set(ff.ALL_FLOW_ETF_POOL.values())
    missing = set(ORIGINAL_CODES) - codes
    assert not missing, f"原有 ETF 丢失：{sorted(missing)}"


def test_added_33_codes_present():
    codes = set(ff.ALL_FLOW_ETF_POOL.values())
    missing = set(ADDED_CODES) - codes
    assert not missing, f"新增 ETF 未加入：{sorted(missing)}"
    assert len(ADDED_CODES) == 33


def test_added_codes_in_expected_category():
    expected = {
        "沪深300": ["515380", "515390", "510350", "159925",
                    "515660", "159673", "159300", "510380"],
        "中证A500": ["560610", "159353", "560530", "560510",
                     "159339", "159362", "563880", "159360",
                     "159357", "512020", "159215", "159358"],
        "创业板": ["159971", "159908"],
        "创业板50": ["159681"],
        "科创50": ["588940", "589360", "588870",
                   "589850", "588460", "588950"],
        "上证50": [],
        "中证500": ["510510", "561550", "159820"],
        "中证1000": ["159680"],
    }
    for category, codes in expected.items():
        pool_codes = set(ff.FLOW_ETF_POOLS[category].values())
        for code in codes:
            assert code in pool_codes, f"{code} 不在 {category} 分类中"


def test_pool_has_no_extra_codes():
    codes = set(ff.ALL_FLOW_ETF_POOL.values())
    allowed = set(ORIGINAL_CODES) | set(ADDED_CODES)
    assert codes == allowed


def test_every_etf_maps_to_one_category():
    seen = {}
    for category, pool in ff.FLOW_ETF_POOLS.items():
        for name, code in pool.items():
            assert code not in seen, f"{code} 同时出现在 {seen.get(code)} 和 {category}"
            seen[code] = category
    assert len(seen) == 71


def test_pool_names_are_unique():
    names = list(ff.ALL_FLOW_ETF_POOL)
    assert len(names) == len(set(names))


# ============================================================
# 新增 ETF 能进入资金流计算流程（mock 数据，不联网）
# ============================================================

def test_new_etf_flows_through_share_and_flow_cache(tmp_path, monkeypatch):
    """新增 ETF 在无缓存时能自动建立份额缓存并计算资金流。"""
    code = "159680"
    dates = ["2026-12-01", "2026-12-02", "2026-12-03"]
    shares = {d: 1.0e9 + i * 1.0e8 for i, d in enumerate(dates)}

    # 让份额读取走 mock，不触发任何网络请求。
    def fake_share_history(c, ds, exchange=None, cache_dir=None):
        assert c == code
        return pd.Series(
            [shares.get(d, float("nan")) for d in ds],
            index=list(ds),
            name="基金份额",
        )

    monkeypatch.setattr(ff, "get_share_history", fake_share_history)

    frame = pd.DataFrame(
        {"Share": [shares[d] for d in dates],
         "NAV": [1.5, 1.6, 1.7]},
        index=dates,
    )

    merged = ff._update_flow_cache(code, frame, cache_dir=tmp_path)

    cache_path = tmp_path / "etf_daily" / f"{code}.pkl"
    assert cache_path.exists(), "新增 ETF 应自动创建资金流缓存"

    assert "Flow" in merged.columns
    # 资金流 = (当日份额 - 前一日份额) * 当日净值 / 1e8
    expected = (1.1e9 - 1.0e9) * 1.6 / 1e8
    assert merged.loc["2026-12-02", "Flow"] == pytest.approx(expected)

    # 缓存可再次读回，结构未变。
    reloaded = pd.read_pickle(cache_path)
    assert list(reloaded.columns)[:3] == ["Share", "NAV", "Flow"]
    assert len(reloaded) == 3


def test_new_etf_without_data_keeps_flow_nan(tmp_path, monkeypatch):
    """份额缺失时资金流保持 NaN，绝不填 0。"""
    monkeypatch.setattr(
        ff, "get_share_history",
        lambda c, ds, exchange=None, cache_dir=None: pd.Series(
            [float("nan")] * len(ds), index=list(ds), name="基金份额"
        ),
    )

    frame = pd.DataFrame(
        {"Share": [float("nan")], "NAV": [1.5]},
        index=["2026-12-01"],
    )
    merged = ff._update_flow_cache("159680", frame, cache_dir=tmp_path)

    # 全部为缺失值时不应产生有效资金流，也不能被填成 0。
    assert merged["Flow"].isna().all()
    assert not (merged["Flow"] == 0).any()

    cache_path = tmp_path / "etf_daily" / "159680.pkl"
    if cache_path.exists():
        reloaded = pd.read_pickle(cache_path)
        assert reloaded["Flow"].isna().all()
        assert not (reloaded["Flow"] == 0).any()


def test_new_etf_full_chain_uses_existing_cache_layout(tmp_path, monkeypatch):
    """新增沪市/深市 ETF 走通「份额 → NAV → 资金流」并写入原有缓存目录。"""
    dates = ["2026-12-01", "2026-12-02", "2026-12-03"]
    shares = {
        "515380": [1.0e10, 1.1e10, 1.2e10],
        "159680": [5.0e9, 5.2e9, 5.4e9],
    }
    navs = [1.0, 1.1, 1.2]

    monkeypatch.setattr(
        ff, "_get_trading_days_range", lambda start, end=None: list(dates)
    )

    def fake_sse(date):
        index = dates.index(
            f"{date[:4]}-{date[4:6]}-{date[6:]}"
        )
        return pd.DataFrame(
            [
                ["515380", "A500ETF", shares["515380"][index]],
                ["510300", "300ETF", 9.0e9],
            ],
            columns=["基金代码", "基金简称", "基金份额"],
        )

    def fake_szse(**kwargs):
        rows = []
        for i, date in enumerate(dates):
            for code in ("159680", "159915"):
                value = shares[code][i] if code in shares else 3.0e9
                rows.append([date, code, f"ETF-{code}", value])
        return pd.DataFrame(
            rows, columns=["日期", "基金代码", "基金简称", "基金份额"]
        )

    def fake_nav(fund, start_date, end_date):
        return pd.DataFrame(
            {"净值日期": list(dates), "单位净值": list(navs)}
        )

    monkeypatch.setattr("akshare.fund_etf_scale_sse", fake_sse)
    monkeypatch.setattr("akshare.fund_scale_daily_szse", fake_szse)
    monkeypatch.setattr(
        "akshare.fund_exchange_nav_hist_em", fake_nav
    )
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    board = ff.get_flow_board(
        etf_pool={"A500-515380": "515380", "CSI1000-159680": "159680"},
        start=dates[0],
        include_total=False,
        cache_dir=tmp_path,
    )

    # 份额缓存进入原有目录，格式与老 ETF 一致。
    assert (tmp_path / "sse_etf" / "515380.pkl").exists()
    assert (tmp_path / "szse_etf" / "159680.pkl").exists()
    assert list(pd.read_pickle(
        tmp_path / "sse_etf" / "515380.pkl"
    ).columns) == ["Share"]
    assert (tmp_path / "nav" / "515380.pkl").exists()
    assert (tmp_path / "etf_daily" / "159680.pkl").exists()

    # 资金流口径不变：(当日份额 - 前一日份额) * 当日净值 / 1e8
    expected_sh = (1.1e10 - 1.0e10) * navs[1] / 1e8
    assert board.loc["2026-12-02", "A500-515380"] == pytest.approx(expected_sh)

    expected_sz = (5.2e9 - 5.0e9) * navs[1] / 1e8
    assert board.loc["2026-12-02", "CSI1000-159680"] == pytest.approx(expected_sz)
    assert board.attrs["flow_integrity"]["complete"] is True
