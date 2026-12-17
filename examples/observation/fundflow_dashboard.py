
"""宽基 ETF 资金规模监控交互看板

运行：
    streamlit run examples/observation/fundflow_dashboard.py
"""

import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
from plotly.subplots import make_subplots

from ezquant.fundflow import (
    ALL_FLOW_ETF_POOL,
    DEFAULT_CACHE_DIR,
    FLOW_ETF_POOLS,
    FLOW_DISPLAY_START,
    FlowCacheError,
    flow_coverage,
    load_flow_dashboard_data,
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
# 资金规模看板唯一数据源：output/fundflow_cache/etf_daily/{code}.pkl（含 Scale 列）
FLOW_CACHE_DIR = DEFAULT_CACHE_DIR

st.set_page_config(
    page_title="宽基 ETF 资金规模监控看板",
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
    """行业估值页共享缓存；只读本地快照，不联网。"""

    return get_industry_valuation_data(local_only=True)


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
# 数据读取（纯本地缓存，禁止联网）
# ============================================================

def _flow_cache_token():
    """以 etf_daily 下正式 .pkl 的最大 mtime 作为缓存令牌。

    glob("*.pkl") 不会匹配 *.pkl.bak，因此备份文件既不会被加载，
    也不会导致同一 ETF 重复计数。
    """
    etf_dir = Path(FLOW_CACHE_DIR) / "etf_daily"
    if not etf_dir.exists():
        return 0
    return max(
        (p.stat().st_mtime for p in etf_dir.glob("*.pkl")),
        default=0,
    )


@st.cache_data(show_spinner=False)
def cached_load_flow(cache_token):
    """只读加载 etf_daily PKL（唯一数据源）。"""
    return load_flow_dashboard_data()


def load_local_flow():
    """
    只读加载 etf_daily PKL，绝不联网、绝不写文件、绝不回退 CSV。

    返回 (detail, category, status, error)。
    """
    try:
        detail, category, status = cached_load_flow(_flow_cache_token())
    except FlowCacheError as exc:
        return None, None, None, str(exc)
    except Exception as exc:
        return None, None, None, f"读取本地资金规模缓存失败：{exc}"

    if detail.empty or category.empty:
        return None, None, status, "本地 etf_daily 缓存没有可展示的数据。"

    return detail, category, status, None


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
    return f"{value:,.2f} 亿元" if pd.notna(value) else "—"


def get_scale_summary(series):
    """资金规模是时点存量：统计区间初/末规模、变化额、区间高低。"""
    clean = pd.to_numeric(series, errors="coerce").dropna().sort_index()
    if clean.empty:
        return None

    first = float(clean.iloc[0])
    latest = float(clean.iloc[-1])
    change = latest - first
    change_pct = (change / first * 100) if first != 0 else float("nan")

    return {
        "start_date": clean.index[0],
        "end_date": clean.index[-1],
        "first": first,
        "latest": latest,
        "change": change,
        "change_pct": change_pct,
        "high": float(clean.max()),
        "high_date": clean.idxmax(),
        "low": float(clean.min()),
        "low_date": clean.idxmin(),
        "days": int(len(clean)),
    }


def format_scale_summary(summary, include_change=True):
    if summary is None:
        return "暂无有效资金规模数据"
    parts = [
        f"[{summary['start_date']:%Y.%m.%d}]期初：{format_yuan(summary['first'])}",
        f"最新：{format_yuan(summary['latest'])}",
    ]
    if include_change:
        pct = summary["change_pct"]
        pct_text = f"{pct:+.2f}%" if pd.notna(pct) else "—"
        parts.append(f"区间变化：{format_yuan(summary['change'])}（{pct_text}）")
    return " · ".join(parts)


def format_board_number(value, suffix=""):
    if pd.isna(value):
        return "—"
    return f"{float(value):,.2f}{suffix}"


def scale_change_color(value):
    """规模变化着色：规模增加红、减少绿（沿用 A 股涨红跌绿习惯）。"""
    if pd.isna(value):
        return ""
    if value > 0:
        return f"color: {COLOR_INFLOW}"
    if value < 0:
        return f"color: {COLOR_OUTFLOW}"
    return ""


SCALE_SUMMARY_COLUMNS = [
    "名称", "区间起点", "区间交易日数", "期初规模（亿元）",
    "最新规模（亿元）", "规模变化（亿元）", "变化幅度（%）",
    "区间最高（亿元）", "区间最低（亿元）",
]


def summarize_scale_board(board):
    """按列生成各 ETF/分类的资金规模区间汇总表。"""
    rows = []
    for name in board.columns:
        s = get_scale_summary(board[name])
        if s is None:
            continue
        rows.append({
            "名称": name,
            "区间起点": s["start_date"],
            "区间交易日数": s["days"],
            "期初规模（亿元）": s["first"],
            "最新规模（亿元）": s["latest"],
            "规模变化（亿元）": s["change"],
            "变化幅度（%）": s["change_pct"],
            "区间最高（亿元）": s["high"],
            "区间最低（亿元）": s["low"],
        })
    if not rows:
        return pd.DataFrame(columns=SCALE_SUMMARY_COLUMNS)
    return pd.DataFrame(rows, columns=SCALE_SUMMARY_COLUMNS)


def render_scale_summary_table(
    board,
    title="区间资金规模一览",
    sort_by_scale=False,
    pinned=(),
):
    """在资金规模页面顶部渲染各序列的规模区间汇总表。"""
    summary = summarize_scale_board(board)
    if summary.empty:
        return

    if sort_by_scale:
        pinned_rows = [
            name for name in pinned if name in set(summary["名称"])
        ]
        rest = summary.loc[~summary["名称"].isin(pinned_rows)].sort_values(
            "最新规模（亿元）", ascending=False, kind="stable"
        )
        top = (
            summary.loc[summary["名称"].isin(pinned_rows)]
            .set_index("名称").loc[pinned_rows].reset_index()
        )
        summary = pd.concat([top, rest], ignore_index=True)[SCALE_SUMMARY_COLUMNS]

    st.subheader(title)
    st.caption(
        "资金规模为每日时点存量（单位净值 × 基金份额 ÷ 1e8），不是资金流，也不是累计资金流。"
        "规模变化为区间最新规模减期初规模，正值表示规模增加（红），负值表示规模下降（绿）。"
    )

    display = summary.set_index("名称")
    display["区间起点"] = pd.to_datetime(display["区间起点"], errors="coerce")

    st.dataframe(
        display.style.format(
            {
                "区间起点": "{:%Y-%m-%d}",
                "区间交易日数": "{:d}",
                "期初规模（亿元）": "{:,.2f}",
                "最新规模（亿元）": "{:,.2f}",
                "规模变化（亿元）": "{:+,.2f}",
                "变化幅度（%）": "{:+,.2f}",
                "区间最高（亿元）": "{:,.2f}",
                "区间最低（亿元）": "{:,.2f}",
            },
            na_rep="—",
        ).map(
            scale_change_color,
            subset=["规模变化（亿元）", "变化幅度（%）"],
        ),
        use_container_width=True,
    )


def render_macro_treasury_page():
    """在同一页平铺展示国债收益率相关的三张子图（只读本地缓存）。"""
    try:
        frame, source = get_ten_year_yield_frame(years=10, local_only=True)
    except Exception as exc:
        st.error(f"宏观收益率数据读取失败：{exc}")
        st.caption(
            "请先运行 `python examples/observation/update_caches.py macro` 生成缓存。"
        )
        return

    if frame.empty:
        st.warning("当前没有可展示的国债收益率数据。")
        return

    st.caption(
        f"数据源：{source}（本地缓存）；近10年交易日序列"
    )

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
    """在同一页平铺展示融资融券的两张子图（只读本地缓存）。"""
    try:
        frame, source = get_margin_frame(years=10, local_only=True)
    except Exception as exc:
        st.error(f"融资融券数据读取失败：{exc}")
        st.caption(
            "请先运行 `python examples/observation/update_caches.py macro` 生成缓存。"
        )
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

    st.caption(f"数据源：{source}（本地缓存）；近10年交易日序列")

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
            f'<strong>{float(score):.1f}</strong><small>/20</small>'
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
        color: #344054;
        background: #FFFFFF;
        border: 1px solid #E4E7EC;
        border-radius: 14px;
        padding: 18px 20px;
        margin: 6px 0 22px;
        font-family: "Microsoft YaHei", Arial, sans-serif;
    }
    .value-board-head {
        display: flex;
        align-items: flex-end;
        justify-content: space-between;
        gap: 18px;
        margin: 0 0 14px;
    }
    .value-board-head h2 {
        color: #1D2939;
        font-size: 19px;
        font-weight: 650;
        margin: 0 0 4px;
    }
    .value-board-head p {
        color: #667085;
        font-size: 12px;
        margin: 0;
    }
    .value-coverage {
        flex: 0 0 auto;
        color: #667085;
        font-size: 12px;
        text-align: right;
    }
    .value-coverage strong {
        display: block;
        color: #1D2939;
        font-size: 18px;
        margin-bottom: 2px;
    }
    .value-table-scroll {
        overflow-x: auto;
        border: 1px solid #E4E7EC;
        border-radius: 10px;
    }
    .value-table {
        width: 100%;
        min-width: 1200px;
        border-collapse: separate;
        border-spacing: 0;
        background: #FFFFFF;
        font-size: 13px;
        white-space: nowrap;
    }
    .value-table th {
        position: sticky;
        top: 0;
        z-index: 2;
        color: #475467;
        background: #F9FAFB;
        font-size: 12px;
        font-weight: 600;
        text-align: center;
        padding: 11px 10px;
        border-bottom: 1px solid #E4E7EC;
    }
    .value-table td {
        height: 54px;
        color: #344054;
        text-align: center;
        padding: 8px;
        border-bottom: 1px solid #F2F4F7;
    }
    .value-table tbody tr:last-child td { border-bottom: 0; }
    .value-table tbody tr:hover td { background: #F9FAFB; }
    .value-table .sticky-index {
        position: sticky;
        left: 0;
        z-index: 1;
        width: 195px;
        min-width: 175px;
        max-width: 195px;
        text-align: left;
        padding-left: 12px;
        background: #FFFFFF;
        box-shadow: 8px 0 16px -18px #101828;
    }
    .value-table th.sticky-index {
        z-index: 3;
        background: #F9FAFB;
    }
    .value-table tbody tr:hover .sticky-index { background: #F9FAFB; }
    .index-name {
        display: flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
        margin-bottom: 4px;
    }
    .index-name strong {
        flex: 1 1 auto;
        min-width: 0;
        overflow: hidden;
        color: #1D2939;
        font-size: 13px;
        font-weight: 650;
        text-overflow: ellipsis;
    }
    .etf-codes {
        color: #98A2B3;
        font-size: 11px;
        max-width: 172px;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .status-badge {
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 2px 7px;
        font-size: 10px;
        font-weight: 600;
    }
    .status-low {
        color: #067647;
        background: #ECFDF3;
        border-color: #ABEFC6;
    }
    .status-mid {
        color: #175CD3;
        background: #EFF8FF;
        border-color: #B2DDFF;
    }
    .status-high {
        color: #B42318;
        background: #FEF3F2;
        border-color: #FECDCA;
    }
    .status-empty {
        color: #667085;
        background: #F2F4F7;
        border-color: #E4E7EC;
    }
    .index-code { color: #475467 !important; font-weight: 500; }
    .number-cell { font-weight: 600; }
    .percent-pill {
        position: relative;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 5px;
        min-width: 124px;
        height: 28px;
        padding: 0 8px;
        overflow: hidden;
        border: 1px solid #E4E7EC;
        border-radius: 999px;
        background: #FFFFFF;
    }
    .percent-fill {
        position: absolute;
        inset: 0 auto 0 0;
        background: linear-gradient(90deg, #D1FADF 0%, #FEF0C7 64%, #FEE4E2 100%);
        opacity: .85;
    }
    .percent-pill strong {
        position: relative;
        z-index: 1;
        color: #344054;
        font-size: 12px;
    }
    .percent-pill .metric-score-value,
    .drawdown-pill .metric-score-value {
        color: #475467;
        font-size: 11px;
        font-weight: 600;
    }
    .score-separator {
        position: relative;
        z-index: 1;
        color: #98A2B3;
        font-size: 11px;
    }
    .yield-cell { color: #067647 !important; font-weight: 600; }
    .roe-cell { color: #175CD3 !important; font-weight: 600; }
    .drawdown-pill {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        min-width: 128px;
        padding: 5px 10px;
        color: #175CD3;
        background: #EFF8FF;
        border: 1px solid #B2DDFF;
        border-radius: 999px;
        font-weight: 600;
    }
    .total-score-cell { min-width: 148px; }
    .total-score-pill {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 3px;
        padding: 5px 9px;
        border: 1px solid transparent;
        border-radius: 999px;
        white-space: nowrap;
    }
    .total-score-pill strong { font-size: 13px; }
    .total-score-pill small { color: inherit; opacity: .75; }
    .tier-label {
        margin-left: 4px;
        padding-left: 7px;
        border-left: 1px solid currentColor;
        font-size: 10px;
        font-weight: 600;
    }
    .tier-low {
        color: #B42318;
        background: #FEF3F2;
        border-color: #FECDCA;
    }
    .tier-below {
        color: #B54708;
        background: #FFFAEB;
        border-color: #FEDF89;
    }
    .tier-mid {
        color: #475467;
        background: #F2F4F7;
        border-color: #E4E7EC;
    }
    .tier-above {
        color: #0E7090;
        background: #ECFDFF;
        border-color: #A5F0FC;
    }
    .tier-high {
        color: #067647;
        background: #ECFDF3;
        border-color: #ABEFC6;
    }
    .total-score-empty { color: #98A2B3; }
    .empty-cell { color: #98A2B3; }
    .row-empty .index-name strong { color: #98A2B3; }
    .value-note {
        margin: 12px 4px 2px;
        color: #667085;
        font-size: 11px;
        line-height: 1.7;
    }
    @media (max-width: 700px) {
        .value-dashboard { padding: 12px; }
        .value-board-head h2 { font-size: 17px; }
        .value-coverage strong { font-size: 15px; }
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
        + "估值评分 =（PE评分 + PB评分）/ 2，满分 10 分；"
        + "回撤分数 = 10 × |当前回撤| / |历史最大回撤|，并限制在 0–10 分。"
        + "总评分 = 估值评分 + 回撤评分（满分 20），"
        + "按 0–4、4–8、8–12、12–16、16–20 分分为五档；"
        + "PE、PB 或回撤任一项缺失时估值评分与总评分留空，并按缺失排在末尾，"
        + "不会把缺失值当作 0 分。"
        + escape(drawdown_window_note)
        + "</p>"
        + "</section>"
    )


# ============================================================
# 资金规模图表
# ============================================================

def make_flow_figure(series, height=360, show_legend=False):
    """
    资金规模走势图（时点存量）：
    上方：每日资金规模曲线
    下方：较上一交易日规模变化柱状图（增加红、减少绿）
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
            "资金规模（亿元，时点存量）",
            "较上一交易日规模变化（亿元）",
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

    # --------------------------------------------------------
    # 资金规模：加粗蓝色曲线 + 淡填充，展示每日时点存量。
    # --------------------------------------------------------

    fig.add_trace(
        go.Scatter(
            x=series.index,
            y=series.values,
            mode="lines",
            name="资金规模",
            line=dict(
                color=COLOR_CUMULATIVE,
                width=2.8,
            ),
            fill="tozeroy",
            fillcolor="rgba(37,99,235,0.10)",
            hovertemplate=(
                "%{x|%Y-%m-%d}"
                "<br>资金规模：%{y:,.2f} 亿元"
                "<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )

    # --------------------------------------------------------
    # 较上一交易日规模变化：红增绿减的柱状图。
    # --------------------------------------------------------

    daily_change = series.diff()
    bar_colors = [
        COLOR_INFLOW if value > 0 else (COLOR_OUTFLOW if value < 0 else COLOR_ZERO)
        for value in daily_change.values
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
            x=daily_change.index,
            y=daily_change.values,
            width=bar_width,
            name="较上日规模变化",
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
                "<br>较上日规模变化：%{y:,.2f} 亿元"
                "<extra></extra>"
            ),
        ),
        row=2,
        col=1,
    )

    # --------------------------------------------------------
    # 零轴：比普通网格线稍明显。
    # --------------------------------------------------------

    # 规模曲线恒为正，不需要零轴；仅下方「较上日变化」需要零轴。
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
    chart_key=None,
):
    """统一渲染资金规模走势图（时点存量 + 较上日变化）。"""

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
        key=chart_key,
    )


# ============================================================
# 页面标题与导航
# ============================================================

st.title("📈 宽基 ETF 研究看板")

with st.sidebar:
    st.header("📌 页面导航")
    section_options = [
        "资金规模",
        "指数估值",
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

    if selected_section == "指数估值":
        st.subheader("指数估值")
        st.radio(
            "指数估值",
            options=[
                "宽基指数估值",
                "行业指数估值",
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

    st.divider()
    st.caption(
        "本看板只读取 output/ 下的本地缓存，"
        "不会联网、采集或更新数据。"
    )


# ============================================================
# 资金规模页面
# ============================================================
def render_flow_tab(sidebar_controls):
    with sidebar_controls:

        st.header("⚙️ 筛选")

        st.subheader("ETF 分类")

        selected_group = st.selectbox(
            "选择页面",
            options=["总览"] + list(ETF_GROUPS.keys()) + ["单只 ETF"],
            index=0,
        )

        st.divider()
        st.subheader("日期范围")
        date_range_controls = st.empty()

    # ============================================================
    # 读取本地数据
    # ============================================================

    detail, category, status, error = load_local_flow()

    if detail is None:
        st.warning(error)
        st.caption(
            "数据采集由独立程序负责：`python examples/observation/etf_flow.py`。"
            "看板只读取 output/fundflow_cache/etf_daily/*.pkl（已含资金规模 Scale）。"
        )
        return

    if detail.empty or category.empty:
        st.warning(
            "本地 etf_daily 缓存没有可展示的数据，请先运行采集程序。"
        )
        return


    # ============================================================
    # 日期范围筛选
    # ============================================================

    # 业务起始日期为 2024-01-01；缓存中更早的历史行仍保留，只是不参与展示。
    business_start = pd.Timestamp(FLOW_DISPLAY_START).date()
    raw_min = detail.index.min().date()
    date_min = max(raw_min, business_start)
    date_max = detail.index.max().date()

    detail = detail.loc[detail.index.date >= date_min]
    category = category.loc[category.index.date >= date_min]

    detail_has_data = detail.dropna(how="all")
    last_data_date = (
        detail_has_data.index.max().date()
        if not detail_has_data.empty
        else None
    )


    with date_range_controls.container():
        # 默认从业务起始日展示，若本地数据起点更晚则就近取数据起点。
        default_start = max(date_min, business_start)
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

    # 覆盖度：份额或净值缺失的 ETF 资金规模为 NaN，据此提示不完整，避免误读为完整总额。
    coverage = flow_coverage(detail_filtered)
    incomplete = (
        coverage.loc[~coverage["完整"]]
        if not coverage.empty
        else coverage
    )

    def render_coverage_warning(names=None):
        if incomplete.empty:
            return
        rows = incomplete
        if names is not None:
            rows = rows.loc[rows["名称"].isin(names)]
        if rows.empty:
            return
        parts = [
            f"{row['名称']}（{row['已覆盖']}/{row['应覆盖']}）"
            for _, row in rows.iterrows()
            if row["应覆盖"] > 0
        ]
        if parts:
            st.warning(
                "以下分类的最新交易日成分不完整，汇总值仅覆盖已取到数据的 ETF："
                + "；".join(parts)
                + "。缺失项不会补 0，也不会被当作完整市场总额。"
            )


    # ============================================================
    # 页面一：总览
    # ============================================================

    if selected_group == "总览":

        total_series = detail_filtered["合计"].dropna()

        if total_series.empty:
            st.warning("全部合计暂无有效数据。")
            return

        total_summary = get_scale_summary(total_series)

        # --------------------------------------------------------
        # 顶部：各指数区间资金规模
        # --------------------------------------------------------

        summary_board = {"全部合计": total_series}
        summary_board.update(
            {
                name: category_filtered[name]
                for name in INDEX_NAMES
                if name in category_filtered.columns
            }
        )
        render_scale_summary_table(
            pd.DataFrame(summary_board),
            sort_by_scale=True,
            pinned=("全部合计",),
        )

        render_coverage_warning()

        st.divider()

        # --------------------------------------------------------
        # 顶部统计指标
        # --------------------------------------------------------

        metric1, metric2, metric3, metric4 = st.columns(4)

        metric1.metric(
            "最新交易日资金规模",
            format_yuan(total_summary["latest"]),
            delta=total_summary["end_date"].strftime("%Y-%m-%d"),
        )

        pct = total_summary["change_pct"]
        metric2.metric(
            f"[{total_summary['start_date']:%Y.%m.%d}至今]规模变化",
            format_yuan(total_summary["change"]),
            delta=f"{pct:+.2f}%" if pd.notna(pct) else None,
        )

        metric3.metric(
            f"区间最高规模（{total_summary['high_date']:%Y-%m-%d}）",
            format_yuan(total_summary["high"]),
        )

        metric4.metric(
            f"区间最低规模（{total_summary['low_date']:%Y-%m-%d}）",
            format_yuan(total_summary["low"]),
        )

        st.divider()

        # --------------------------------------------------------
        # 全部合计：独占整行
        # --------------------------------------------------------

        render_flow_chart(
            "全部合计 · 资金规模走势",
            total_series,
            height=480,
            show_legend=True,
        )

        st.divider()

        # --------------------------------------------------------
        # 8个指数：两列四行
        # --------------------------------------------------------

        st.subheader("8 大指数 · 资金规模走势")

        st.caption(
            "各指数独立展示每日资金规模（时点存量）和较上一交易日规模变化。"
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
                        f"{index_name} · 资金规模走势",
                        index_series,
                        height=330,
                        summary=format_scale_summary(
                            get_scale_summary(index_series)
                        ),
                        chart_key=f"scale_overview_{index_name}",
                    )


    # ============================================================
    # 页面二：单个 ETF 分类
    # ============================================================

    elif selected_group != "单只 ETF":

        selected_pool = ETF_GROUPS[selected_group]

        # 当前分类所有 ETF 名称（来自分类池，不依赖 CSV 列）。
        etf_names = list(selected_pool.keys())

        pool_status = (
            status.set_index("名称")
            if status is not None and not status.empty
            else None
        )

        # 有有效资金规模数据的标的；其余为缺失项。
        available_names = [
            name for name in etf_names
            if name in detail_filtered.columns
            and detail_filtered[name].notna().any()
        ]
        missing_names = [name for name in etf_names if name not in available_names]

        if not available_names:
            st.warning("当前分类没有可展示的 ETF 数据。")
            for name in missing_names:
                reason = (
                    pool_status.loc[name, "原因"]
                    if pool_status is not None and name in pool_status.index
                    else "无有效资金规模数据"
                )
                st.caption(f"· {name}：{reason}")
            return

        group_total = detail_filtered[available_names].sum(
            axis=1,
            min_count=1,
        ).dropna()
        group_summary = get_scale_summary(group_total)

        # --------------------------------------------------------
        # 顶部：分类内 ETF 区间资金规模
        # --------------------------------------------------------

        summary_board = {"分类合计": group_total}
        summary_board.update(
            {name: detail_filtered[name] for name in available_names}
        )
        render_scale_summary_table(
            pd.DataFrame(summary_board),
            title=f"{selected_group} · 区间资金规模一览",
        )

        render_coverage_warning(names=[selected_group])

        st.divider()

        st.subheader(f"{selected_group} · ETF 资金规模走势")
        st.caption(format_scale_summary(group_summary))
        st.caption(
            f"当前分类包含 {len(available_names)} 只 ETF，"
            "每只 ETF 独立展示每日资金规模和较上日规模变化。"
            "分类合计按日期汇总各 ETF 当日资金规模。"
        )

        # 分类统计指标。
        metric1, metric2, metric3, metric4, metric5 = st.columns(5)

        group_pct = group_summary["change_pct"] if group_summary else None
        metric1.metric(
            "分类最新交易日资金规模",
            format_yuan(group_summary["latest"]) if group_summary else "—",
        )

        metric2.metric(
            (
                f"[{group_summary['start_date']:%Y.%m.%d}至今]规模变化"
                if group_summary else "规模变化"
            ),
            format_yuan(group_summary["change"]) if group_summary else "—",
            delta=f"{group_pct:+.2f}%" if group_pct is not None and pd.notna(group_pct) else None,
        )

        metric3.metric(
            (
                f"区间最高（{group_summary['high_date']:%Y-%m-%d}）"
                if group_summary else "区间最高"
            ),
            format_yuan(group_summary["high"]) if group_summary else "—",
        )

        metric4.metric(
            (
                f"区间最低（{group_summary['low_date']:%Y-%m-%d}）"
                if group_summary else "区间最低"
            ),
            format_yuan(group_summary["low"]) if group_summary else "—",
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
                        summary=format_scale_summary(
                            get_scale_summary(etf_series),
                            include_change=False,
                        ),
                        chart_key=f"scale_group_{selected_group}_{etf_code}",
                    )

        if missing_names:
            st.info(
                f"以下 {len(missing_names)} 只 ETF 暂无有效资金规模数据，未绘制曲线："
                + "、".join(missing_names)
                + "。"
            )


    # ============================================================
    # 页面三：单只 ETF
    # ============================================================

    else:
        all_etfs = {
            f"{name}（{code}）": (name, code)
            for name, code in ALL_FLOW_ETF_POOL.items()
        }
        labels = [
            label for label, (name, _) in all_etfs.items()
            if name in detail_filtered.columns
            and detail_filtered[name].notna().any()
        ]

        if not labels:
            st.warning("本地缓存中没有可展示的 ETF 数据。")
            return

        selected_label = st.selectbox(
            "选择 ETF",
            options=labels,
            index=0,
            key="fundflow_single_etf",
        )
        etf_name, etf_code = all_etfs[selected_label]
        etf_series = detail_filtered[etf_name].dropna()

        if etf_series.empty:
            st.warning(f"{etf_name}（{etf_code}）在当前日期范围内没有数据。")
            return

        etf_summary = get_scale_summary(etf_series)

        st.subheader(f"{etf_name}（{etf_code}） · 单只 ETF 资金规模")

        render_scale_summary_table(
            pd.DataFrame({selected_label: etf_series}),
            title="区间资金规模一览",
        )

        st.divider()

        etf_pct = etf_summary["change_pct"] if etf_summary else None
        metric1, metric2, metric3, metric4 = st.columns(4)
        metric1.metric(
            "最新交易日资金规模",
            format_yuan(etf_summary["latest"]) if etf_summary else "—",
        )
        metric2.metric(
            (
                f"[{etf_summary['start_date']:%Y.%m.%d}至今]规模变化"
                if etf_summary else "规模变化"
            ),
            format_yuan(etf_summary["change"]) if etf_summary else "—",
            delta=f"{etf_pct:+.2f}%" if etf_pct is not None and pd.notna(etf_pct) else None,
        )
        metric3.metric(
            (
                f"区间最高（{etf_summary['high_date']:%Y-%m-%d}）"
                if etf_summary else "区间最高"
            ),
            format_yuan(etf_summary["high"]) if etf_summary else "—",
        )
        metric4.metric(
            (
                f"区间最低（{etf_summary['low_date']:%Y-%m-%d}）"
                if etf_summary else "区间最低"
            ),
            format_yuan(etf_summary["low"]) if etf_summary else "—",
        )

        st.divider()

        render_flow_chart(
            f"{etf_name} · 资金规模走势",
            etf_series,
            height=460,
            show_legend=True,
            summary=format_scale_summary(etf_summary),
            chart_key=f"scale_single_{etf_code}",
        )

        st.divider()
        st.subheader("日度明细")
        detail_view = pd.DataFrame(
            {
                "日期": etf_series.index.strftime("%Y-%m-%d"),
                "资金规模（亿元）": etf_series.round(4).to_numpy(),
                "较上日变化（亿元）": etf_series.diff().round(4).to_numpy(),
            }
        ).set_index("日期")
        st.dataframe(
            detail_view.iloc[::-1],
            use_container_width=True,
            height=360,
        )


    # ============================================================
    # 数据说明
    # ============================================================

    st.divider()

    st.caption(
        "资金规模口径：每日资金规模（亿元）= 单位净值 × 基金份额 ÷ 1e8，"
        "是每日时点存量，不是资金流，也不是累计资金流。"
        "份额与净值均来自本地缓存，规模由二者逐日本地计算；缺失日期保留 NaN，不补零。"
    )
def render_valuation_tab():
    st.subheader("八大宽基指数估值")

    @st.cache_data(show_spinner="正在读取本地估值缓存...", ttl=3600)
    def load_valuations():
        return get_historical_index_valuations(local_only=True)

    try:
        df_val = load_valuations()
    except Exception as exc:
        st.error(f"读取本地估值缓存失败：{exc}")
        st.caption(
            "估值缓存由独立程序负责更新，看板不会联网补齐数据。"
            "请先运行 `python examples/observation/update_caches.py valuation`。"
        )
        st.stop()

    # ============================================================
    # 最新估值表格（上方）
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
    # 全部指数历史 PE / PB（一行两列平铺）
    # ============================================================

    st.markdown("### 八大指数历史 PE / PB")

    for index_name in INDEX_POOL.keys():
        _render_valuation_index_row(
            index_name,
            load_history=lambda metric, name=index_name: (
                get_index_valuation_history(name, metric=metric, local_only=True)
            ),
            key_prefix="broad_valuation",
        )

    st.caption(
        "曲线取本地 PE/PB 缓存（韭圈儿历史序列，近十年）；"
        "虚线为数据层给出的 P25/P75 分位参考线。"
    )


VALUATION_PE_COLOR = "#2563EB"
VALUATION_PB_COLOR = "#E53935"
VALUATION_PERCENTILE_COLOR = "#98A2B3"


def _prepare_valuation_frame(history, years=10):
    """
    统一清洗估值历史序列，返回近 N 年区间。

    只读取数据层已算好的 ``p25`` / ``p75`` 字段，不重新计算分位数。
    """

    if history is None or len(history) == 0:
        return None

    frame = history.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["date", "value"]).sort_values("date")
    if frame.empty:
        return None

    if years:
        cutoff = frame["date"].max() - pd.DateOffset(years=int(years))
        frame = frame.loc[frame["date"] >= cutoff]
    if frame.empty:
        return None

    for column in ("p25", "p75"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

    return frame


def _first_percentile(frame, column):
    """取数据层给出的分位值；缺失时返回 None，不自行计算。"""

    if frame is None or column not in frame.columns:
        return None
    values = frame[column].dropna()
    if values.empty:
        return None
    return float(values.iloc[0])


def _make_metric_valuation_chart(
    history,
    index_name,
    metric,
    color,
    height=300,
    years=10,
):
    """
    单指标历史估值图：一条估值曲线 + P25/P75 分位虚线。

    返回 ``(fig, missing_percentiles)``；无可用数据时返回 ``(None, [])``。
    """

    frame = _prepare_valuation_frame(history, years=years)
    if frame is None:
        return None, []

    current = float(frame["value"].iloc[-1])

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=frame["date"],
            y=frame["value"],
            mode="lines",
            name=metric,
            line=dict(color=color, width=2.0),
            hovertemplate=(
                "%{x|%Y-%m-%d}"
                f"<br>{metric}：%{{y:.2f}}"
                "<extra></extra>"
            ),
        )
    )

    missing = []
    for column, label, position in (
        ("p25", "P25", "bottom right"),
        ("p75", "P75", "top right"),
    ):
        value = _first_percentile(frame, column)
        if value is None:
            missing.append(label)
            continue
        fig.add_hline(
            y=value,
            line_dash="dash",
            line_width=1.1,
            line_color=VALUATION_PERCENTILE_COLOR,
            opacity=0.75,
            annotation_text=f"{label} {value:.2f}",
            annotation_position=position,
            annotation_font=dict(size=9, color="#667085"),
        )

    fig.update_layout(
        title=dict(
            text=f"{index_name} {metric}（当前 {current:.2f}）",
            font=dict(size=12, color=COLOR_TEXT),
        ),
        template="plotly_white",
        height=height,
        margin=dict(l=44, r=28, t=46, b=34),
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
        title_text=metric,
        title_font=dict(size=9, color="#667085"),
        tickfont=dict(size=9, color="#667085"),
        gridcolor=COLOR_GRID,
        gridwidth=0.7,
        zeroline=False,
        showline=False,
        fixedrange=True,
        autorange=True,
    )
    return fig, missing


def _render_valuation_index_row(index_name, load_history, key_prefix):
    """
    单个指数一行两列：左 PE、右 PB，各自独立纵轴。

    ``load_history(metric)`` 返回该指标的历史序列，由调用方决定数据来源。
    """

    left_col, right_col = st.columns(2, gap="large")

    for column, metric, color in (
        (left_col, "PE", VALUATION_PE_COLOR),
        (right_col, "PB", VALUATION_PB_COLOR),
    ):
        with column:
            try:
                history = load_history(metric)
            except Exception as exc:
                st.warning(f"{index_name} {metric} 读取失败：{exc}")
                continue

            fig, missing = _make_metric_valuation_chart(
                history,
                index_name,
                metric,
                color,
                height=300,
            )
            if fig is None:
                st.warning(f"{index_name} {metric} 历史数据为空")
                continue

            st.plotly_chart(
                fig,
                use_container_width=True,
                theme=None,
                config=PLOTLY_CONFIG,
                key=f"{key_prefix}_{index_name}_{metric}",
            )
            if missing:
                st.caption(
                    f"{index_name} {metric} 缺少 {'、'.join(missing)} "
                    "分位数据，未绘制对应参考线。"
                )


def _load_industry_page_snapshot():
    """只读行业估值快照，绝不联网。"""

    try:
        with st.spinner("正在读取本地行业估值缓存..."):
            snapshot = load_industry_valuation_snapshot()
    except Exception as exc:
        st.error(f"读取本地行业估值缓存失败：{exc}")
        st.caption(
            "行业估值缓存由独立程序负责更新，看板不会联网补齐数据。"
            "请先运行 `python examples/observation/update_caches.py industry`。"
        )
        st.stop()

    st.caption(
        "数据源：本地行业指数估值快照；"
        f"数据截至 {snapshot.get('api', {}).get('data_as_of', '未知')}。"
    )
    return snapshot


def _render_industry_table(snapshot):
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


def _render_industry_charts(snapshot):
    """13 个行业指数近十年 PE/PB：每个指数一行，左 PE 右 PB。"""

    histories = {}
    for name in INDUSTRY_ORDER:
        code = INDUSTRY_INDEX_POOL[name]["code"]
        for metric in ("PE", "PB"):
            try:
                histories[(name, metric)] = get_industry_history(
                    code,
                    metric=metric,
                    years=10,
                    data=snapshot,
                )
            except Exception:
                histories[(name, metric)] = None

    for name in INDUSTRY_ORDER:
        _render_valuation_index_row(
            name,
            load_history=lambda metric, key=name: histories[(key, metric)],
            key_prefix="industry_valuation",
        )

    st.caption(
        "曲线取本地行业估值快照中的近十年 PE/PB 日频序列；"
        "虚线为快照给出的 P25/P75 分位参考线。"
    )


def render_industry_valuation_page():
    st.subheader("行业指数估值")
    snapshot = _load_industry_page_snapshot()

    _render_industry_table(snapshot)

    st.divider()
    st.subheader("行业指数近十年 PE / PB")
    _render_industry_charts(snapshot)


def render_value_tab():
    """性价比看板：只读本地快照，绝不联网。"""

    @st.cache_data(show_spinner=False, ttl=3600)
    def load_jiucaishuo_valuations(index_codes):
        return get_jiucaishuo_index_valuations(
            index_codes,
            local_only=True,
        )

    @st.cache_data(show_spinner=False, ttl=3600)
    def load_jiucaishuo_performance(code):
        return get_jiucaishuo_performance(
            code,
            period="y10",
            local_only=True,
        )

    @st.cache_data(show_spinner=False, ttl=3600)
    def load_danjuan_valuations():
        return get_danjuan_index_valuations(local_only=True)

    try:
        with st.spinner("正在读取本地估值与回撤缓存..."):
            valuation_data = load_jiucaishuo_valuations(
                tuple(VALUE_BOARD_INDEX_POOL.values())
            )
    except (RuntimeError, ValueError) as exc:
        st.error(f"读取本地韭圈儿估值缓存失败：{exc}")
        st.caption(
            "性价比看板缓存由独立程序负责更新，看板不会联网补齐数据。"
            "请先运行 `python examples/observation/update_caches.py value`。"
        )
        return

    try:
        danjuan_data = load_danjuan_valuations()
    except (RuntimeError, ValueError) as exc:
        danjuan_data = pd.DataFrame()
        st.warning(f"本地蛋卷快照不可用，将仅显示韭圈儿数据：{exc}")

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
            "本地快照中缺少以下指数估值："
            + "、".join(missing_valuations)
        )
    if performance_errors:
        st.warning(
            "部分指数回撤缓存缺失："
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


if selected_section == "资金规模":
    render_flow_tab(flow_sidebar)
elif selected_section == "指数估值":
    if index_view == "宽基指数估值":
        render_valuation_tab()
    else:
        render_industry_valuation_page()
elif selected_section == "市场环境":
    if market_area == "国债收益率":
        render_macro_treasury_page()
    else:
        render_macro_margin_page()
else:
    render_value_tab()


# 页面末尾注入：横轴缩放后纵轴自动适配可见区间（对所有 Plotly 图表生效）。
enable_chart_autoscale_y()
