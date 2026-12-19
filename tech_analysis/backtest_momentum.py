"""创业板指回归动量策略回测（独立程序）。

标的仅 sh000300（沪深300），假设指数可直接买卖；仅保留 25 日动量策略，
以 150,000 元初始资金独立运行，并与同期买入持有基准对比。

回归动量公式与 ``web/index.html`` 中的 ``calcRegMomentum`` 完全一致：
对窗口内对数收盘价与交易日序号做线性回归，年化趋势收益率 = exp(slope*250)-1，
得分 = 年化趋势收益率 × R²。这里只做等价移植，不改变页面代码。

交易规则（严格无未来函数）：
- 第 t 日收盘后用 close[0..t] 计算得分；
- 得分 >= 0 时，第 t+1 日开盘买入并持有；得分 < 0 时，第 t+1 日开盘卖出空仓；
- 已在目标状态时不重复下单；成交价一律取次交易日开盘价。

可选止盈止损（不改变动量信号本身）：
- 以实际买入开盘价为基准，持仓收益达到阈值即卖出清仓；
- 开盘价已越过阈值（跳空）时按实际开盘价成交，不假设按阈值价成交；
- 开盘未越界而盘中最高/最低价触及阈值时按阈值价成交；同日双向均触及
  时按止损优先（保守口径）；原动量卖出信号仍按次日开盘价执行。

数据直接读取 ``output/index_data_tech_analysis/sh000300.csv`` 本地缓存，
不联网、不重复下载、不修改任何原始行情。

运行（项目任意目录均可）：
    python tech_analysis/backtest_momentum.py
    python -m tech_analysis.backtest_momentum

输出：
    output/momentum_backtest/equity_curves.csv   25日策略资金曲线（有/无止盈止损 + 基准）
    output/momentum_backtest/equity_curves.png   净值/盈利对比图
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tech_analysis.generate_data import OUTPUT_DIR as TECH_CACHE_DIR  # noqa: E402

SYMBOL = "sh000300"
INDEX_NAME = "沪深300"
INITIAL_CASH = 150_000.0
WINDOWS = (25,)
# 各窗口的止盈/止损阈值（持仓收益率，小数）；None 表示不启用，保留原始回测结果。
TP_SL = {25: (0.80, -0.04)}
WINDOW_COLORS = {25: "#a78bfa"}
TRADING_DAYS_PER_YEAR = 250
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output" / "momentum_backtest"


def load_index_cache(symbol: str = SYMBOL) -> pd.DataFrame:
    """读取本地行情 CSV，返回以日期为索引、含 Open/High/Low/Close 的 DataFrame。"""
    path = TECH_CACHE_DIR / f"{symbol}.csv"
    if not path.exists():
        raise FileNotFoundError(
            f"缺少 {symbol} 本地行情缓存：{path}。请先运行 tech_analysis/generate_data.py。"
        )
    frame = pd.read_csv(path)
    missing = {"date", "open", "high", "low", "close"} - set(frame.columns)
    if missing:
        raise ValueError(f"{symbol} 缓存缺少字段 {sorted(missing)}")

    frame["date"] = pd.to_datetime(frame["date"], errors="raise")
    frame = frame.set_index("date").sort_index()
    for column in ("open", "high", "low", "close"):
        frame[column] = pd.to_numeric(frame[column], errors="raise")
    rename = {"open": "Open", "high": "High", "low": "Low", "close": "Close"}
    return frame.rename(columns=rename)[list(rename.values())]


def regression_momentum_scores(close: pd.Series, window: int) -> pd.Series:
    """回归动量得分，口径与 web/index.html 的 calcRegMomentum 一致。

    窗口不足或价格非正时返回 NaN；得分与输入等长，前 window-1 个为 NaN。
    """
    if window < 2:
        raise ValueError("window 至少为 2")
    values = close.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    x = np.arange(window, dtype=float)
    x_mean = x.mean()
    denominator = float(((x - x_mean) ** 2).sum())

    for end in range(window - 1, len(values)):
        window_values = values[end - window + 1 : end + 1]
        if not np.all(np.isfinite(window_values)) or np.any(window_values <= 0):
            continue
        ys = np.log(window_values)
        y_mean = ys.mean()
        slope = float(((x - x_mean) * (ys - y_mean)).sum() / denominator)
        residual = ((ys - (y_mean + slope * (x - x_mean))) ** 2).sum()
        total = ((ys - y_mean) ** 2).sum()
        r2 = 0.0 if total == 0 else float(1 - residual / total)
        try:
            annual = math.exp(slope * TRADING_DAYS_PER_YEAR) - 1
        except OverflowError:
            annual = math.inf
        score = annual * r2
        out[end] = score if np.isfinite(score) else (math.inf if annual > 0 else 0.0)
    return pd.Series(out, index=close.index, name=f"regmom_{window}")


def performance_metrics(
    equity: pd.Series,
    trades: pd.DataFrame,
    initial_cash: float = INITIAL_CASH,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    take_profit_count: int = 0,
    stop_loss_count: int = 0,
) -> dict:
    """由逐日资金曲线与成交记录计算核心指标（胜率按已平仓 round trip 统计）。"""
    final = float(equity.iloc[-1])
    profit = final - initial_cash
    years = (len(equity) - 1) / periods_per_year
    annual = (
        (final / initial_cash) ** (1 / years) - 1
        if years > 0 and final > 0
        else float("nan")
    )
    max_drawdown = float((equity / equity.cummax() - 1).min())

    buys = trades[trades["action"] == "买入"] if not trades.empty else trades
    sells = trades[trades["action"] == "卖出"] if not trades.empty else trades
    win_rate = (
        float((sells["pnl"] > 0).sum() / len(sells)) if len(sells) else float("nan")
    )
    return {
        "最终资金": final,
        "累计盈利": profit,
        "累计收益率": profit / initial_cash,
        "年化收益率": annual,
        "最大回撤": max_drawdown,
        "胜率": win_rate,
        "交易次数": int(len(buys)),
        "买卖笔数": int(len(trades)),
        "止盈次数": int(take_profit_count),
        "止损次数": int(stop_loss_count),
    }


def run_backtest(
    frame: pd.DataFrame,
    window: int,
    initial_cash: float = INITIAL_CASH,
    start_index: int | None = None,
    take_profit: float | None = None,
    stop_loss: float | None = None,
) -> dict:
    """单套策略回测：收盘出信号，次交易日开盘成交；可选止盈止损。

    take_profit / stop_loss 为持仓收益率阈值（小数，止损为负）；两者均为 None
    时与原始无止盈止损回测完全一致。start_index 用于统一各策略起点。
    """
    close = frame["Close"].astype(float)
    open_price = frame["Open"].astype(float)
    if close.isna().any() or open_price.isna().any():
        raise ValueError("行情缓存存在缺失的开收盘价，无法回测")

    use_stops = take_profit is not None or stop_loss is not None
    high = low = None
    if use_stops:
        if "High" not in frame or "Low" not in frame:
            raise ValueError("启用止盈止损需要 High/Low 列")
        high, low = frame["High"].astype(float), frame["Low"].astype(float)
        if high.isna().any() or low.isna().any():
            raise ValueError("行情缓存存在缺失的最高/最低价，无法判断止盈止损")
        if take_profit is not None and take_profit <= 0:
            raise ValueError("止盈阈值必须为正")
        if stop_loss is not None and stop_loss >= 0:
            raise ValueError("止损阈值必须为负")

    score = regression_momentum_scores(close, window)
    first = window - 1 if start_index is None else int(start_index)
    if first < window - 1 or first >= len(close):
        raise ValueError(f"start_index 超出有效信号范围：{first}")

    dates = close.index
    cash = float(initial_cash)
    shares = 0.0
    entry_cost = 0.0
    entry_price = 0.0
    pending: str | None = None
    equity = pd.Series(np.nan, index=dates, dtype=float)
    trades: list[dict] = []
    take_profit_count = 0
    stop_loss_count = 0

    def sell(i: int, price: float, reason: str) -> None:
        nonlocal cash, shares, entry_cost, take_profit_count, stop_loss_count
        proceeds = shares * price
        trades.append(
            {"date": dates[i], "action": "卖出", "price": price,
             "amount": proceeds, "shares": shares, "pnl": proceeds - entry_cost,
             "reason": reason}
        )
        cash, shares, entry_cost = proceeds, 0.0, 0.0
        if reason == "止盈":
            take_profit_count += 1
        elif reason == "止损":
            stop_loss_count += 1

    for i in range(first, len(dates)):
        price = float(open_price.iloc[i])
        signal, pending = pending, None

        # 1) 动量买入信号：次交易日开盘成交，记录真实成交价作为止盈止损基准。
        if signal == "买入" and shares == 0:
            shares = cash / price
            entry_cost, entry_price, cash = cash, price, 0.0
            trades.append(
                {"date": dates[i], "action": "买入", "price": price,
                 "amount": entry_cost, "shares": shares, "pnl": np.nan,
                 "reason": "买入"}
            )

        # 2) 持仓退出判断：开盘跳空 -> 动量卖出信号 -> 盘中阈值触及。
        if shares > 0:
            tp_price = entry_price * (1 + take_profit) if take_profit is not None else None
            sl_price = entry_price * (1 + stop_loss) if stop_loss is not None else None
            if tp_price is not None and price >= tp_price:
                sell(i, price, "止盈")  # 跳空越过：按实际开盘价成交
            elif sl_price is not None and price <= sl_price:
                sell(i, price, "止损")  # 跳空越过：按实际开盘价成交
            elif signal == "卖出":
                sell(i, price, "信号")  # 原动量卖出信号仍在开盘执行
            else:
                # 仅使用当日已发生的盘中价格；双向触及按止损优先（保守口径）。
                if sl_price is not None and float(low.iloc[i]) <= sl_price:
                    sell(i, sl_price, "止损")
                elif tp_price is not None and float(high.iloc[i]) >= tp_price:
                    sell(i, tp_price, "止盈")

        # 3) 当日收盘计算持仓市值；随后才用当日及之前数据产生次日信号。
        equity.iloc[i] = cash + shares * float(close.iloc[i])
        current_score = score.iloc[i]
        if np.isfinite(current_score):
            pending = "买入" if current_score >= 0 else "卖出"

    equity = equity.dropna()
    trade_frame = pd.DataFrame(
        trades,
        columns=["date", "action", "price", "amount", "shares", "pnl", "reason"],
    )
    return {
        "window": window,
        "score": score,
        "equity": equity,
        "trades": trade_frame,
        "metrics": performance_metrics(
            equity, trade_frame, initial_cash,
            take_profit_count=take_profit_count, stop_loss_count=stop_loss_count,
        ),
        "take_profit_count": take_profit_count,
        "stop_loss_count": stop_loss_count,
    }


def buy_and_hold_benchmark(
    frame: pd.DataFrame, index: pd.Index, initial_cash: float = INITIAL_CASH
) -> pd.Series:
    """买入持有基准：起点收盘价投入全部资金，首日净值与策略同为 initial_cash。"""
    close = frame["Close"].astype(float).loc[index]
    units = initial_cash / float(close.iloc[0])
    return units * close


def _format_number(value: float, kind: str) -> str:
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return "—"
    if kind == "count":
        return str(int(value))
    if kind in ("累计收益率", "年化收益率", "最大回撤", "胜率"):
        return f"{value * 100:.2f}%"
    return f"{value:,.2f}"


def save_outputs(results: dict, benchmark: pd.Series) -> tuple[Path, Path]:
    """保存25日策略资金曲线及对比图。matplotlib 仅在实际出图时导入。"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    curve_specs = []
    for window in WINDOWS:
        color = WINDOW_COLORS[window]
        curve_specs.extend(
            [
                (f"{window}日策略资金（无止盈止损）",
                 results[(window, False)]["equity"], color, "-"),
                (f"{window}日策略资金（止盈止损）",
                 results[(window, True)]["equity"], color, "--"),
            ]
        )
    curve_specs.append(
        (f"{INDEX_NAME}买入持有资金", benchmark, "#8899aa", "-")
    )
    curves = pd.DataFrame(
        {name: series for name, series, _, _ in curve_specs}
    )
    curves.index.name = "date"
    csv_path = OUTPUT_DIR / "equity_curves.csv"
    curves.to_csv(csv_path, encoding="utf-8-sig", float_format="%.6f")

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(14, 7), dpi=120)
    for name, series, color, style in curve_specs:
        ax.plot(series.index, series, label=name, color=color,
                linestyle=style, linewidth=1.2)
    ax.axhline(INITIAL_CASH, color="#3a4a68", linewidth=0.8, linestyle=":")
    ax.set_title(f"{INDEX_NAME}（{SYMBOL}）回归动量策略回测 · 初始资金 150,000 元")
    ax.set_ylabel("账户资金（元）")
    ax.grid(alpha=0.25)
    ax.legend(loc="upper left", fontsize=9, ncol=2)
    fig.tight_layout()
    png_path = OUTPUT_DIR / "equity_curves.png"
    fig.savefig(png_path)
    plt.close(fig)
    return csv_path, png_path


def main() -> int:
    frame = load_index_cache()
    start_index = max(WINDOWS) - 1
    results = {}
    for window in WINDOWS:
        results[(window, False)] = run_backtest(frame, window, INITIAL_CASH, start_index)
        take_profit, stop_loss = TP_SL[window]
        results[(window, True)] = run_backtest(
            frame, window, INITIAL_CASH, start_index, take_profit, stop_loss
        )
    first_window = WINDOWS[0]
    benchmark = buy_and_hold_benchmark(
        frame, results[(first_window, False)]["equity"].index
    )

    equity = results[(first_window, False)]["equity"]
    print(f"标的：{INDEX_NAME}（{SYMBOL}）  本地缓存：{len(frame)} 个交易日")
    print(f"回测区间：{equity.index[0].date()} ~ {equity.index[-1].date()}（{len(equity)} 个交易日）")
    print("25日策略曲线统一从 150,000 元起算；信号次日开盘成交；止盈止损按实际成交价判断。\n")

    columns = []
    labels = []
    for window in WINDOWS:
        columns.extend([(window, False), (window, True)])
        labels.extend([f"{window}日 原策略", f"{window}日 止盈止损"])
    columns.append(None)
    labels.append("买入持有基准")
    header = ["指标"] + labels
    rows = [header]
    keys = ["最终资金", "累计盈利", "累计收益率", "年化收益率", "最大回撤",
            "胜率", "交易次数", "买卖笔数", "止盈次数", "止损次数"]
    benchmark_metrics = performance_metrics(benchmark, pd.DataFrame())
    for key in keys:
        kind = "count" if key in ("交易次数", "买卖笔数", "止盈次数", "止损次数") else key
        cells = [results[col]["metrics"][key] if col is not None else benchmark_metrics[key]
                 for col in columns]
        rows.append([key] + [_format_number(value, kind) for value in cells])
    width = [max(len(str(row[col])) for row in rows) for col in range(len(header))]
    for row in rows:
        print("  ".join(str(cell).rjust(width[i]) for i, cell in enumerate(row)))

    csv_path, png_path = save_outputs(results, benchmark)
    print(f"\n资金曲线：{csv_path}")
    print(f"对比图：{png_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
