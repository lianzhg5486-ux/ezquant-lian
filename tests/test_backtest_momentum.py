"""回归动量回测：次日开盘成交、资金计算、基准对齐与无未来函数。"""

import numpy as np
import pandas as pd
import pytest

from tech_analysis import backtest_momentum as bt


@pytest.fixture
def frame():
    dates = pd.bdate_range("2024-01-01", periods=8)
    close = [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0]
    return pd.DataFrame(
        {
            "Open": [10.0, 11.0, 12.0, 12.0, 14.0, 15.0, 16.0, 17.0],
            "High": [c + 1 for c in close],
            "Low": [c - 1 for c in close],
            "Close": close,
        },
        index=dates,
    )


@pytest.fixture
def stop_frame():
    """平价行情：第 4 日开盘买入价 100，止盈 110，止损 90。"""
    dates = pd.bdate_range("2024-01-01", periods=8)
    return pd.DataFrame(
        {"Open": [100.0] * 8, "High": [101.0] * 8,
         "Low": [99.0] * 8, "Close": [100.0] * 8},
        index=dates,
    )


def buy_only_scores(close, window):
    """仅在第 3 日收盘产生买入信号，之后不再有信号。"""
    values = np.full(len(close), np.nan)
    values[2] = 1.0
    return pd.Series(values, index=close.index)



def test_score_matches_web_regression_formula():
    close = pd.Series([100.0, 102.0, 105.0, 103.0, 110.0],
                      index=pd.bdate_range("2024-01-01", periods=5))
    score = bt.regression_momentum_scores(close, 3)
    assert np.isnan(score.iloc[:2]).all()

    ys = np.log(np.array([100.0, 102.0, 105.0]))
    x = np.arange(3, dtype=float)
    slope = ((x - x.mean()) * (ys - ys.mean())).sum() / ((x - x.mean()) ** 2).sum()
    pred = ys.mean() + slope * (x - x.mean())
    r2 = 1 - ((ys - pred) ** 2).sum() / ((ys - ys.mean()) ** 2).sum()
    expected = (np.exp(slope * 250) - 1) * r2
    assert score.iloc[2] == pytest.approx(expected)


def test_next_open_execution_and_cash_math(frame, monkeypatch):
    def fixed_scores(close, window):
        values = np.full(len(close), np.nan)
        values[2] = 1.0   # 第 3 日收盘看多 -> 第 4 日开盘买入
        values[3] = -1.0  # 第 4 日收盘看空 -> 第 5 日开盘卖出
        values[4] = 1.0   # 第 5 日收盘看多 -> 第 6 日开盘买入
        values[5] = -1.0  # 第 6 日收盘看空 -> 第 7 日开盘卖出
        return pd.Series(values, index=close.index)

    monkeypatch.setattr(bt, "regression_momentum_scores", fixed_scores)
    result = bt.run_backtest(frame, 3, start_index=2)
    trades = result["trades"]
    equity = result["equity"]

    assert trades["action"].tolist() == ["买入", "卖出", "买入", "卖出"]
    assert trades["date"].tolist() == list(frame.index[3:7])
    assert trades["price"].tolist() == [12.0, 14.0, 15.0, 16.0]

    # 第 3 日收盘仅有现金；第 4 日以开盘 12 元买入，收盘按 13 元估值。
    assert equity.loc[frame.index[2]] == pytest.approx(150_000.0)
    assert equity.loc[frame.index[3]] == pytest.approx(150_000 / 12 * 13)
    # 第 5 日以开盘 14 元卖出，当日不再持仓，资金等于卖出所得。
    assert equity.loc[frame.index[4]] == pytest.approx(150_000 / 12 * 14)
    assert trades.loc[1, "pnl"] == pytest.approx(150_000 / 12 * 14 - 150_000)
    assert equity.loc[frame.index[5]] == pytest.approx(175_000.0)
    assert equity.loc[frame.index[6]] == pytest.approx(175_000 / 15 * 16)
    # 最后一日无信号，保持空仓，资金不变。
    assert equity.loc[frame.index[7]] == pytest.approx(equity.loc[frame.index[6]])


def test_no_future_data_in_signal_and_execution(frame):
    full_score = bt.regression_momentum_scores(frame["Close"], 3)
    truncated_score = bt.regression_momentum_scores(frame["Close"].iloc[:5], 3)
    pd.testing.assert_series_equal(full_score.iloc[:5], truncated_score)

    base = bt.run_backtest(frame, 3, start_index=2)
    altered = frame.copy()
    altered.iloc[6:, altered.columns.get_loc("Open")] = 999.0
    altered.iloc[6:, altered.columns.get_loc("Close")] = 999.0
    changed = bt.run_backtest(altered, 3, start_index=2)

    pd.testing.assert_series_equal(
        base["equity"].loc[: frame.index[5]],
        changed["equity"].loc[: frame.index[5]],
    )
    base_trades = base["trades"].loc[base["trades"]["date"] <= frame.index[5]]
    changed_trades = changed["trades"].loc[changed["trades"]["date"] <= frame.index[5]]
    pd.testing.assert_frame_equal(base_trades, changed_trades)


def test_benchmark_aligned_at_initial_cash(frame):
    equity = bt.run_backtest(frame, 3, start_index=2)["equity"]
    benchmark = bt.buy_and_hold_benchmark(frame, equity.index)

    assert benchmark.iloc[0] == pytest.approx(bt.INITIAL_CASH)
    assert benchmark.iloc[-1] == pytest.approx(
        bt.INITIAL_CASH / frame["Close"].iloc[2] * frame["Close"].iloc[-1]
    )
    assert len(benchmark) == len(equity)


def test_two_strategies_are_independent_and_reproducible():
    cache = bt.load_index_cache()
    expected_first = pd.read_csv(bt.TECH_CACHE_DIR / f"{bt.SYMBOL}.csv")["date"].min()
    assert cache.index[0] == pd.to_datetime(expected_first)
    assert {"Open", "Close"}.issubset(cache.columns)

    start = max(bt.WINDOWS) - 1
    run_a = bt.run_backtest(cache, 60, start_index=start)
    run_b = bt.run_backtest(cache, 60, start_index=start)
    short = bt.run_backtest(cache, 25, start_index=start)

    pd.testing.assert_series_equal(run_a["equity"], run_b["equity"])
    pd.testing.assert_frame_equal(run_a["trades"], run_b["trades"])
    assert run_a["equity"].iloc[0] == pytest.approx(bt.INITIAL_CASH)
    assert short["equity"].iloc[0] == pytest.approx(bt.INITIAL_CASH)
    assert run_a["metrics"]["最终资金"] != pytest.approx(
        short["metrics"]["最终资金"]
    )
    entries = run_a["metrics"]["交易次数"]
    assert run_a["metrics"]["买卖笔数"] in (2 * entries, 2 * entries - 1)

    take_profit, stop_loss = bt.TP_SL[60]
    stopped = bt.run_backtest(
        cache, 60, start_index=start, take_profit=take_profit, stop_loss=stop_loss
    )
    assert stopped["metrics"]["止盈次数"] > 0
    assert stopped["metrics"]["止损次数"] > 0
    assert set(stopped["trades"]["reason"]).issubset({"买入", "止盈", "止损", "信号"})


def _stop_run(frame, monkeypatch, *changes):
    monkeypatch.setattr(bt, "regression_momentum_scores", buy_only_scores)
    altered = frame.copy()
    for column, row, value in changes:
        altered.iloc[row, altered.columns.get_loc(column)] = value
    return altered, bt.run_backtest(
        altered, 3, start_index=2, take_profit=0.10, stop_loss=-0.10
    )


def test_intraday_take_profit_and_stop_loss_prices(stop_frame, monkeypatch):
    up, up_result = _stop_run(stop_frame, monkeypatch, ("High", 4, 120.0))
    sells = up_result["trades"][up_result["trades"]["action"] == "卖出"]
    assert sells["date"].tolist() == [up.index[4]]
    assert sells["price"].iloc[0] == pytest.approx(110.0)  # 阈值价成交，非最高价 120
    assert sells["reason"].tolist() == ["止盈"]
    assert up_result["equity"].loc[up.index[4]] == pytest.approx(150_000 / 100 * 110)
    assert up_result["metrics"]["止盈次数"] == 1
    assert up_result["metrics"]["止损次数"] == 0

    down, down_result = _stop_run(stop_frame, monkeypatch, ("Low", 4, 80.0))
    sells = down_result["trades"][down_result["trades"]["action"] == "卖出"]
    assert sells["price"].iloc[0] == pytest.approx(90.0)  # 阈值价成交，非最低价 80
    assert sells["reason"].tolist() == ["止损"]
    assert down_result["metrics"]["止损次数"] == 1

    both, both_result = _stop_run(
        stop_frame, monkeypatch, ("High", 4, 120.0), ("Low", 4, 80.0)
    )
    sells = both_result["trades"][both_result["trades"]["action"] == "卖出"]
    assert sells["price"].iloc[0] == pytest.approx(90.0)  # 同日双向触及按止损优先
    assert sells["reason"].iloc[0] == "止损"
    assert both.index[4] == sells["date"].iloc[0]


def test_gap_beyond_threshold_fills_at_actual_open(stop_frame, monkeypatch):
    gap_up, up_result = _stop_run(stop_frame, monkeypatch, ("Open", 4, 130.0))
    sells = up_result["trades"][up_result["trades"]["action"] == "卖出"]
    assert sells["date"].tolist() == [gap_up.index[4]]
    assert sells["price"].iloc[0] == pytest.approx(130.0)  # 跳空高开：不按 110 成交
    assert sells["reason"].tolist() == ["止盈"]

    gap_down, down_result = _stop_run(stop_frame, monkeypatch, ("Open", 4, 80.0))
    sells = down_result["trades"][down_result["trades"]["action"] == "卖出"]
    assert sells["price"].iloc[0] == pytest.approx(80.0)  # 跳空低开：不按 90 成交
    assert sells["reason"].tolist() == ["止损"]


def test_momentum_signal_reenters_after_stop_exit(stop_frame, monkeypatch):
    def scores_with_reentry(close, window):
        values = buy_only_scores(close, window)
        values.iloc[4] = 1.0  # 止盈当日收盘仍看多，次日应重新买入
        return values

    monkeypatch.setattr(bt, "regression_momentum_scores", scores_with_reentry)
    frame = stop_frame.copy()
    frame.iloc[4, frame.columns.get_loc("High")] = 120.0
    result = bt.run_backtest(frame, 3, start_index=2, take_profit=0.10, stop_loss=-0.10)
    assert result["trades"]["action"].tolist() == ["买入", "卖出", "买入"]
    assert result["trades"]["date"].tolist() == list(frame.index[3:6])
    assert result["trades"]["reason"].tolist() == ["买入", "止盈", "买入"]
    assert result["trades"].loc[2, "price"] == pytest.approx(100.0)


def test_stop_logic_has_no_future_data(stop_frame, monkeypatch):
    frame, base = _stop_run(stop_frame, monkeypatch, ("High", 4, 120.0))
    altered = frame.copy()
    for column in ("Open", "High", "Low", "Close"):
        altered.iloc[5:, altered.columns.get_loc(column)] = 999.0
    monkeypatch.setattr(bt, "regression_momentum_scores", buy_only_scores)
    changed = bt.run_backtest(
        altered, 3, start_index=2, take_profit=0.10, stop_loss=-0.10
    )
    pd.testing.assert_series_equal(
        base["equity"].loc[: frame.index[4]], changed["equity"].loc[: frame.index[4]]
    )
    base_trades = base["trades"].loc[base["trades"]["date"] <= frame.index[4]]
    changed_trades = changed["trades"].loc[changed["trades"]["date"] <= frame.index[4]]
    pd.testing.assert_frame_equal(base_trades, changed_trades)
