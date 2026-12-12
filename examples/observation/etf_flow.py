"""
宽基 ETF 历史资金流看板
======================
运行：
    python examples/observation/etf_flow.py

首次运行会从2020年开始回补历史数据，耗时取决于交易所接口速度。
成功获取的数据会缓存在 output/fundflow_cache，后续运行优先读取缓存。
本程序只采集一次71只ETF明细，再由明细生成分类汇总。
"""

import sys#导入工具与确定项目根目录
from pathlib import Path#pathlib 是Python自带的路径处理工具

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))#这几行代码的主要目的只有一个：让Python知道项目根目录在哪里，从而能够正确导入项目里的 ezquant 包

import matplotlib#导入绘图和数据处理工具
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

from ezquant.fundflow import (#导入资金流函数，从 ezquant.fundflow 这个文件中，把 get_flow_board 函数导入当前程序
    ALL_FLOW_ETF_POOL,
    FLOW_ETF_POOLS,
    DEFAULT_START,
    get_flow_board,
    build_flow_category_board,
    format_flow_board,
)

#到这里，程序还没有开始获取ETF数据，也没有绘制图表。它只是完成了运行环境准备和工具导入

def _prepare_matplotlib():#绘图环境配置，带单个下划线，通常表示这是模块内部使用的辅助函数
    plt.rcParams["font.sans-serif"] = [#设置Matplotlib的绘图参数
        "Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"#设置中文字体
    ]
    plt.rcParams["axes.unicode_minus"] = False#设置负号正常显示
    plt.rcParams["figure.dpi"] = 130#设置图表分辨率
    plt.rcParams["savefig.dpi"] = 180#设置图表分辨率


def _draw_flow_pair(fig, spec, series, title, show_year_labels=True):#核心绘图函数
    """在一个GridSpec格子内绘制累计曲线+日度正负柱状图。"""
    sub = spec.subgridspec(2, 1, height_ratios=[2.0, 1.0], hspace=0.035)
    ax_cum = fig.add_subplot(sub[0])
    ax_daily = fig.add_subplot(sub[1], sharex=ax_cum)

    series = pd.to_numeric(series, errors="coerce").sort_index()
    series.index = pd.to_datetime(series.index)
    cumulative = series.cumsum()

    ax_cum.plot(series.index, cumulative, linewidth=1.15, color="#2878B5")
    ax_cum.axhline(0, linewidth=0.55, color="0.55")
    ax_cum.set_title(title, fontsize=9, loc="left", pad=3)
    ax_cum.grid(True, axis="y", alpha=0.22, linewidth=0.5)
    ax_cum.tick_params(axis="x", labelbottom=False, length=2, labelsize=7)
    ax_cum.tick_params(axis="y", labelsize=7)
    ax_cum.margins(x=0.005)

    colors = ["#D9534F" if pd.notna(v) and v < 0 else "#2E9D65" for v in series]
    ax_daily.bar(series.index, series.values, width=1.0, color=colors, linewidth=0)
    ax_daily.axhline(0, linewidth=0.65, color="0.35")
    ax_daily.grid(True, axis="y", alpha=0.22, linewidth=0.5)
    ax_daily.tick_params(axis="y", labelsize=7)
    ax_daily.tick_params(axis="x", labelsize=7, length=2)
    ax_daily.xaxis.set_major_locator(mdates.YearLocator())
    ax_daily.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    if not show_year_labels:
        ax_daily.tick_params(axis="x", labelbottom=False)
    return ax_cum, ax_daily


def plot_total_flow(board, output_path):
    """总览：全部ETF合计日度资金流。"""
    series = board["合计"] if "合计" in board.columns else board.sum(axis=1, min_count=1)
    fig = plt.figure(figsize=(15, 6.2), constrained_layout=False)
    spec = fig.add_gridspec(1, 1, left=0.065, right=0.985, top=0.94, bottom=0.10)
    _draw_flow_pair(fig, spec[0], series, "宽基ETF全部合计 · 资金流（亿元）")
    fig.savefig(output_path, bbox_inches="tight")
    plt.close(fig)


def plot_category_flow(category_board, output_path):
    """分类：8个指数类别+全部合计，3×3排列。"""
    names = list(FLOW_ETF_POOLS.keys()) + ["全部合计"]
    fig = plt.figure(figsize=(18, 13), constrained_layout=False)
    outer = fig.add_gridspec(
        3, 3, left=0.055, right=0.99, top=0.965, bottom=0.07,
        wspace=0.20, hspace=0.23
    )
    for i, name in enumerate(names):
        row, col = divmod(i, 3)
        _draw_flow_pair(
            fig, outer[row, col], category_board[name], name,
            show_year_labels=True
        )
    fig.savefig(output_path, bbox_inches="tight")
    plt.close(fig)


def main():
    _prepare_matplotlib()
    output = ROOT / "output"
    output.mkdir(parents=True, exist_ok=True)

    start = DEFAULT_START
    print(f"开始获取宽基ETF历史资金流：{start} 至今")
    print(f"ETF数量：{len(ALL_FLOW_ETF_POOL)}")

    # 只进行一次全量数据采集：全部ETF明细+合计
    detail = get_flow_board(
        etf_pool=ALL_FLOW_ETF_POOL,
        start=start,
        include_total=True,
        # 并发沿用 fundflow.SSE_MAX_WORKERS（默认 3）。
        sh_request_interval=1.0,
        sh_max_retries=3,
    )
    detail_csv = output / "宽基ETF_日度资金流.csv"
    detail.to_csv(detail_csv, encoding="utf-8-sig")

    # 分类汇总完全由detail内存数据计算，不再请求交易所或净值接口
    category = build_flow_category_board(detail.drop(columns=["合计"], errors="ignore"))
    category_csv = output / "宽基ETF_指数分类日度资金流.csv"
    category.to_csv(category_csv, encoding="utf-8-sig")

    total_png = output / "宽基ETF_全部资金流.png"
    category_png = output / "宽基ETF_指数分类资金流.png"
    plot_total_flow(detail, total_png)
    plot_category_flow(category, category_png)

    print("\n最近22个交易日资金流：")
    print(format_flow_board(detail.tail(22)))
    print("\n累计净流入排名（亿元）：")
    ranking = (
        detail.drop(columns=["合计"], errors="ignore")
        .sum(min_count=1).sort_values(ascending=False)
    )
    print(ranking.round(2).to_string())

    print("\n输出完成：")
    for path in [detail_csv, category_csv, total_png, category_png]:
        print(f"  {path}")


if __name__ == "__main__":
    pd.set_option("display.unicode.east_asian_width", True)
    main()
