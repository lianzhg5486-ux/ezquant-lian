
"""宽基 ETF 资金流交互看板

运行：
    streamlit run examples/observation/fundflow_dashboard.py
"""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import pandas as pd
import numpy as np
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from ezquant.fundflow import (
    ALL_FLOW_ETF_POOL,
    FLOW_ETF_POOLS,
    DEFAULT_START,
    get_flow_board,
    build_flow_category_board,
)

from ezquant.index_valuation_GPT import (
    get_all_index_valuations,
    get_index_valuation_history,
    INDEX_POOL,
)

# ============================================================
# 页面配置
# ============================================================

OUTPUT = ROOT / "output"
DETAIL_CSV = OUTPUT / "宽基ETF_日度资金流.csv"
CATEGORY_CSV = OUTPUT / "宽基ETF_指数分类日度资金流.csv"

st.set_page_config(
    page_title="宽基 ETF 资金流看板",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

INDEX_NAMES = list(FLOW_ETF_POOLS.keys())

# 左侧 ETF 分类：创业板和创业板50合并。
ETF_GROUPS = {
    "沪深300": FLOW_ETF_POOLS["沪深300"],
    "中证A500": FLOW_ETF_POOLS["中证A500"],
    "创业板（含创业板50）": {
        **FLOW_ETF_POOLS["创业板"],
        **FLOW_ETF_POOLS["创业板50"],
    },
    "科创50": FLOW_ETF_POOLS["科创50"],
    "上证50": FLOW_ETF_POOLS["上证50"],
    "中证500": FLOW_ETF_POOLS["中证500"],
    "中证1000": FLOW_ETF_POOLS["中证1000"],
}

# 图表配色：红涨绿跌，符合国内市场常见习惯。
COLOR_INFLOW = "#E53935"
COLOR_OUTFLOW = "#00A86B"
COLOR_CUMULATIVE = "#2563EB"

COLOR_GRID = "#E9EDF2"
COLOR_ZERO = "#AAB4C0"
COLOR_TEXT = "#344054"


# ============================================================
# 数据读取与更新
# ============================================================

def load_csv(path):
    """读取本地资金流 CSV。"""
    if not path.exists():
        return None

    df = pd.read_csv(path, index_col=0, parse_dates=True)
    df.index = pd.to_datetime(df.index, errors="coerce")
    df = df.loc[~df.index.isna()].sort_index()

    for col in df.columns:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


@st.cache_data(show_spinner=False)
def cached_load(path_text, modified_time):
    """通过文件修改时间识别 CSV 更新。"""
    return load_csv(Path(path_text))


def save_latest_data():
    """更新资金流数据并保存 CSV。"""
    OUTPUT.mkdir(parents=True, exist_ok=True)

    detail = get_flow_board(
        etf_pool=ALL_FLOW_ETF_POOL,
        start=DEFAULT_START,
        include_total=True,
        sh_max_workers=1,
        sh_request_interval=1.0,
        sh_max_retries=3,
    )

    category = build_flow_category_board(
        detail.drop(columns=["合计"], errors="ignore")
    )

    detail.to_csv(DETAIL_CSV, encoding="utf-8-sig")
    category.to_csv(CATEGORY_CSV, encoding="utf-8-sig")

    return detail, category


def filter_date(df, date_range):
    """按照日期范围筛选。"""
    if df is None or df.empty:
        return df

    if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
        start_date, end_date = date_range

        return df.loc[
            (df.index.date >= start_date)
            & (df.index.date <= end_date)
        ]

    return df


def format_yuan(value):
    return f"{value:,.2f} 亿元"


# ============================================================
# 资金流图表
# ============================================================

def make_flow_figure(series, height=360, show_legend=False):
    """
    资金流走势图：
    上方：累计资金流曲线
    下方：每日资金流柱状图
    """

    series = pd.to_numeric(series, errors="coerce").dropna()
    series = series.sort_index()

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.09,
        row_heights=[0.62, 0.38],
        subplot_titles=(
            "累计资金流（亿元）",
            "每日资金流（亿元）",
        ),
    )

    if series.empty:
        fig.update_layout(
            template="plotly_white",
            height=height,
            paper_bgcolor="#FFFFFF",
            plot_bgcolor="#FFFFFF",
            annotations=[
                dict(
                    text="当前日期范围暂无数据",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(size=14, color="#98A2B3"),
                )
            ],
        )
        return fig

    cumulative = series.cumsum()

    # --------------------------------------------------------
    # 累计资金流：加粗蓝色曲线，不使用填充，避免遮挡。
    # --------------------------------------------------------

    fig.add_trace(
        go.Scatter(
            x=cumulative.index,
            y=cumulative.values,
            mode="lines",
            name="累计资金流",
            line=dict(
                color=COLOR_CUMULATIVE,
                width=2.8,
            ),
            hovertemplate=(
                "%{x|%Y-%m-%d}"
                "<br>累计资金流：%{y:,.2f} 亿元"
                "<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )

    # --------------------------------------------------------
    # 每日资金流：高饱和度红绿柱，完全不透明。
    # --------------------------------------------------------

    bar_colors = [
        COLOR_INFLOW if value >= 0 else COLOR_OUTFLOW
        for value in series.values
    ]

    # 根据实际交易日间隔设置柱宽，避免柱子过细。
    if len(series.index) > 1:
        intervals = (
            series.index.to_series()
            .diff()
            .dropna()
            .dt.total_seconds()
            * 1000
        )

        median_interval = intervals.median()
        bar_width = int(median_interval * 0.82)
    else:
        bar_width = 24 * 60 * 60 * 1000

    fig.add_trace(
        go.Bar(
            x=series.index,
            y=series.values,
            width=bar_width,
            name="每日资金流",
            marker=dict(
                color=bar_colors,
                opacity=1,
                line=dict(
                    width=0,
                    color=bar_colors,
                ),
            ),
            hovertemplate=(
                "%{x|%Y-%m-%d}"
                "<br>每日资金流：%{y:,.2f} 亿元"
                "<extra></extra>"
            ),
        ),
        row=2,
        col=1,
    )

    # --------------------------------------------------------
    # 零轴：比普通网格线稍明显。
    # --------------------------------------------------------

    fig.add_hline(
        y=0,
        line_width=1.2,
        line_color=COLOR_ZERO,
        row=1,
        col=1,
    )

    fig.add_hline(
        y=0,
        line_width=1.2,
        line_color=COLOR_ZERO,
        row=2,
        col=1,
    )

    # --------------------------------------------------------
    # 统一布局。
    # --------------------------------------------------------

    fig.update_layout(
        template="plotly_white",
        height=height,
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        margin=dict(
            l=12,
            r=16,
            t=48,
            b=12,
        ),
        hovermode="x unified",
        showlegend=show_legend,
        legend=dict(
            orientation="h",
            y=1.12,
            x=1,
            xanchor="right",
            font=dict(size=11),
        ),
        font=dict(
            family="Microsoft YaHei, Arial, sans-serif",
            size=11,
            color=COLOR_TEXT,
        ),
        bargap=0.08,
    )

    # X轴。
    fig.update_xaxes(
        showgrid=False,
        showline=True,
        linecolor="#DCE2E9",
        tickfont=dict(size=10, color="#667085"),
        tickformat="%Y-%m",
        row=2,
        col=1,
    )

    fig.update_xaxes(
        showticklabels=False,
        showgrid=False,
        row=1,
        col=1,
    )

    # Y轴：浅灰网格线，降低存在感。
    fig.update_yaxes(
        title_text="亿元",
        title_font=dict(size=10, color="#667085"),
        tickfont=dict(size=10, color="#667085"),
        gridcolor=COLOR_GRID,
        gridwidth=0.7,
        zeroline=False,
        showline=False,
        row=1,
        col=1,
    )

    fig.update_yaxes(
        title_text="亿元",
        title_font=dict(size=10, color="#667085"),
        tickfont=dict(size=10, color="#667085"),
        gridcolor=COLOR_GRID,
        gridwidth=0.7,
        zeroline=False,
        showline=False,
        row=2,
        col=1,
    )
    # --------------------------------------------------------
# 锁定纵轴：允许横向缩放，禁止纵向缩放和平移。
# Y轴始终显示当前筛选日期范围内的完整数据。
# --------------------------------------------------------

# 横轴：允许横向缩放和平移。
    fig.update_xaxes(
    fixedrange=False,
)

# 纵轴：禁止纵向缩放和平移，始终显示完整数据范围。
    fig.update_yaxes(
    fixedrange=True,
    autorange=True,
)

    # 子图标题。
    fig.update_annotations(
        font=dict(
            size=11,
            color="#667085",
        )
    )

    return fig


def render_flow_chart(title, series, height=360, show_legend=False):
    """统一渲染资金流走势图。"""

    st.markdown(
        f"**{title}**"
    )

    fig = make_flow_figure(
        series,
        height=height,
        show_legend=show_legend,
    )

    st.plotly_chart(
        fig,
        use_container_width=True,
        theme=None,
        config={
    "displaylogo": False,
    "displayModeBar": "hover",
    "responsive": True,

    # 鼠标滚轮缩放横轴。
    "scrollZoom": True,

    # 双击恢复初始视图。
    "doubleClick": "reset",

    # 隐藏不需要的工具栏按钮。
    "modeBarButtonsToRemove": [
        "zoomIn2d",
        "zoomOut2d",
    ],
},
    )


# ============================================================
# 页面标题
# ============================================================

st.title("📈 宽基 ETF 研究看板")

tab_flow, tab_val = st.tabs(["💰 资金流", "📊 指数估值"])


# ============================================================
# 左侧边栏+ 资金流内容（全部放进第一个 Tab）
# ============================================================
def render_flow_tab():
    with st.sidebar:

        st.header("⚙️ 数据与筛选")

        if st.button(
            "🔄 更新资金流数据",
            type="primary",
            use_container_width=True,
        ):
            try:
                with st.spinner("正在更新历史资金流数据，请稍候……"):
                    detail, _ = save_latest_data()

                cached_load.clear()

                st.success(
                    f"更新完成，数据截至 "
                    f"{detail.index.max():%Y-%m-%d}"
                )

                st.rerun()

            except Exception as exc:
                st.error(f"数据更新失败：{exc}")
                st.exception(exc)

        st.caption(
            "复用本地历史缓存；当前月份和缺失数据会重新获取。"
        )

        st.divider()

        st.subheader("ETF 分类")

        selected_group = st.selectbox(
            "选择页面",
            options=["总览"] + list(ETF_GROUPS.keys()),
            index=0,
        )

        st.divider()
        st.subheader("日期范围")

    # ============================================================
    # 读取本地数据
    # ============================================================

    detail_mtime = (
        DETAIL_CSV.stat().st_mtime
        if DETAIL_CSV.exists()
        else 0
    )

    category_mtime = (
        CATEGORY_CSV.stat().st_mtime
        if CATEGORY_CSV.exists()
        else 0
    )

    detail = cached_load(str(DETAIL_CSV), detail_mtime)
    category = cached_load(str(CATEGORY_CSV), category_mtime)
    category = cached_load(str(CATEGORY_CSV), category_mtime)

    if detail is None or category is None:
        st.info(
            "目前还没有本地资金流数据。"
            "请点击左侧「更新资金流数据」进行首次历史采集。"
        )
        return

    if detail.empty or category.empty:
        st.warning(
            "本地 CSV 没有可展示的数据，请重新采集。"
        )
        return


    # ============================================================
    # 日期范围筛选
    # ============================================================

    date_min = detail.index.min().date()
    date_max = detail.index.max().date()


    with st.sidebar:
        start_date = st.date_input(
            "开始日期",
            value=date_min,
            min_value=date_min,
            max_value=date_max,
            format="YYYY-MM-DD",
            key="fundflow_start_date",
        )

        end_date = st.date_input(
            "结束日期",
            value=date_max,
            min_value=date_min,
            max_value=date_max,
            format="YYYY-MM-DD",
            key="fundflow_end_date",
        )

        st.caption(
            f"数据覆盖：{date_min:%Y-%m-%d} 至 {date_max:%Y-%m-%d}"
        )

        if start_date > end_date:
            st.error("开始日期不能晚于结束日期。")
            return

        date_range = (start_date, end_date)


    detail_filtered = filter_date(detail, date_range)
    category_filtered = filter_date(category, date_range)

    if detail_filtered.empty:
        st.warning("当前日期范围没有可展示的数据。")
        return


    # ============================================================
    # 页面一：总览
    # ============================================================

    if selected_group == "总览":

        total_series = detail_filtered["合计"].dropna()

        if total_series.empty:
            st.warning("全部合计暂无有效数据。")
            return

        # --------------------------------------------------------
        # 顶部统计指标
        # --------------------------------------------------------

        metric1, metric2, metric3, metric4 = st.columns(4)

        metric1.metric(
            "区间累计资金流",
            format_yuan(total_series.sum()),
        )

        metric2.metric(
            "最新交易日资金流",
            format_yuan(total_series.iloc[-1]),
            delta=total_series.index[-1].strftime("%Y-%m-%d"),
        )

        metric3.metric(
            "净流入交易日",
            f"{int((total_series > 0).sum())} 天",
        )

        metric4.metric(
            "净流出交易日",
            f"{int((total_series < 0).sum())} 天",
        )

        st.divider()

        # --------------------------------------------------------
        # 全部合计：独占整行
        # --------------------------------------------------------

        render_flow_chart(
            "全部合计 · 资金流走势",
            total_series,
            height=480,
            show_legend=True,
        )

        st.divider()

        # --------------------------------------------------------
        # 8个指数：两列四行
        # --------------------------------------------------------

        st.subheader("8 大指数 · 资金流走势")

        st.caption(
            "各指数独立展示累计资金流和每日资金流。"
        )

        for row_start in range(0, len(INDEX_NAMES), 2):

            left_col, right_col = st.columns(2, gap="large")

            current_names = INDEX_NAMES[row_start:row_start + 2]

            for col, index_name in zip(
                [left_col, right_col],
                current_names,
            ):

                with col:

                    if index_name not in category_filtered.columns:
                        st.warning(f"{index_name} 暂无数据")
                        continue

                    index_series = category_filtered[index_name].dropna()

                    render_flow_chart(
                        f"{index_name} · 资金流走势",
                        index_series,
                        height=330,
                    )


    # ============================================================
    # 页面二：单个 ETF 分类
    # ============================================================

    else:

        selected_pool = ETF_GROUPS[selected_group]

        # 当前分类所有 ETF 名称。
        etf_names = list(selected_pool.keys())

        st.subheader(f"{selected_group} · ETF 资金流走势")

        st.caption(
            f"当前分类包含 {len(etf_names)} 只 ETF，"
            "每只 ETF 独立展示累计资金流和每日资金流。"
        )

        # 当前分类合计。
        available_names = [
            name for name in etf_names
            if name in detail_filtered.columns
        ]

        if not available_names:
            st.warning("当前分类没有可展示的 ETF 数据。")
            return

        group_total = detail_filtered[available_names].sum(
            axis=1,
            min_count=1,
        ).dropna()

        # 分类统计指标。
        metric1, metric2, metric3 = st.columns(3)

        metric1.metric(
            "分类区间累计资金流",
            format_yuan(group_total.sum()),
        )

        metric2.metric(
            "分类最新交易日资金流",
            format_yuan(group_total.iloc[-1]) if not group_total.empty else "—",
        )

        metric3.metric(
            "ETF 数量",
            f"{len(available_names)} 只",
        )

        st.divider()

        # --------------------------------------------------------
        # 分类内 ETF：两列排列
        # --------------------------------------------------------

        for row_start in range(0, len(available_names), 2):

            left_col, right_col = st.columns(2, gap="large")

            current_names = available_names[row_start:row_start + 2]

            for col, etf_name in zip(
                [left_col, right_col],
                current_names,
            ):

                with col:

                    etf_series = detail_filtered[etf_name].dropna()

                    etf_code = selected_pool[etf_name]

                    render_flow_chart(
                        f"{etf_name}（{etf_code}）",
                        etf_series,
                        height=350,
                    )


    # ============================================================
    # 数据说明
    # ============================================================

    st.divider()

    st.caption(
        "资金流估算口径：每日资金流 = "
        "（当日基金份额 − 上一交易日基金份额）"
        " × 当日单位净值 ÷ 1e8。"
        "该指标为估算值，不等同于交易所公布的官方净申赎金额。"
    )
with tab_flow:
    render_flow_tab()
with tab_val:
    st.subheader("八大宽基指数估值")


    force_refresh = st.button(
        "🔄 刷新估值数据",
        use_container_width=True,
    )

    @st.cache_data(show_spinner="正在加载指数估值...", ttl=3600)
    def load_valuations():
        return get_all_index_valuations(
            force_refresh=False
        )

    try:
        # 点击刷新按钮时，清除 Streamlit 的汇总结果缓存。
        # 然后重新执行底层函数，强制更新本地 PE/PB 历史缓存。
        if force_refresh:
            load_valuations.clear()

            with st.spinner("正在刷新八大指数 PE/PB 历史估值..."):
                df_val = get_all_index_valuations(
                    force_refresh=True,
                    allow_stale=True,
                    continue_on_error=True,
                )
        else:
            df_val = load_valuations()

    except Exception as e:
        st.error(f"获取估值数据失败：{e}")
        st.stop()


    # ============================================================
    # 最新估值表格（中文表头）
    # ============================================================
    st.markdown("### 最新估值一览")

    COLUMN_CN = {
        "name": "指数名称",
        "PE": "PE",
        "PE_percentile": "PE百分位(%)",
        "PE_avg": "PE均值",
        "PB": "PB",
        "PB_percentile": "PB百分位(%)",
        "PB_avg": "PB均值",
        "valuation_date": "估值日期",
    }

    show_cols = [
        c for c in [
            "name", "PE", "PE_percentile", "PE_avg",
            "PB", "PB_percentile", "PB_avg", "valuation_date",
        ]
        if c in df_val.columns
    ]

    display_df = df_val[show_cols].rename(columns=COLUMN_CN)

    format_map = {}
    for col, fmt in {
        "PE": "{:.2f}",
        "PB": "{:.2f}",
        "PE百分位(%)": "{:.1f}",
        "PB百分位(%)": "{:.1f}",
        "PE均值": "{:.2f}",
        "PB均值": "{:.2f}",
    }.items():
        if col in display_df.columns:
            format_map[col] = fmt

    st.dataframe(
        display_df.style.format(format_map, na_rep="—"),
        use_container_width=True,
        hide_index=True,
    )

    st.divider()

    # ============================================================
    # 八大指数历史 PE / PB（2 列布局，左 PE 右 PB）
    # ============================================================
    st.markdown("### 八大指数历史 PE / PB")

    # 与资金流图表一致的交互配置
    PLOTLY_CONFIG = {
        "displaylogo": False,
        "displayModeBar": "hover",
        "responsive": True,
        "scrollZoom": True,       # 鼠标滚轮只缩放横轴
        "doubleClick": "reset",   # 双击恢复
        "modeBarButtonsToRemove": [
            "zoomIn2d",
            "zoomOut2d",
        ],
    }

    def make_valuation_chart(hist, title, color, y_title, height=300):
        """
        估值历史图（样式与资金流一致）：
        - 白底、浅灰网格、微软雅黑
        - 主曲线 + P25/P75 虚线
        - 滚轮只缩放横轴，纵轴锁定
        """
        if hist is None or hist.empty:
            return None

        hist = hist.copy()
        hist["date"] = pd.to_datetime(hist["date"], errors="coerce")
        hist["value"] = pd.to_numeric(hist["value"], errors="coerce")
        hist = hist.dropna(subset=["date", "value"]).sort_values("date")

        if hist.empty:
            return None

        values = hist["value"].values
        p25 = float(np.percentile(values, 25))
        p75 = float(np.percentile(values, 75))
        current = float(values[-1])

        fig = go.Figure()

        fig.add_trace(
            go.Scatter(
                x=hist["date"],
                y=hist["value"],
                mode="lines",
                name=y_title,
                line=dict(color=color, width=2.2),
                hovertemplate=(
                    "%{x|%Y-%m-%d}"
                    f"<br>{y_title}：%{{y:.2f}}"
                    "<extra></extra>"
                ),
            )
        )

        fig.add_hline(
            y=p25,
            line_dash="dash",
            line_color="rgba(102, 112, 133, 0.65)",
            line_width=1.2,
            annotation_text=f"P25: {p25:.2f}",
            annotation_position="bottom right",
            annotation_font=dict(size=10, color="#667085"),
        )
        fig.add_hline(
            y=p75,
            line_dash="dash",
            line_color="rgba(102, 112, 133, 0.65)",
            line_width=1.2,
            annotation_text=f"P75: {p75:.2f}",
            annotation_position="top right",
            annotation_font=dict(size=10, color="#667085"),
        )

        fig.update_layout(
            title=dict(
                text=f"{title}（当前 {current:.2f}）",
                font=dict(size=12, color=COLOR_TEXT),
            ),
            template="plotly_white",
            height=height,
            margin=dict(l=36, r=28, t=46, b=36),
            paper_bgcolor="#FFFFFF",
            plot_bgcolor="#FFFFFF",
            hovermode="x unified",
            showlegend=False,
            font=dict(
                family="Microsoft YaHei, Arial, sans-serif",
                size=11,
                color=COLOR_TEXT,
            ),
        )

        # 横轴可缩放，纵轴锁定
        fig.update_xaxes(
            showgrid=False,
            showline=True,
            linecolor="#DCE2E9",
            tickfont=dict(size=10, color="#667085"),
            tickformat="%Y-%m",
            fixedrange=False,
        )
        fig.update_yaxes(
            title_text=y_title,
            title_font=dict(size=10, color="#667085"),
            tickfont=dict(size=10, color="#667085"),
            gridcolor=COLOR_GRID,
            gridwidth=0.7,
            zeroline=False,
            showline=False,
            fixedrange=True,
            autorange=True,
        )

        return fig

    # 按 INDEX_POOL 顺序展示全部 8 个指数
    for index_name in INDEX_POOL.keys():
        st.markdown(f"#### {index_name}")

        left_col, right_col = st.columns(2, gap="large")

        # ---------- 左：PE ----------
        with left_col:
            try:
                pe_hist = get_index_valuation_history(
                    index_name, metric="PE"
                )
            except Exception as e:
                st.warning(f"{index_name} PE 数据获取失败：{e}")
                pe_hist = None

            pe_fig = make_valuation_chart(
                pe_hist,
                title=f"{index_name} PE",
                color="#E53935",
                y_title="PE",
                height=300,
            )
            if pe_fig:
                st.plotly_chart(
                    pe_fig,
                    use_container_width=True,
                    theme=None,
                    config=PLOTLY_CONFIG,
                )
            else:
                st.warning(f"{index_name} PE 历史数据为空")

        # ---------- 右：PB ----------
        with right_col:
            try:
                pb_hist = get_index_valuation_history(
                    index_name, metric="PB"
                )
            except Exception as e:
                st.warning(f"{index_name} PB 数据获取失败：{e}")
                pb_hist = None

            pb_fig = make_valuation_chart(
                pb_hist,
                title=f"{index_name} PB",
                color="#2563EB",
                y_title="PB",
                height=300,
            )
            if pb_fig:
                st.plotly_chart(
                    pb_fig,
                    use_container_width=True,
                    theme=None,
                    config=PLOTLY_CONFIG,
                )
            else:
                st.warning(f"{index_name} PB 历史数据为空")