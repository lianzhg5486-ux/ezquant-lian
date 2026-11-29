"""宽基 ETF 资金流交互看板
运行：streamlit run examples/observation/fundflow_dashboard.py
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from ezquant.fundflow import (
    ALL_FLOW_ETF_POOL, FLOW_ETF_POOLS, DEFAULT_START,
    get_flow_board, build_flow_category_board,
)

OUTPUT = ROOT / "output"
DETAIL_CSV = OUTPUT / "宽基ETF_日度资金流.csv"
CATEGORY_CSV = OUTPUT / "宽基ETF_指数分类日度资金流.csv"

st.set_page_config(page_title="宽基 ETF 资金流看板", page_icon="📈", layout="wide")


def load_csv(path):
    if not path.exists():
        return None
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    df.index = pd.to_datetime(df.index, errors="coerce")
    df = df.loc[~df.index.isna()].sort_index()
    for col in df.columns:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def save_latest_data():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    detail = get_flow_board(
        etf_pool=ALL_FLOW_ETF_POOL, start=DEFAULT_START,
        include_total=True, sh_max_workers=1,
        sh_request_interval=1.0, sh_max_retries=3,
    )
    category = build_flow_category_board(
        detail.drop(columns=["合计"], errors="ignore")
    )
    detail.to_csv(DETAIL_CSV, encoding="utf-8-sig")
    category.to_csv(CATEGORY_CSV, encoding="utf-8-sig")
    return detail, category


@st.cache_data(show_spinner=False)
def cached_load(path_text, modified_time):
    return load_csv(Path(path_text))


def fmt(value):
    return "—" if pd.isna(value) else f"{value:,.2f} 亿元"


st.title("📈 宽基 ETF 资金流交互看板")
st.caption("37 只宽基 ETF · 8 个指数分类 · 资金流估算（亿元）")

with st.sidebar:
    st.header("数据更新")
    if st.button("🔄 更新数据", type="primary", use_container_width=True):
        try:
            with st.spinner("正在更新历史数据，请稍候……"):
                detail, _ = save_latest_data()
            cached_load.clear()
            st.success(f"更新完成，数据截至 {detail.index.max():%Y-%m-%d}")
            st.rerun()
        except Exception as exc:
            st.error(f"更新失败：{exc}")
            st.exception(exc)
    st.caption("复用历史缓存；当前月份和缺失数据会重新获取。")
    st.divider()

detail_mtime = DETAIL_CSV.stat().st_mtime if DETAIL_CSV.exists() else 0
category_mtime = CATEGORY_CSV.stat().st_mtime if CATEGORY_CSV.exists() else 0
detail = cached_load(str(DETAIL_CSV), detail_mtime)
category = cached_load(str(CATEGORY_CSV), category_mtime)

if detail is None or category is None:
    st.info("尚无本地 CSV。请点击左侧「更新数据」进行首次历史采集。")
    st.stop()
if detail.empty or category.empty:
    st.warning("CSV 没有可展示的数据，请点击「更新数据」重新采集。")
    st.stop()

with st.sidebar:
    view = st.radio("分析视图", ["全部合计", "指数分类", "单只 ETF"])
    if view == "全部合计":
        source, name = detail, "合计"
    elif view == "指数分类":
        source = category
        name = st.selectbox("指数分类", list(FLOW_ETF_POOLS) + ["全部合计"])
    else:
        source = detail
        name = st.selectbox("ETF", list(ALL_FLOW_ETF_POOL))

    dmin, dmax = source.index.min().date(), source.index.max().date()
    date_range = st.date_input("日期范围", value=(dmin, dmax), min_value=dmin, max_value=dmax)

st.caption(f"数据区间：{detail.index.min():%Y-%m-%d} 至 {detail.index.max():%Y-%m-%d}")
series = pd.to_numeric(source[name], errors="coerce")
if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    series = series.loc[
        (series.index.date >= date_range[0]) & (series.index.date <= date_range[1])
    ]
series = series.dropna()
if series.empty:
    st.warning("当前筛选区间没有有效数据。")
    st.stop()

cum = series.cumsum()
latest = series.iloc[-1]
m1, m2, m3, m4 = st.columns(4)
m1.metric("区间累计净流入", fmt(series.sum()))
m2.metric("最新交易日净流入", fmt(latest), delta=series.index[-1].strftime("%Y-%m-%d"))
m3.metric("净流入天数", f"{int((series > 0).sum())} 天")
m4.metric("净流出天数", f"{int((series < 0).sum())} 天")

st.subheader(f"{name} · 资金流走势")
fig = make_subplots(
    rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.06,
    row_heights=[0.66, 0.34],
    subplot_titles=("累计资金流（亿元）", "每日资金流（亿元）"),
)
fig.add_trace(go.Scatter(
    x=cum.index, y=cum.values, mode="lines", name="累计资金流",
    line=dict(width=2, color="#2878B5"),
    hovertemplate="%{x|%Y-%m-%d}<br>累计：%{y:,.2f} 亿元<extra></extra>",
), row=1, col=1)
colors = ["#D9534F" if v < 0 else "#2E9D65" for v in series.values]
fig.add_trace(go.Bar(
    x=series.index, y=series.values, name="每日资金流", marker_color=colors,
    hovertemplate="%{x|%Y-%m-%d}<br>当日：%{y:,.2f} 亿元<extra></extra>",
), row=2, col=1)
fig.add_hline(y=0, line_width=1, line_color="gray", row=1, col=1)
fig.add_hline(y=0, line_width=1, line_color="gray", row=2, col=1)
fig.update_layout(
    height=680, hovermode="x unified",
    margin=dict(l=20, r=20, t=65, b=20),
    legend=dict(orientation="h", y=1.08, x=1, xanchor="right"),
)
fig.update_yaxes(title_text="亿元", row=1, col=1)
fig.update_yaxes(title_text="亿元", row=2, col=1)
fig.update_xaxes(rangeslider_visible=True, row=2, col=1)
st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})

with st.expander("查看日度数据", expanded=False):
    table = pd.DataFrame({
        "每日资金流（亿元）": series,
        "累计资金流（亿元）": cum,
    })
    st.dataframe(table.sort_index(ascending=False).style.format("{:,.2f}"),
                 use_container_width=True, height=420)
    st.download_button(
        "下载当前筛选数据 CSV",
        table.to_csv(encoding="utf-8-sig").encode("utf-8-sig"),
        file_name=f"{name}_资金流.csv", mime="text/csv",
    )

st.caption(
    "口径：每日资金流 =（当日基金份额 − 上一交易日基金份额）× 当日单位净值 ÷ 1e8。"
    "这是估算指标，不等同于交易所公布的官方净申赎金额。"
)
