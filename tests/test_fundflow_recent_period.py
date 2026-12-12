import pandas as pd

from ezquant.fundflow import (
    recent_flow_window,
    sort_interval_summary,
    summarize_recent_flow,
)


def test_recent_window_starts_at_latest_cumulative_peak_during_drawdown():
    flow = pd.Series(
        [1.0, 4.0, 3.0, -2.0, -3.0],
        index=pd.date_range("2026-01-01", periods=5),
    )

    window = recent_flow_window(flow)

    assert window.index[0] == flow.index[2]
    assert window.tolist() == [3.0, -2.0, -3.0]


def test_recent_window_starts_at_latest_cumulative_trough_during_recovery():
    flow = pd.Series(
        [1.0, 4.0, -2.0, -4.0, 1.0, 3.0],
        index=pd.date_range("2026-01-01", periods=6),
    )

    window = recent_flow_window(flow)

    assert window.index[0] == flow.index[3]
    assert window.tolist() == [-4.0, 1.0, 3.0]


def test_new_cumulative_high_or_low_uses_previous_opposite_extreme():
    rising = pd.Series([2.0, 3.0, 4.0])
    falling = pd.Series([-2.0, -3.0, -4.0])

    assert recent_flow_window(rising).tolist() == [2.0, 3.0, 4.0]
    assert recent_flow_window(falling).tolist() == [-2.0, -3.0, -4.0]


def test_recent_window_drops_missing_values_and_sorts_dates():
    dates = pd.to_datetime(["2026-01-03", "2026-01-01", "2026-01-02"])
    flow = pd.Series([2.0, 1.0, float("nan")], index=dates)

    window = recent_flow_window(flow)

    assert window.index.is_monotonic_increasing
    assert window.tolist() == [1.0, 2.0]


def test_empty_and_single_value_series_are_handled():
    assert recent_flow_window(pd.Series(dtype=float)).empty
    assert recent_flow_window(pd.Series([5.0])).tolist() == [5.0]


def test_summarize_recent_flow_reports_drawdown_and_recovery():
    index = pd.date_range("2026-01-01", periods=5)
    board = pd.DataFrame(
        {
            "回撤中": [1.0, 4.0, 3.0, -2.0, -3.0],
            "回升中": [1.0, -2.0, -3.0, 2.0, 2.0],
        },
        index=index,
    )

    summary = summarize_recent_flow(board).set_index("名称")

    assert summary.loc["回撤中", "区间起点"] == index[2]
    assert summary.loc["回撤中", "区间交易日数"] == 3
    assert summary.loc["回撤中", "区间累计资金流（亿元）"] == -2.0
    assert summary.loc["回撤中", "最新日资金流（亿元）"] == -3.0
    assert summary.loc["回撤中", "当前状态"] == "回撤（净流出）"

    assert summary.loc["回升中", "区间起点"] == index[2]
    assert summary.loc["回升中", "区间交易日数"] == 3
    assert summary.loc["回升中", "区间累计资金流（亿元）"] == 1.0
    assert summary.loc["回升中", "最新日资金流（亿元）"] == 2.0
    assert summary.loc["回升中", "当前状态"] == "回升（净流入）"


def test_summarize_recent_flow_skips_empty_columns():
    index = pd.date_range("2026-01-01", periods=2)
    board = pd.DataFrame(
        {
            "有数据": [1.0, 2.0],
            "空列": [float("nan"), float("nan")],
        },
        index=index,
    )

    summary = summarize_recent_flow(board)

    assert summary["名称"].tolist() == ["有数据"]


def test_summarize_recent_flow_handles_empty_board():
    summary = summarize_recent_flow(pd.DataFrame())

    assert summary.empty
    assert list(summary.columns) == [
        "名称",
        "区间起点",
        "区间交易日数",
        "区间累计资金流（亿元）",
        "最新日资金流（亿元）",
        "当前状态",
    ]


def _summary_rows():
    return pd.DataFrame(
        {
            "名称": ["A", "全部合计", "B", "C"],
            "区间起点": pd.to_datetime(["2026-01-01"] * 4),
            "区间交易日数": [1, 2, 3, 4],
            "区间累计资金流（亿元）": [-5.0, 10.0, 20.0, -1.0],
            "最新日资金流（亿元）": [0.0, 1.0, 2.0, 3.0],
            "当前状态": [
                "回撤（净流出）",
                "回升（净流入）",
                "回升（净流入）",
                "回撤（净流出）",
            ],
        }
    )


def test_sort_interval_summary_pins_total_first_and_sorts_by_flow():
    ordered = sort_interval_summary(
        _summary_rows(),
        pinned=("全部合计",),
    )

    assert ordered["名称"].tolist() == ["全部合计", "B", "C", "A"]
    assert ordered["区间累计资金流（亿元）"].tolist() == [
        10.0,
        20.0,
        -1.0,
        -5.0,
    ]


def test_sort_interval_summary_without_pinned_sorts_every_row():
    ordered = sort_interval_summary(_summary_rows())

    assert ordered["名称"].tolist() == ["B", "全部合计", "C", "A"]


def test_sort_interval_summary_handles_empty_input():
    ordered = sort_interval_summary(pd.DataFrame())

    assert ordered.empty
    assert "区间累计资金流（亿元）" in ordered.columns


def test_recent_window_ignores_tiny_pullback_after_new_high():
    """创新高后仅回落 0.11% 不应算作新的回撤起点。

    这是创业板 2026-12-07 的真实情形：累计值从 -881.9 一路涨到 793.3，
    次日只回落到 791.5，旧算法会错误地从 12-07 起算区间。
    """
    values = [-881.9]
    values += [0.0] * 20
    values += [1675.2]  # 抬升到 793.3 附近
    values += [-1.8]  # 只回落 1.8 亿

    flow = pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values)))
    window = recent_flow_window(flow)

    assert window.index[0] == flow.index[0]
    assert len(window) == len(flow)


def test_recent_window_still_starts_at_peak_on_meaningful_drawdown():
    """跌幅超过区间振幅 25% 时，仍应从峰值开始计算回撤。"""
    # 累计：0 -> 100 -> 40（回落 60%，远超 25%）
    values = [0.0, 100.0, -60.0]

    flow = pd.Series(values, index=pd.date_range("2026-01-01", periods=3))
    window = recent_flow_window(flow)

    assert window.index[0] == flow.index[1]
    assert window.tolist() == [100.0, -60.0]


def test_flow_leg_start_handles_flat_series():
    from ezquant.fundflow import _flow_leg_start

    assert _flow_leg_start([5.0, 5.0, 5.0], 0.0) in (0, 2)
    assert _flow_leg_start([5.0], 0.0) == 0
    assert _flow_leg_start([], 0.0) == 0