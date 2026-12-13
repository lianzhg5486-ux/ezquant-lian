"""创业板指数行情与技术指标看板。

运行：streamlit run tech_analysis/index_board.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from tech_analysis.signals import tech_signals

SYMBOL = "sz399006"
INDEX_NAME = "创业板指"
CACHE_FILE = ROOT / "output" / "index_data_tech_analysis" / f"{SYMBOL}.csv"
UP_COLOR = "#E53935"
DOWN_COLOR = "#00A86B"
GRID_COLOR = "#E9EDF2"
PERIODS = {
    "近3个月": 3,
    "近6个月": 6,
    "近1年": 12,
    "近3年": 36,
    "全部": None,
}

st.set_page_config(
    page_title=f"{INDEX_NAME}行情看板",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_data(show_spinner=False)
def load_cache(path: str, modified_ns: int) -> pd.DataFrame:
    del modified_ns
    frame = pd.read_csv(path)
    required = {
        "date",
        "open",
        "close",
        "high",
        "low",
        "volume",
        "cci",
    }
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"指数缓存缺少字段：{missing}。请先运行 generate_data.py 更新缓存。")

    frame["date"] = pd.to_datetime(frame["date"], errors="raise")
    frame = frame.set_index("date").sort_index()
    for column in ("open", "close", "high", "low", "volume", "cci"):
        frame[column] = pd.to_numeric(frame[column], errors="raise")
    frame = frame.rename(
        columns={
            "open": "Open",
            "close": "Close",
            "high": "High",
            "low": "Low",
            "volume": "Volume",
            "cci": "CCI60",
        }
    )
    return frame


def _format_value(value, suffix: str = "") -> str:
    if pd.isna(value):
        return "—"
    return f"{value:,.2f}{suffix}"


def _visible_frame(frame: pd.DataFrame, period_months: int | None) -> pd.DataFrame:
    if period_months is None or frame.empty:
        return frame
    start = frame.index[-1] - pd.DateOffset(months=period_months)
    return frame.loc[frame.index >= start]


def _render_board(frame: pd.DataFrame, visible: pd.DataFrame) -> None:
    latest = frame.iloc[-1]
    previous_close = frame["Close"].iloc[-2] if len(frame) > 1 else float("nan")
    change_pct = (
        (latest["Close"] / previous_close - 1) * 100
        if pd.notna(previous_close) and previous_close != 0
        else float("nan")
    )
    signals = tech_signals(frame)
    dates = visible.index.strftime("%Y-%m-%d")

    metric_columns = st.columns(6)
    metric_columns[0].metric("最新收盘", _format_value(latest["Close"]))
    metric_columns[1].metric(
        "涨跌幅",
        _format_value(change_pct, "%"),
        help="相对上一个缓存交易日收盘价",
    )
    metric_columns[2].metric("MA20", _format_value(signals["MA20"].iloc[-1]))
    metric_columns[3].metric("MACD", _format_value(signals["macd"].iloc[-1]))
    metric_columns[4].metric("RSI(14)", _format_value(signals["RSI14"].iloc[-1]))
    metric_columns[5].metric("CCI(60)", _format_value(latest["CCI60"]))

    chart = make_subplots(
        rows=5,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.035,
        row_heights=[0.40, 0.15, 0.19, 0.13, 0.13],
        subplot_titles=("K线与均线/布林带", "成交量", "MACD", "RSI(14)", "CCI(60)"),
    )
    chart.add_trace(
        go.Candlestick(
            x=dates,
            open=visible["Open"],
            high=visible["High"],
            low=visible["Low"],
            close=visible["Close"],
            name="K线",
            increasing_line_color=UP_COLOR,
            decreasing_line_color=DOWN_COLOR,
            increasing_fillcolor=UP_COLOR,
            decreasing_fillcolor=DOWN_COLOR,
        ),
        row=1,
        col=1,
    )
    for column, color in (
        ("MA5", "#F59E0B"),
        ("MA20", "#2563EB"),
        ("MA60", "#8B5CF6"),
    ):
        chart.add_trace(
            go.Scatter(
                x=dates,
                y=signals.loc[visible.index, column],
                mode="lines",
                name=column,
                line={"color": color, "width": 1.3},
            ),
            row=1,
            col=1,
        )

    for column, name, color in (
        ("boll_upper", "布林上轨", "#98A2B3"),
        ("boll_mid", "布林中轨", "#06B6D4"),
        ("boll_lower", "布林下轨", "#98A2B3"),
    ):
        chart.add_trace(
            go.Scatter(
                x=dates,
                y=signals.loc[visible.index, column],
                mode="lines",
                name=name,
                line={"color": color, "width": 1},
            ),
            row=1,
            col=1,
        )

    volume_colors = [
        UP_COLOR if close >= open_ else DOWN_COLOR
        for open_, close in zip(visible["Open"], visible["Close"])
    ]
    chart.add_trace(
        go.Bar(
            x=dates,
            y=visible["Volume"],
            name="成交量",
            marker_color=volume_colors,
            marker_line_width=0,
        ),
        row=2,
        col=1,
    )

    macd_values = signals.loc[visible.index, "macd"]
    chart.add_trace(
        go.Bar(
            x=dates,
            y=macd_values,
            name="MACD柱",
            marker_color=[
                UP_COLOR if value >= 0 else DOWN_COLOR for value in macd_values
            ],
            marker_line_width=0,
        ),
        row=3,
        col=1,
    )
    for column, color in (("dif", "#2563EB"), ("dea", "#F59E0B")):
        chart.add_trace(
            go.Scatter(
                x=dates,
                y=signals.loc[visible.index, column],
                mode="lines",
                name=column.upper(),
                line={"color": color, "width": 1.2},
            ),
            row=3,
            col=1,
        )

    chart.add_trace(
        go.Scatter(
            x=dates,
            y=signals.loc[visible.index, "RSI14"],
            mode="lines",
            name="RSI(14)",
            line={"color": "#7C3AED", "width": 1.3},
        ),
        row=4,
        col=1,
    )
    chart.add_trace(
        go.Scatter(
            x=dates,
            y=visible["CCI60"],
            mode="lines",
            name="CCI(60)",
            line={"color": "#0891B2", "width": 1.3},
        ),
        row=5,
        col=1,
    )
    for row, level in ((4, 70), (4, 30), (5, 100), (5, 0), (5, -100)):
        chart.add_hline(
            y=level,
            row=row,
            col=1,
            line={"color": GRID_COLOR, "dash": "dash", "width": 1},
        )

    chart.update_layout(
        title=f"{INDEX_NAME}（{SYMBOL}）K线走势",
        template="plotly_white",
        height=1120,
        hovermode="x unified",
        margin={"l": 24, "r": 24, "t": 72, "b": 24},
        legend={"orientation": "h", "y": 1.03, "x": 0},
        xaxis_rangeslider_visible=False,
        barmode="overlay",
    )
    chart.update_yaxes(title_text="指数点位", gridcolor=GRID_COLOR, row=1, col=1)
    chart.update_yaxes(title_text="成交量（股）", gridcolor=GRID_COLOR, row=2, col=1)
    chart.update_yaxes(title_text="MACD", gridcolor=GRID_COLOR, row=3, col=1)
    chart.update_yaxes(title_text="RSI", range=[0, 100], gridcolor=GRID_COLOR, row=4, col=1)
    chart.update_yaxes(title_text="CCI", gridcolor=GRID_COLOR, row=5, col=1)
    chart.update_xaxes(type="category", showgrid=False)
    st.plotly_chart(
        chart,
        use_container_width=True,
        config={"displaylogo": False},
    )


def main() -> None:
    st.title("创业板指数行情看板")
    st.caption(f"数据来自本地腾讯行情缓存 · {SYMBOL}")

    with st.sidebar:
        st.header(INDEX_NAME)
        period_label = st.selectbox("显示区间", tuple(PERIODS), index=2)

    if not CACHE_FILE.exists():
        st.error(f"找不到本地缓存：{CACHE_FILE}。请先运行 `python -m tech_analysis.generate_data`。")
        st.stop()

    frame = load_cache(str(CACHE_FILE), CACHE_FILE.stat().st_mtime_ns)
    if frame.empty:
        st.error("创业板指缓存为空，暂时无法绘图。")
        st.stop()

    visible = _visible_frame(frame, PERIODS[period_label])
    _render_board(frame, visible)


if __name__ == "__main__":
    main()