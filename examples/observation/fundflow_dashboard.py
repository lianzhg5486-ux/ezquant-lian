
"""宽基 ETF 资金流交互看板

运行：
    streamlit run examples/observation/fundflow_dashboard.py
"""

import datetime as dt
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import pandas as pd
import numpy as np
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
from plotly.subplots import make_subplots

from ezquant.fundflow import (
    ALL_FLOW_ETF_POOL,
    FLOW_ETF_POOLS,
    DEFAULT_START,
    get_flow_board,
    build_flow_category_board,
    recent_flow_window,
    sort_interval_summary,
    summarize_recent_flow,
)

from ezquant.index_valuation_GPT import (
    get_all_index_valuations as get_historical_index_valuations,
    get_index_valuation_history,
    INDEX_POOL,
)
from ezquant.industry_valuation import (
    INDUSTRY_INDEX_POOL,
    INDUSTRY_ORDER,
    get_industry_history,
    get_industry_summary,
    get_industry_valuation_data,
)
from ezquant.valuation import (
    get_all_index_valuations as get_danjuan_index_valuations,
)
from ezquant.jiucaishuo_live import (
    VALUE_BOARD_ADDITIONAL_INDEXES,
    VALUE_BOARD_DISPLAY_CODES,
    build_jiucaishuo_valuation_board,
    get_jiucaishuo_index_valuations,
    get_jiucaishuo_performance,
    merge_valuation_sources,
    normalize_index_code,
)
from ezquant.macrodata import (
    get_margin_frame,
    get_ten_year_yield_frame,
    series_percentile,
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
VALUE_BOARD_INDEX_POOL = {
    **INDEX_POOL,
    **VALUE_BOARD_ADDITIONAL_INDEXES,
}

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

PLOTLY_CONFIG = {
    "displaylogo": False,
    "displayModeBar": "hover",
    "responsive": True,
    "scrollZoom": True,
    "doubleClick": "reset",
    "modeBarButtonsToRemove": [
        "zoomIn2d",
        "zoomOut2d",
    ],
}


@st.cache_data(show_spinner=False, ttl=3600)
def load_industry_valuation_snapshot():
    """行业估值页共享缓存；底层仍然是本地文件优先。"""

    return get_industry_valuation_data()


# ============================================================
# 图表缩放联动：横轴缩放后纵轴自动适配可见区间
# ============================================================

CHART_AUTOSCALE_Y_SCRIPT = """
<script>
(function () {
  var doc;
  try {
    doc = window.parent.document;
  } catch (err) {
    return;
  }

  function toTime(value) {
    if (value === null || value === undefined) return NaN;
    if (value instanceof Date) return value.getTime();
    if (typeof value === "number") return value;
    var parsed = Date.parse(value);
    return isNaN(parsed) ? Number(value) : parsed;
  }

  function axisKey(id, prefix) {
    if (id === prefix) return prefix + "axis";
    return prefix + "axis" + id.slice(prefix.length);
  }

  function eventRange(event, xkey) {
    if (!event) return null;
    var start;
    var end;
    if (event[xkey + ".range"] && event[xkey + ".range"].length === 2) {
      start = event[xkey + ".range"][0];
      end = event[xkey + ".range"][1];
    } else if (
      event[xkey + ".range[0]"] !== undefined &&
      event[xkey + ".range[1]"] !== undefined
    ) {
      start = event[xkey + ".range[0]"];
      end = event[xkey + ".range[1]"];
    } else {
      return null;
    }
    var lo = toTime(start);
    var hi = toTime(end);
    if (isNaN(lo) || isNaN(hi)) return null;
    return [Math.min(lo, hi), Math.max(lo, hi)];
  }

  function visibleXRange(layout, xkey, event) {
    var range = eventRange(event, xkey);
    if (!range) {
      var axis = layout[xkey] || {};
      var raw = axis.range;
      if ((!raw || raw.length !== 2) && axis.matches) {
        raw = (layout[axisKey(axis.matches, "x")] || {}).range;
      }
      if (raw && raw.length === 2) {
        var lo = toTime(raw[0]);
        var hi = toTime(raw[1]);
        if (!isNaN(lo) && !isNaN(hi)) {
          range = [Math.min(lo, hi), Math.max(lo, hi)];
        }
      }
    }
    return range;
  }

  function buildUpdate(gd, event) {
    var layout = gd.layout || {};
    var update = {};

    Object.keys(layout).forEach(function (xkey) {
      if (!/^xaxis\\d*$/.test(xkey)) return;
      var xid = xkey.replace("axis", "");
      var xRange = visibleXRange(layout, xkey, event);
      var extents = {};

      (gd.data || []).forEach(function (trace) {
        if ((trace.xaxis || "x") !== xid) return;
        var yid = trace.yaxis || "y";
        var xs = trace.x || [];
        var ys = trace.y || [];
        var min = Infinity;
        var max = -Infinity;
        for (var i = 0; i < xs.length; i += 1) {
          var xv = toTime(xs[i]);
          if (isNaN(xv)) continue;
          if (xRange && (xv < xRange[0] || xv > xRange[1])) continue;
          var yv = Number(ys[i]);
          if (!isFinite(yv)) continue;
          if (yv < min) min = yv;
          if (yv > max) max = yv;
        }
        if (min === Infinity) return;
        var prev = extents[yid];
        extents[yid] = prev
          ? {
              min: Math.min(prev.min, min),
              max: Math.max(prev.max, max),
            }
          : { min: min, max: max };
      });

      Object.keys(extents).forEach(function (yid) {
        var extent = extents[yid];
        var span = extent.max - extent.min;
        var pad = (span > 0 ? span : Math.abs(extent.max) || 1) * 0.06;
        update[axisKey(yid, "y") + ".range"] = [
          extent.min - pad,
          extent.max + pad,
        ];
      });
    });

    return Object.keys(update).length ? update : null;
  }

  function attach(gd) {
    if (!gd || gd.__ezqAutoScaleY) return true;
    var plotly = window.parent.Plotly;
    if (
      !plotly ||
      typeof plotly.relayout !== "function" ||
      typeof gd.on !== "function"
    ) {
      return false;
    }

    gd.__ezqAutoScaleY = true;
    var applying = false;

    function release() {
      applying = false;
    }

    gd.on("plotly_relayout", function (event) {
      if (applying || !event) return;
      var touchesX = Object.keys(event).some(function (key) {
        return key.indexOf("xaxis") === 0;
      });
      if (!touchesX) return;

      var update = buildUpdate(gd, event);
      if (!update) return;

      applying = true;
      var result = plotly.relayout(gd, update);
      if (result && typeof result.then === "function") {
        result.then(release, release);
      } else {
        release();
      }
    });

    return true;
  }

  function scan() {
    var plots = doc.querySelectorAll(".js-plotly-plot");
    for (var i = 0; i < plots.length; i += 1) attach(plots[i]);
  }

  scan();
  setInterval(scan, 500);
})();
</script>
"""


def enable_chart_autoscale_y():
    """让所有 Plotly 图表在横轴缩放后自动适配纵轴范围。"""
    components.html(CHART_AUTOSCALE_Y_SCRIPT, height=0, width=0)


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


def get_recent_flow_summary(series):
    """Summarize the current cumulative-flow swing."""
    window = recent_flow_window(series)
    if window.empty:
        return None

    return {
        "window": window,
        "start_date": window.index[0],
        "end_date": window.index[-1],
        "total": float(window.sum()),
        "latest": float(window.iloc[-1]),
        "inflow_days": int((window > 0).sum()),
        "outflow_days": int((window < 0).sum()),
    }


def format_flow_summary(summary, include_latest=True, include_days=True):
    if summary is None:
        return "暂无有效资金流数据"

    parts = [
        f"[{summary['start_date']:%Y.%m.%d}]净流入："
        f"{format_yuan(summary['total'])}"
    ]
    if include_latest:
        parts.append(f"最新资金流：{format_yuan(summary['latest'])}")
    if include_days:
        parts.extend(
            [
                f"净流入：{summary['inflow_days']} 天",
                f"净流出：{summary['outflow_days']} 天",
            ]
        )
    return " · ".join(parts)


def format_board_number(value, suffix=""):
    if pd.isna(value):
        return "—"
    return f"{float(value):,.2f}{suffix}"


def flow_value_color(value):
    """资金流着色：净流入红、净流出绿。"""
    if pd.isna(value):
        return ""
    if value > 0:
        return f"color: {COLOR_INFLOW}"
    if value < 0:
        return f"color: {COLOR_OUTFLOW}"
    return ""


def render_interval_summary_table(
    board,
    title="区间累计资金流一览",
    sort_by_flow=False,
    pinned=(),
):
    """在资金流页面顶部渲染各序列当前区间的累计资金流表格。"""
    summary = summarize_recent_flow(board)
    if summary.empty:
        return

    if sort_by_flow:
        summary = sort_interval_summary(summary, pinned=pinned)

    st.subheader(title)
    st.caption(
        "区间口径：自累计资金流曲线最近的高点（回撤）或最低点（回升）"
        "起到最新交易日止；正值表示区间净流入，负值表示区间净流出。"
    )

    display = summary.set_index("名称")
    display["区间起点"] = pd.to_datetime(
        display["区间起点"], errors="coerce"
    )

    st.dataframe(
        display.style.format(
            {
                "区间起点": "{:%Y-%m-%d}",
                "区间交易日数": "{:d}",
                "区间累计资金流（亿元）": "{:,.2f}",
                "最新日资金流（亿元）": "{:,.2f}",
            },
            na_rep="—",
        ).map(
            flow_value_color,
            subset=[
                "区间累计资金流（亿元）",
                "最新日资金流（亿元）",
            ],
        ),
        use_container_width=True,
    )


def render_macro_treasury_page():
    """在同一页平铺展示国债收益率相关的三张子图。"""
    refresh = st.button(
        "🔄 刷新宏观收益率",
        use_container_width=True,
        key="refresh_macro_yields",
    )

    try:
        frame, source = get_ten_year_yield_frame(
            years=10,
            force_refresh=refresh,
        )
    except Exception as exc:
        st.error(f"宏观收益率数据获取失败：{exc}")
        return

    if frame.empty:
        st.warning("当前没有可展示的国债收益率数据。")
        return

    st.caption(f"数据源：{source}；近10年交易日序列")

    render_ten_year_yield_section(frame)
    st.divider()
    render_treasury_pe_section(frame)
    st.divider()
    render_us_cn_yield_section(frame)


def render_ten_year_yield_section(frame):
    """十年期中国国债收益率单线图。"""
    st.subheader("十年期国债收益率（近10年）")
    series = frame["中国10年期"].dropna()
    if series.empty:
        st.warning("中国十年期国债收益率暂无有效数据。")
        return

    metric1, metric2, metric3, metric4 = st.columns(4)
    metric1.metric("最新值", f"{series.iloc[-1]:.4f}%")
    metric2.metric("最高值", f"{series.max():.4f}%")
    metric3.metric("最低值", f"{series.min():.4f}%")
    metric4.metric("历史均值", f"{series.mean():.4f}%")

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=series.index,
            y=series.values,
            mode="lines",
            name="中国10年期",
            line=dict(color="#2563EB", width=2.2),
            hovertemplate="%{x|%Y-%m-%d}<br>收益率：%{y:.4f}%<extra></extra>",
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=460,
        margin=dict(l=20, r=20, t=36, b=20),
        hovermode="x unified",
        showlegend=False,
        font=dict(
            family="Microsoft YaHei, Arial, sans-serif",
            size=11,
            color=COLOR_TEXT,
        ),
    )
    fig.update_xaxes(
        showgrid=False,
        tickformat="%Y-%m",
        fixedrange=False,
    )
    fig.update_yaxes(
        title_text="收益率（%）",
        gridcolor=COLOR_GRID,
        fixedrange=True,
    )
    st.plotly_chart(
        fig,
        use_container_width=True,
        theme=None,
        config=PLOTLY_CONFIG,
    )


def render_treasury_pe_section(frame):
    """国债市盈率（100 ÷ 十年期收益率）单线图。"""
    st.subheader("国债市盈率（近10年）")
    series = frame["国债市盈率"].dropna()
    if series.empty:
        st.warning(
            "国债市盈率暂无有效数据：十年期收益率缺失或不为正。"
        )
        return

    metric1, metric2, metric3, metric4 = st.columns(4)
    metric1.metric("最新值", f"{series.iloc[-1]:.2f} 倍")
    metric2.metric("最高值", f"{series.max():.2f} 倍")
    metric3.metric("最低值", f"{series.min():.2f} 倍")
    metric4.metric("十年分位", f"{series_percentile(series):.2f}%")

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=series.index,
            y=series.values,
            mode="lines",
            name="国债市盈率",
            line=dict(color="#7C3AED", width=2.2),
            hovertemplate=(
                "%{x|%Y-%m-%d}"
                "<br>国债市盈率：%{y:.2f} 倍"
                "<extra></extra>"
            ),
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=460,
        margin=dict(l=20, r=20, t=36, b=20),
        hovermode="x unified",
        showlegend=False,
        font=dict(
            family="Microsoft YaHei, Arial, sans-serif",
            size=11,
            color=COLOR_TEXT,
        ),
    )
    fig.update_xaxes(
        showgrid=False,
        tickformat="%Y-%m",
        fixedrange=False,
    )
    fig.update_yaxes(
        title_text="倍数",
        gridcolor=COLOR_GRID,
        fixedrange=True,
    )
    st.plotly_chart(
        fig,
        use_container_width=True,
        theme=None,
        config=PLOTLY_CONFIG,
    )
    st.caption(
        "口径：国债市盈率 = 100 ÷ 十年期国债收益率"
        "（收益率按百分点计，1.68% 对应 59.4 倍）。"
        "全市场市盈率口径为排除创业板、含B股的正值中位数，"
        "待个股数据源接入后再同图对比。"
    )


def render_us_cn_yield_section(frame):
    """中美国债收益率与利差双线图。"""
    st.subheader("中美国债收益率（近10年）")
    china = frame["中国10年期"].dropna()

    us = frame["美国10年期"].dropna()
    spread = frame["中美国债利差"].dropna()

    if china.empty or us.empty:
        st.warning("中美国债收益率序列不完整，无法完整对比。")
        return

    metric1, metric2, metric3 = st.columns(3)
    metric1.metric("中国10年期", f"{china.iloc[-1]:.4f}%")
    metric2.metric("美国10年期", f"{us.iloc[-1]:.4f}%")
    metric3.metric(
        "中美国债利差",
        f"{spread.iloc[-1]:.4f} 个百分点"
        if not spread.empty else "—",
    )

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.72, 0.28],
        subplot_titles=("中美国债收益率（近10年）", "中美国债利差"),
    )
    fig.add_trace(
        go.Scatter(
            x=china.index,
            y=china.values,
            mode="lines",
            name="中国10年期",
            line=dict(color="#2563EB", width=2.2),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=us.index,
            y=us.values,
            mode="lines",
            name="美国10年期",
            line=dict(color="#E53935", width=2.2),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=spread.index,
            y=spread.values,
            mode="lines",
            name="中美国债利差",
            line=dict(color="#16A34A", width=1.8),
            hovertemplate="%{x|%Y-%m-%d}<br>利差：%{y:.4f}<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_layout(
        template="plotly_white",
        height=560,
        margin=dict(l=20, r=20, t=50, b=20),
        hovermode="x unified",
        showlegend=True,
        legend=dict(
            orientation="h",
            y=1.06,
            x=1,
            xanchor="right",
        ),
        font=dict(
            family="Microsoft YaHei, Arial, sans-serif",
            size=11,
            color=COLOR_TEXT,
        ),
    )
    fig.add_hline(
        y=0,
        line_width=1,
        line_color=COLOR_ZERO,
        row=2,
        col=1,
    )
    fig.update_xaxes(showgrid=False, tickformat="%Y-%m")
    fig.update_yaxes(
        title_text="收益率（%）",
        gridcolor=COLOR_GRID,
        fixedrange=True,
        row=1,
        col=1,
    )
    fig.update_yaxes(
        title_text="百分点",
        gridcolor=COLOR_GRID,
        fixedrange=True,
        row=2,
        col=1,
    )
    st.plotly_chart(
        fig,
        use_container_width=True,
        theme=None,
        config=PLOTLY_CONFIG,
    )


def render_macro_margin_page():
    """在同一页平铺展示融资融券的两张子图。"""
    refresh = st.button(
        "🔄 刷新融资融券数据",
        use_container_width=True,
        key="refresh_macro_margin",
    )

    try:
        frame, source = get_margin_frame(years=10, force_refresh=refresh)
    except Exception as exc:
        st.error(f"融资融券数据获取失败：{exc}")
        return

    if frame.empty:
        st.warning("当前没有可展示的融资融券数据。")
        return

    margin_configs = {
        "融资额占流通市值（近10年）": {
            "column": "融资额占流通市值（%）",
            "y_title": "占流通市值（%）",
            "color": "#0F766E",
            "value_format": "{:.4f}%",
            "hover_format": "%{y:.4f}%",
            "caption": (
                "口径：融资余额 ÷ 全市场流通市值 × 100%，"
                "取目标站返回的衍生序列；分子、分母的股票范围"
                "尚未由公开证据确认，交易所回退数据不推算该比率。"
            ),
        },
        "融券余额（近10年）": {
            "column": "融券余额（亿元）",
            "y_title": "亿元",
            "color": "#C2410C",
            "value_format": "{:.2f} 亿元",
            "hover_format": "%{y:,.2f} 亿元",
            "caption": (
                "口径：取目标站融券余额原值；回退数据为沪深两市"
                "融券余额合计（交易所汇总口径，由元换算为亿元）。"
            ),
        },
    }

    st.caption(f"数据源：{source}；近10年交易日序列")

    for position, (margin_view, view_config) in enumerate(
        margin_configs.items()
    ):
        if position:
            st.divider()
        render_margin_section(frame, margin_view, view_config)


def render_margin_section(frame, margin_view, view_config):
    """单个融资融券指标：指标卡 + 折线图。"""
    st.subheader(margin_view)
    series = frame[view_config["column"]].dropna()

    if series.empty:
        st.warning(f"{margin_view}暂无有效数据。")
        st.caption(view_config["caption"])
        return

    metric1, metric2, metric3, metric4 = st.columns(4)
    metric1.metric(
        "最新值",
        view_config["value_format"].format(float(series.iloc[-1])),
    )
    metric2.metric(
        "最高值",
        view_config["value_format"].format(float(series.max())),
    )
    metric3.metric(
        "最低值",
        view_config["value_format"].format(float(series.min())),
    )
    metric4.metric("十年分位", f"{series_percentile(series):.2f}%")

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=series.index,
            y=series.values,
            mode="lines",
            name=view_config["column"],
            line=dict(color=view_config["color"], width=2.2),
            hovertemplate=(
                "%{x|%Y-%m-%d}"
                f"<br>{view_config['column']}："
                f"{view_config['hover_format']}"
                "<extra></extra>"
            ),
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=460,
        margin=dict(l=20, r=20, t=36, b=20),
        hovermode="x unified",
        showlegend=False,
        font=dict(
            family="Microsoft YaHei, Arial, sans-serif",
            size=11,
            color=COLOR_TEXT,
        ),
    )
    fig.update_xaxes(
        showgrid=False,
        tickformat="%Y-%m",
        fixedrange=False,
    )
    fig.update_yaxes(
        title_text=view_config["y_title"],
        gridcolor=COLOR_GRID,
        fixedrange=True,
        zeroline=False,
    )
    st.plotly_chart(
        fig,
        use_container_width=True,
        theme=None,
        config=PLOTLY_CONFIG,
    )
    st.caption(view_config["caption"])


def build_jiucaishuo_dashboard_html(board):
    """生成深色估值数据表。"""
    rows_html = []

    def format_percent_cell(value, score):
        value_text = (
            f"{float(value):.1f}%"
            if pd.notna(value)
            else "—"
        )
        score_text = (
            f"{float(score):.1f}/10"
            if pd.notna(score)
            else "—"
        )
        width = (
            max(0.0, min(float(value), 100.0))
            if pd.notna(value)
            else 0
        )
        return (
            '<div class="percent-pill">'
            f'<span class="percent-fill" style="width:{width:.2f}%"></span>'
            f'<strong>{value_text}</strong>'
            '<span class="score-separator">·</span>'
            f'<strong class="metric-score-value">{score_text}</strong>'
            "</div>"
        )

    def format_drawdown_cell(value, score, max_drawdown):
        value_text = format_board_number(value, "%")
        score_text = (
            f"{float(score):.1f}/10"
            if pd.notna(score)
            else "—"
        )
        max_drawdown_text = format_board_number(max_drawdown, "%")
        return (
            '<span class="drawdown-pill" '
            f'title="历史最大回撤基准：{max_drawdown_text}">'
            f'<strong>{value_text}</strong>'
            '<span class="score-separator">·</span>'
            f'<strong class="metric-score-value">{score_text}</strong>'
            "</span>"
        )

    def format_total_score(score, tier):
        if pd.isna(score) or not tier:
            return '<span class="total-score-empty">—</span>'

        tier_classes = {
            "低性价比": "tier-low",
            "偏低": "tier-below",
            "中等": "tier-mid",
            "偏高": "tier-above",
            "高性价比": "tier-high",
        }
        tier_class = tier_classes.get(tier, "tier-mid")
        return (
            f'<span class="total-score-pill {tier_class}">'
            f'<strong>{float(score):.1f}</strong><small>/30</small>'
            f'<span class="tier-label">{escape(str(tier))}</span>'
            "</span>"
        )

    for _, row in board.iterrows():
        name = escape(str(row["指数"]))
        code = escape(str(row["代码"]))
        status_value = (
            str(row["估值状态"]).strip()
            if pd.notna(row["估值状态"])
            else ""
        )
        if "低" in status_value:
            status_class = "status-low"
        elif "高" in status_value:
            status_class = "status-high"
        elif status_value:
            status_class = "status-mid"
        else:
            status_class = "status-empty"
        status_label = escape(status_value or "暂无估值")
        etf_codes = escape(", ".join(row["ETF"])) if row["ETF"] else "—"
        valuation_period = escape(str(row["估值区间"]))
        data_source = escape(str(row["数据来源"]))
        stale_label = " · 数据滞后" if row["数据滞后"] else ""
        row_class = "" if pd.notna(row["PE"]) or pd.notna(row["PB"]) else "row-empty"

        rows_html.append(
            f'<tr class="{row_class}">'
            '<td class="sticky-index">'
            '<div class="index-name">'
            f'<strong>{name}</strong>'
            f'<span class="status-badge {status_class}">{status_label}</span>'
            "</div>"
            f'<div class="etf-codes">来源：{data_source} · ETF: {etf_codes} · '
            f'估值区间：{valuation_period}{stale_label}</div>'
            "</td>"
            f'<td class="index-code">{code}</td>'
            f'<td class="number-cell">{format_board_number(row["PE"])}</td>'
            f'<td>{format_percent_cell(row["PE百分位"], row["PE评分"])}</td>'
            f'<td class="number-cell">{format_board_number(row["PB"])}</td>'
            f'<td>{format_percent_cell(row["PB百分位"], row["PB评分"])}</td>'
            f'<td class="yield-cell">{format_board_number(row["股息率"], "%")}</td>'
            f'<td class="roe-cell">{format_board_number(row["ROE"], "%")}</td>'
            f'<td>{format_drawdown_cell(row["当前回撤"], row["回撤评分"], row["窗口最大回撤"])}</td>'
            f'<td class="total-score-cell">{format_total_score(row["总评分"], row["评分档位"])}</td>'
            "</tr>"
        )

    covered = int(
        (board[["PE", "PB"]].notna().any(axis=1)).sum()
    )
    valuation_dates = board["估值日期"].dropna().astype(str)
    latest_valuation_date = (
        escape(valuation_dates.max())
        if not valuation_dates.empty
        else "—"
    )
    drawdown_ranges = (
        board["回撤区间"]
        .dropna()
        .astype(str)
        .str.split(" 至 ", n=1, expand=True)
    )
    if not drawdown_ranges.empty and drawdown_ranges.shape[1] == 2:
        drawdown_window_note = (
            "回撤目标窗口从 2016-01-01 起；若指数历史数据较短，则从该指数可用起始日计算。"
            f"本次数据实际覆盖 {drawdown_ranges[0].min()} 至 "
            f"{drawdown_ranges[1].max()}，各指数具体起止日可能不同。"
        )
    else:
        drawdown_window_note = (
            "回撤目标窗口从 2016-01-01 起；数据不足时从指数可用起始日计算。"
        )
    styles = """
    <style>
    .value-dashboard {
        color: #e6edf7;
        background: #070b18;
        border: 1px solid #1d2940;
        border-radius: 16px;
        padding: 18px;
        margin: 8px 0 24px;
    }
    .value-board-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 18px;
        margin: 0 0 16px;
    }
    .value-board-head h2 {
        color: #f3f6fb;
        font-size: 22px;
        margin: 0 0 4px;
    }
    .value-board-head p {
        color: #8d9bb1;
        font-size: 12px;
        margin: 0;
    }
    .value-coverage {
        flex: 0 0 auto;
        color: #9db0c9;
        font-size: 12px;
        text-align: right;
    }
    .value-coverage strong {
        display: block;
        color: #e7eef9;
        font-size: 19px;
        margin-bottom: 2px;
    }
    .value-table-scroll {
        overflow-x: auto;
        border: 1px solid #1d2940;
        border-radius: 12px;
        scrollbar-color: #33435f #0a1020;
    }
    .value-table {
        width: 100%;
        min-width: 1200px;
        border-collapse: separate;
        border-spacing: 0;
        background: #0a1020;
        font-size: 13px;
        white-space: nowrap;
    }
    .value-table th {
        position: sticky;
        top: 0;
        z-index: 2;
        color: #9aa8bc;
        background: #070b18;
        font-size: 12px;
        font-weight: 650;
        text-align: center;
        padding: 12px 10px;
        border-bottom: 1px solid #202c42;
    }
    .value-table td {
        height: 58px;
        color: #d7e0ed;
        text-align: center;
        padding: 8px;
        border-bottom: 1px solid #172238;
    }
    .value-table tbody tr:last-child td { border-bottom: 0; }
    .value-table tbody tr:hover td { background: #111b2e; }
    .value-table .sticky-index {
        position: sticky;
        left: 0;
        z-index: 1;
        width: 195px;
        min-width: 175px;
        max-width: 195px;
        text-align: left;
        padding-left: 10px;
        background: #0e192c;
        box-shadow: 8px 0 16px -16px #000;
    }
    .value-table th.sticky-index {
        z-index: 3;
        background: #070b18;
    }
    .value-table tbody tr:hover .sticky-index { background: #142139; }
    .index-name {
        display: flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
        margin-bottom: 5px;
    }
    .index-name strong {
        flex: 1 1 auto;
        min-width: 0;
        overflow: hidden;
        color: #f1f5fb;
        font-size: 14px;
        text-overflow: ellipsis;
    }
    .etf-codes {
        color: #66758d;
        font-size: 11px;
        max-width: 170px;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .status-badge {
        border: 1px solid transparent;
        border-radius: 7px;
        padding: 3px 8px;
        font-size: 10px;
        font-weight: 650;
    }
    .status-low {
        color: #8be2c1;
        background: #073a35;
        border-color: #116b5e;
    }
    .status-mid {
        color: #a8c9ff;
        background: #122e4b;
        border-color: #23537c;
    }
    .status-high {
        color: #f2a4a4;
        background: #411e2a;
        border-color: #713044;
    }
    .status-empty {
        color: #a0a9b8;
        background: #202a39;
        border-color: #344155;
    }
    .index-code { color: #c3cedd !important; font-weight: 550; }
    .number-cell { font-weight: 650; }
    .percent-pill {
        position: relative;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 5px;
        min-width: 128px;
        height: 32px;
        padding: 0 8px;
        overflow: hidden;
        border: 1px solid #43516a;
        border-radius: 999px;
        background: #0b1324;
    }
    .percent-fill {
        position: absolute;
        inset: 0 auto 0 0;
        background: linear-gradient(90deg, #1a715e 0%, #a87933 64%, #84384a 100%);
        opacity: .58;
    }
    .percent-pill strong {
        position: relative;
        z-index: 1;
        color: #e8eef8;
        font-size: 12px;
    }
    .percent-pill .metric-score-value,
    .drawdown-pill .metric-score-value {
        color: #a9c5e8;
        font-size: 11px;
        font-weight: 600;
    }
    .score-separator {
        position: relative;
        z-index: 1;
        color: #8394ab;
        font-size: 11px;
    }
    .yield-cell { color: #7ee0b9 !important; font-weight: 650; }
    .roe-cell { color: #9fd7ff !important; font-weight: 650; }
    .drawdown-pill {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        min-width: 132px;
        padding: 7px 10px;
        color: #d6e8ff;
        background: #103653;
        border: 1px solid #17608a;
        border-radius: 999px;
        font-weight: 650;
    }
    .total-score-cell { min-width: 155px; }
    .total-score-pill {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 3px;
        padding: 6px 9px;
        border: 1px solid transparent;
        border-radius: 999px;
        white-space: nowrap;
    }
    .total-score-pill strong { font-size: 13px; }
    .total-score-pill small { color: inherit; opacity: .8; }
    .tier-label {
        margin-left: 4px;
        padding-left: 7px;
        border-left: 1px solid currentColor;
        font-size: 10px;
        font-weight: 650;
    }
    .tier-low {
        color: #f0a2a8;
        background: #351c29;
        border-color: #70404b;
    }
    .tier-below {
        color: #efbd85;
        background: #38291d;
        border-color: #765334;
    }
    .tier-mid {
        color: #b7c8df;
        background: #202b3d;
        border-color: #43536b;
    }
    .tier-above {
        color: #9ed5d0;
        background: #123333;
        border-color: #28645f;
    }
    .tier-high {
        color: #a7e2bb;
        background: #17362d;
        border-color: #36795b;
    }
    .total-score-empty { color: #68768b; }
    .empty-cell { color: #68768b; }
    .row-empty .index-name strong { color: #aab5c5; }
    .value-note {
        margin: 12px 4px 2px;
        color: #9aa8bc;
        font-size: 11px;
        line-height: 1.6;
    }
    @media (max-width: 700px) {
        .value-dashboard { padding: 12px; }
        .value-board-head h2 { font-size: 18px; }
        .value-coverage strong { font-size: 16px; }
    }
    </style>
    """
    return (
        styles
        + '<section class="value-dashboard">'
        + '<header class="value-board-head">'
        + "<div><h2>ETF 估值与性价比看板</h2>"
        + f"<p>估值数据日 {latest_valuation_date} · "
        + "韭圈儿优先，缺少有效指标时尝试蛋卷；回撤按接口实际区间统计</p></div>"
        + '<div class="value-coverage">'
        + f"<strong>{covered} / {len(board)}</strong>"
        + "指数已覆盖</div>"
        + "</header>"
        + '<div class="value-table-scroll"><table class="value-table">'
        + "<thead><tr>"
        + '<th class="sticky-index">指数</th>'
        + "<th>代码</th><th>PE</th><th>PE百分位</th>"
        + "<th>PB</th><th>PB百分位</th><th>股息率</th>"
        + "<th>ROE</th><th>当前回撤</th><th>总评分</th>"
        + "</tr></thead><tbody>"
        + "".join(rows_html)
        + "</tbody></table></div>"
        + '<p class="value-note">估值百分位优先使用韭圈儿官方口径，缺失时使用蛋卷；'
        + "PE/PB 分数 = 10 × (1 − 百分位/100)，单元格以“数值 · 分数”展示；"
        + "回撤分数 = 10 × |当前回撤| / |历史最大回撤|，并限制在 0–10 分。"
        + "总评分为三项分数之和（满分30），按 0–6、6–12、12–18、18–24、24–30 分分为五档；"
        + "任一分项缺失时总评分留空并排在末尾。"
        + escape(drawdown_window_note)
        + "</p>"
        + "</section>"
    )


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


def render_flow_chart(
    title,
    series,
    height=360,
    show_legend=False,
    summary=None,
):
    """统一渲染资金流走势图。"""

    st.markdown(
        f"**{title}**"
    )
    if summary:
        st.caption(summary)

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

with st.sidebar:
    st.header("📌 页面导航")
    section_options = [
        "资金流",
        "指数看板",
        "市场环境",
        "性价比看板",
    ]
    selected_section = st.radio(
        "选择模块",
        options=section_options,
        index=0,
    )
    flow_sidebar = st.container()
    index_view = None
    market_area = None

    if selected_section == "指数看板":
        st.subheader("指数看板")
        st.radio(
            "指数估值",
            options=[
                "宽基指数估值图",
                "宽基指数估值表",
                "行业指数估值图",
                "行业指数估值表",
            ],
            key="index_valuation_view",
        )
        index_view = st.session_state["index_valuation_view"]

    elif selected_section == "市场环境":
        st.subheader("市场环境")
        market_area = st.radio(
            "宏观数据",
            options=[
                "国债收益率",
                "融资融券",
            ],
        )


# ============================================================
# 左侧边栏+ 资金流内容（全部放进第一个 Tab）
# ============================================================
def render_flow_tab(sidebar_controls):
    with sidebar_controls:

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

                valid = detail.dropna(how="all")
                if valid.empty:
                    st.warning(
                        "本次采集没有取到任何有效资金流数据，请查看终端日志。"
                    )
                else:
                    last = valid.index.max()
                    expected = detail.index.max()
                    if last < expected:
                        st.warning(
                            f"本次采集完成，但 {expected:%Y-%m-%d} 没有取到数据；"
                            f"有数据的最后一天为 {last:%Y-%m-%d}。"
                        )
                    else:
                        st.success(
                            f"本次采集完成，数据截至 {last:%Y-%m-%d}"
                        )

                st.rerun()

            except Exception as exc:
                st.error(f"本次采集未完成：{exc}")
                st.exception(exc)

        st.caption(
            "优先复用本地缓存；已结束月份仅在缓存未覆盖所需交易日时才重新请求，"
            "当前自然月每次都会重新请求。"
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
        date_range_controls = st.empty()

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

    detail_has_data = detail.dropna(how="all")
    last_data_date = (
        detail_has_data.index.max().date()
        if not detail_has_data.empty
        else None
    )


    with date_range_controls.container():
        # 默认从 2026-01-01 开始展示，若本地数据起点更晚则就近取数据起点。
        default_start = max(date_min, dt.date(2026, 1, 1))
        if default_start > date_max:
            default_start = date_min
        start_date = st.date_input(
            "开始日期",
            value=default_start,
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

        if last_data_date is None:
            st.caption(f"数据覆盖：{date_min:%Y-%m-%d} 至 {date_max:%Y-%m-%d}（无有效数值）")
        elif last_data_date < date_max:
            st.caption(
                f"数据覆盖：{date_min:%Y-%m-%d} 至 {date_max:%Y-%m-%d}；"
                f"有数据的最后一天为 {last_data_date:%Y-%m-%d}，"
                f"其后日期尚未取到份额数据。"
            )
        else:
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

        total_summary = get_recent_flow_summary(total_series)

        # --------------------------------------------------------
        # 顶部：各指数区间累计资金流
        # --------------------------------------------------------

        summary_board = {"全部合计": total_series}
        summary_board.update(
            {
                name: category_filtered[name]
                for name in INDEX_NAMES
                if name in category_filtered.columns
            }
        )
        render_interval_summary_table(
            pd.DataFrame(summary_board),
            sort_by_flow=True,
            pinned=("全部合计",),
        )

        st.divider()

        # --------------------------------------------------------
        # 顶部统计指标
        # --------------------------------------------------------

        metric1, metric2, metric3, metric4 = st.columns(4)

        metric1.metric(
            f"[{total_summary['start_date']:%Y.%m.%d}至今]区间累计资金流",
            format_yuan(total_summary["total"]),
        )

        metric2.metric(
            "最新交易日资金流",
            format_yuan(total_summary["latest"]),
            delta=total_summary["end_date"].strftime("%Y-%m-%d"),
        )

        metric3.metric(
            "净流入交易日",
            f"{total_summary['inflow_days']} 天",
        )

        metric4.metric(
            "净流出交易日",
            f"{total_summary['outflow_days']} 天",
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
                        summary=format_flow_summary(
                            get_recent_flow_summary(index_series)
                        ),
                    )


    # ============================================================
    # 页面二：单个 ETF 分类
    # ============================================================

    else:

        selected_pool = ETF_GROUPS[selected_group]

        # 当前分类所有 ETF 名称。
        etf_names = list(selected_pool.keys())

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
        group_summary = get_recent_flow_summary(group_total)

        # --------------------------------------------------------
        # 顶部：分类内 ETF 区间累计资金流
        # --------------------------------------------------------

        summary_board = {"分类合计": group_total}
        summary_board.update(
            {name: detail_filtered[name] for name in available_names}
        )
        render_interval_summary_table(
            pd.DataFrame(summary_board),
            title=f"{selected_group} · 区间累计资金流一览",
        )

        st.divider()

        st.subheader(f"{selected_group} · ETF 资金流走势")
        st.caption(format_flow_summary(group_summary))
        st.caption(
            f"当前分类包含 {len(available_names)} 只 ETF，"
            "每只 ETF 独立展示累计资金流和每日资金流。"
        )

        # 分类统计指标。
        metric1, metric2, metric3, metric4, metric5 = st.columns(5)

        metric1.metric(
            (
                f"[{group_summary['start_date']:%Y.%m.%d}至今]区间累计资金流"
                if group_summary
                else "区间累计资金流"
            ),
            format_yuan(group_summary["total"]) if group_summary else "—",
        )

        metric2.metric(
            "分类最新交易日资金流",
            format_yuan(group_summary["latest"]) if group_summary else "—",
        )

        metric3.metric(
            "净流入交易日",
            f"{group_summary['inflow_days']} 天" if group_summary else "—",
        )

        metric4.metric(
            "净流出交易日",
            f"{group_summary['outflow_days']} 天" if group_summary else "—",
        )

        metric5.metric(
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
                        summary=format_flow_summary(
                            get_recent_flow_summary(etf_series),
                            include_latest=False,
                            include_days=False,
                        ),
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
def render_valuation_tab():
    st.subheader("八大宽基指数估值")


    force_refresh = st.button(
        "🔄 刷新估值数据",
        use_container_width=True,
    )

    @st.cache_data(show_spinner="正在加载指数估值...", ttl=3600)
    def load_valuations():
        return get_historical_index_valuations(
            force_refresh=False
        )

    try:
        # 点击刷新按钮时，清除 Streamlit 的汇总结果缓存。
        # 然后重新执行底层函数，强制更新本地 PE/PB 历史缓存。
        if force_refresh:
            load_valuations.clear()

            with st.spinner("正在刷新八大指数 PE/PB 历史估值..."):
                df_val = get_historical_index_valuations(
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


def _make_industry_valuation_chart(
    history,
    title,
    color,
    y_title,
    height=260,
    show_reference=True,
):
    """行业估值折线图，样式与宽基估值图保持一致。"""

    if history is None or history.empty:
        return None

    hist = history.copy()
    hist["date"] = pd.to_datetime(hist["date"], errors="coerce")
    hist["value"] = pd.to_numeric(hist["value"], errors="coerce")
    hist = hist.dropna(subset=["date", "value"]).sort_values("date")
    if hist.empty:
        return None

    current = float(hist["value"].iloc[-1])
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=hist["date"],
            y=hist["value"],
            mode="lines",
            name=y_title,
            line=dict(color=color, width=2.1),
            hovertemplate=(
                "%{x|%Y-%m-%d}"
                f"<br>{y_title}：%{{y:.2f}}"
                "<extra></extra>"
            ),
        )
    )

    if show_reference:
        p25 = float(hist["p25"].iloc[0])
        p75 = float(hist["p75"].iloc[0])
        fig.add_hline(
            y=p25,
            line_dash="dash",
            line_color="rgba(102, 112, 133, 0.55)",
            line_width=1,
            annotation_text=f"P25 {p25:.2f}",
            annotation_position="bottom right",
            annotation_font=dict(size=9, color="#667085"),
        )
        fig.add_hline(
            y=p75,
            line_dash="dash",
            line_color="rgba(102, 112, 133, 0.55)",
            line_width=1,
            annotation_text=f"P75 {p75:.2f}",
            annotation_position="top right",
            annotation_font=dict(size=9, color="#667085"),
        )

    fig.update_layout(
        title=dict(
            text=f"{title}（当前 {current:.2f}）",
            font=dict(size=12, color=COLOR_TEXT),
        ),
        template="plotly_white",
        height=height,
        margin=dict(l=36, r=24, t=44, b=32),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        hovermode="x unified",
        showlegend=False,
        font=dict(
            family="Microsoft YaHei, Arial, sans-serif",
            size=10,
            color=COLOR_TEXT,
        ),
    )
    fig.update_xaxes(
        showgrid=False,
        showline=True,
        linecolor="#DCE2E9",
        tickfont=dict(size=9, color="#667085"),
        tickformat="%Y-%m",
        fixedrange=False,
    )
    fig.update_yaxes(
        title_text=y_title,
        title_font=dict(size=9, color="#667085"),
        tickfont=dict(size=9, color="#667085"),
        gridcolor=COLOR_GRID,
        gridwidth=0.7,
        zeroline=False,
        showline=False,
        fixedrange=True,
        autorange=True,
    )
    return fig


def _load_industry_page_snapshot(button_key):
    refresh = st.button(
        "🔄 刷新行业估值缓存",
        use_container_width=True,
        key=button_key,
    )
    if refresh:
        load_industry_valuation_snapshot.clear()

    try:
        with st.spinner("正在读取行业指数估值..."):
            snapshot = (
                get_industry_valuation_data(force_refresh=True)
                if refresh
                else load_industry_valuation_snapshot()
            )
    except Exception as exc:
        st.error(f"获取行业指数估值失败：{exc}")
        st.stop()

    st.caption(
        "数据源：目标站行业指数估值接口；本地缓存优先。"
        f"数据截至 {snapshot.get('api', {}).get('data_as_of', '未知')}。"
    )
    return snapshot


def render_industry_valuation_chart():
    st.subheader("行业指数估值图")
    snapshot = _load_industry_page_snapshot(
        "refresh_industry_valuation_chart"
    )

    control1, control2, control3 = st.columns([1.2, 1.2, 1.2])
    with control1:
        view = st.radio(
            "视图",
            ["小图", "卡片", "合并"],
            horizontal=True,
            key="industry_chart_view",
        )
    with control2:
        range_label = st.radio(
            "时间范围",
            ["全部", "近10年"],
            horizontal=True,
            key="industry_chart_range",
        )
    with control3:
        metric_label = st.radio(
            "估值指标",
            ["市盈率", "市净率"],
            horizontal=True,
            key="industry_chart_metric",
        )

    metric = "PE" if metric_label == "市盈率" else "PB"
    years = 10 if range_label == "近10年" else None
    color = "#E53935" if metric == "PE" else "#2563EB"

    if view == "卡片":
        summary = get_industry_summary(snapshot, caliber="median")
        for row_start in range(0, len(summary), 2):
            columns = st.columns(2, gap="large")
            for column, (_, row) in zip(
                columns,
                summary.iloc[row_start:row_start + 2].iterrows(),
            ):
                with column:
                    st.markdown(
                        f"#### {row['name']} "
                        f"<span style='font-size:12px;color:#667085'>"
                        f"{row['index_code']}</span>",
                        unsafe_allow_html=True,
                    )
                    pe_col, pb_col = st.columns(2)
                    pe_col.metric(
                        "市盈率",
                        (
                            f"{row['PE']:.2f}"
                            if pd.notna(row["PE"]) else "—"
                        ),
                        (
                            f"3年分位 {row['PE_percentile_3y']:.0f}%"
                            if pd.notna(row["PE_percentile_3y"]) else None
                        ),
                    )
                    pb_col.metric(
                        "市净率",
                        (
                            f"{row['PB']:.2f}"
                            if pd.notna(row["PB"]) else "—"
                        ),
                        (
                            f"3年分位 {row['PB_percentile_3y']:.0f}%"
                            if pd.notna(row["PB_percentile_3y"]) else None
                        ),
                    )
                    st.caption(f"权重口径：{row['weighting']}")
        return

    histories = {
        name: get_industry_history(
            INDUSTRY_INDEX_POOL[name]["code"],
            metric=metric,
            years=years,
            data=snapshot,
        )
        for name in INDUSTRY_ORDER
    }

    if view == "合并":
        colors = [
            "#2563EB", "#E53935", "#00897B", "#7C3AED", "#F59E0B",
            "#0891B2", "#DB2777", "#65A30D", "#475569", "#DC2626",
            "#0D9488", "#9333EA", "#EA580C",
        ]
        fig = go.Figure()
        for color_index, name in enumerate(INDUSTRY_ORDER):
            history = histories[name]
            if history.empty:
                continue
            fig.add_trace(
                go.Scatter(
                    x=history["date"],
                    y=history["value"],
                    mode="lines",
                    name=f"{name}（{INDUSTRY_INDEX_POOL[name]['code']}）",
                    line=dict(
                        color=colors[color_index % len(colors)],
                        width=1.7,
                    ),
                    hovertemplate=(
                        "%{x|%Y-%m-%d}"
                        f"<br>{name} {metric}：%{{y:.2f}}"
                        "<extra></extra>"
                    ),
                )
            )
        fig.update_layout(
            template="plotly_white",
            height=480,
            margin=dict(l=44, r=24, t=36, b=36),
            paper_bgcolor="#FFFFFF",
            plot_bgcolor="#FFFFFF",
            hovermode="x unified",
            legend=dict(
                orientation="h",
                yanchor="bottom",
                y=1.02,
                x=0,
                font=dict(size=10),
            ),
            font=dict(
                family="Microsoft YaHei, Arial, sans-serif",
                size=10,
                color=COLOR_TEXT,
            ),
        )
        fig.update_xaxes(
            showgrid=False,
            linecolor="#DCE2E9",
            tickfont=dict(size=9, color="#667085"),
            fixedrange=False,
        )
        fig.update_yaxes(
            title_text=metric,
            gridcolor=COLOR_GRID,
            zeroline=False,
            fixedrange=True,
            autorange=True,
        )
        st.plotly_chart(
            fig,
            use_container_width=True,
            theme=None,
            config=PLOTLY_CONFIG,
            key=f"industry_merged_{metric}_{range_label}",
        )
        return

    for row_start in range(0, len(INDUSTRY_ORDER), 2):
        columns = st.columns(2, gap="large")
        for column, name in zip(
            columns,
            INDUSTRY_ORDER[row_start:row_start + 2],
        ):
            with column:
                code = INDUSTRY_INDEX_POOL[name]["code"]
                st.markdown(f"#### {name}　`{code}`")
                fig = _make_industry_valuation_chart(
                    histories[name],
                    title=f"{name} {metric}",
                    color=color,
                    y_title=metric,
                    height=255,
                )
                if fig is None:
                    st.warning(f"{name} {metric} 历史数据为空")
                else:
                    st.plotly_chart(
                        fig,
                        use_container_width=True,
                        theme=None,
                        config=PLOTLY_CONFIG,
                        key=(
                            f"industry_small_{code}_{metric}_{range_label}"
                        ),
                    )


def render_industry_valuation_table():
    st.subheader("行业指数估值表")
    snapshot = _load_industry_page_snapshot(
        "refresh_industry_valuation_table"
    )

    caliber_label = st.radio(
        "估值口径",
        ["市值加权", "中位数"],
        horizontal=True,
        key="industry_table_caliber",
    )
    caliber = "mcw" if caliber_label == "市值加权" else "median"
    summary = get_industry_summary(snapshot, caliber=caliber)

    display = summary[
        [
            "name",
            "index_code",
            "weighting",
            "PE",
            "PE_percentile_3y",
            "PE_percentile_5y",
            "PE_percentile_10y",
            "PB",
            "PB_percentile_3y",
            "PB_percentile_5y",
            "PB_percentile_10y",
            "history_start",
        ]
    ].rename(
        columns={
            "name": "指数名称",
            "index_code": "指数代码",
            "weighting": "指数权重口径",
            "PE": "PE",
            "PE_percentile_3y": "PE 3年分位(%)",
            "PE_percentile_5y": "PE 5年分位(%)",
            "PE_percentile_10y": "PE 10年分位(%)",
            "PB": "PB",
            "PB_percentile_3y": "PB 3年分位(%)",
            "PB_percentile_5y": "PB 5年分位(%)",
            "PB_percentile_10y": "PB 10年分位(%)",
            "history_start": "历史起点",
        }
    )

    format_map = {
        column: "{:.2f}"
        for column in ("PE", "PB")
    }
    format_map.update(
        {
            column: "{:.1f}"
            for column in display.columns
            if "分位" in column
        }
    )

    st.dataframe(
        display.style.format(format_map, na_rep="—"),
        use_container_width=True,
        hide_index=True,
        height=520,
    )
    st.caption(
        "市值加权口径取目标站按指数成分股计算的加权 PE/PB；"
        "不同指数仍保留各自成分和权重规则。"
        "不足 10 年的指数，其 10 年分位按自发布以来样本计算。"
    )


def render_value_tab():
    refresh_jiucaishuo = st.button(
        "🔄 刷新韭圈儿估值与回撤",
        use_container_width=True,
        key="refresh_jiucaishuo_valuation",
    )

    @st.cache_data(show_spinner=False, ttl=3600)
    def load_jiucaishuo_valuations(index_codes):
        return get_jiucaishuo_index_valuations(index_codes)

    @st.cache_data(show_spinner=False, ttl=3600)
    def load_jiucaishuo_performance(code):
        return get_jiucaishuo_performance(code, period="y10")

    @st.cache_data(show_spinner=False, ttl=3600)
    def load_danjuan_valuations():
        return get_danjuan_index_valuations()

    try:
        if refresh_jiucaishuo:
            load_jiucaishuo_valuations.clear()
            load_jiucaishuo_performance.clear()
            load_danjuan_valuations.clear()

        with st.spinner("正在获取韭圈儿估值与回撤数据..."):
            valuation_data = load_jiucaishuo_valuations(
                tuple(VALUE_BOARD_INDEX_POOL.values())
            )
    except (RuntimeError, ValueError) as exc:
        st.error(f"获取韭圈儿估值失败：{exc}")
    else:
        try:
            danjuan_data = load_danjuan_valuations()
        except (RuntimeError, ValueError) as exc:
            danjuan_data = pd.DataFrame()
            st.warning(f"蛋卷回退估值获取失败，将仅显示韭圈儿数据：{exc}")

        board_valuations = merge_valuation_sources(
            VALUE_BOARD_INDEX_POOL,
            valuation_data,
            danjuan_data,
            VALUE_BOARD_DISPLAY_CODES,
        )
        performance_data = {}
        performance_errors = []
        for index_name, index_code in VALUE_BOARD_INDEX_POOL.items():
            try:
                performance_data[normalize_index_code(index_code)] = (
                    load_jiucaishuo_performance(index_code)
                )
            except (RuntimeError, ValueError) as exc:
                performance_errors.append(f"{index_name}：{exc}")

        valuation_board = build_jiucaishuo_valuation_board(
            VALUE_BOARD_INDEX_POOL,
            FLOW_ETF_POOLS,
            board_valuations,
            performance_data,
        )
        missing_valuations = [
            name
            for name, code in VALUE_BOARD_INDEX_POOL.items()
            if not (
                pd.notna(board_valuations[normalize_index_code(code)]["pe"])
                or pd.notna(board_valuations[normalize_index_code(code)]["pb"])
            )
        ]
        if missing_valuations:
            st.warning(
                "韭圈儿暂未返回以下指数估值："
                + "、".join(missing_valuations)
            )
        if performance_errors:
            st.warning(
                "部分指数回撤获取失败："
                + "；".join(performance_errors)
            )
        if valuation_board["数据滞后"].any():
            stale_names = valuation_board.loc[
                valuation_board["数据滞后"], "指数"
            ].tolist()
            st.warning(
                "韭圈儿标记以下指数数据滞后："
                + "、".join(stale_names)
            )

        st.markdown(
            build_jiucaishuo_dashboard_html(valuation_board),
            unsafe_allow_html=True,
        )


if selected_section == "资金流":
    render_flow_tab(flow_sidebar)
elif selected_section == "指数看板":
    if index_view in (
        "宽基指数估值图",
        "宽基指数估值表",
    ):
        render_valuation_tab()
    elif index_view == "行业指数估值图":
        render_industry_valuation_chart()
    else:
        render_industry_valuation_table()
elif selected_section == "市场环境":
    if market_area == "国债收益率":
        render_macro_treasury_page()
    else:
        render_macro_margin_page()
else:
    render_value_tab()


# 页面末尾注入：横轴缩放后纵轴自动适配可见区间（对所有 Plotly 图表生效）。
enable_chart_autoscale_y()
