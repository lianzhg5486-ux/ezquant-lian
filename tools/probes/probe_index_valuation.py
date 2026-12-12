"""
指数估值抓取测试 / 使用示例
===========================

运行：
    python tools/probes/probe_index_valuation.py

说明：
    需要联网；首次运行会请求 6 次估值历史接口（3 个指数 × PE/PB）。
    不写任何文件，只在终端打印结果并做基本校验。

    数据源为 ezquant.index_valuation_GPT（新版模块），
    旧版 ezquant.index_valuation 已随技术分析等模块退出项目。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd

from ezquant.index_valuation_GPT import (
    get_index_valuation,
    get_index_valuation_history,
    resolve_index,
)


# 新版模块默认覆盖 8 个宽基指数；探针仍只校验这三个代表性指数。
PROBE_INDEXES = ("沪深300", "创业板", "中证1000")


DISPLAY_COLUMNS = {
    "name": "指数",
    "index_code": "代码",
    "valuation_date": "估值日期",
    "PE": "PE",
    "PE_p25": "PE25%",
    "PE_p75": "PE75%",
    "PE_percentile": "PE当前分位%",
    "PB": "PB",
    "PB_p25": "PB25%",
    "PB_p75": "PB75%",
    "PB_percentile": "PB当前分位%",
    "history_start": "起始日期",
    "history_end": "结束日期",
    "samples": "样本数",
}


def print_summary(df, title):
    """打印估值汇总表。"""

    columns = [
        "name",
        "index_code",
        "valuation_date",
        "PE",
        "PE_p25",
        "PE_p75",
        "PE_percentile",
        "PB",
        "PB_p25",
        "PB_p75",
        "PB_percentile",
        "samples",
    ]

    table = df[columns].copy()

    for column in ["PE", "PE_p25", "PE_p75", "PB", "PB_p25", "PB_p75"]:
        table[column] = table[column].map(lambda x: f"{x:.2f}")

    print(f"\n=== {title} ===")
    print(table.rename(columns=DISPLAY_COLUMNS).to_string(index=False))


def check_summary(df):
    """基本数据校验。"""

    assert len(df) == len(PROBE_INDEXES), (
        f"预期 {len(PROBE_INDEXES)} 个指数，实际 {len(df)} 个"
    )

    numeric = [
        "PE", "PB",
        "PE_p25", "PE_p75", "PE_percentile",
        "PB_p25", "PB_p75", "PB_percentile",
    ]
    assert df[numeric].notna().all().all(), "存在缺失估值数据"

    assert df["PE"].gt(0).all() and df["PB"].gt(0).all(), "PE/PB 应为正数"

    for metric in ["PE", "PB"]:
        assert (
            df[f"{metric}_p25"] <= df[f"{metric}_p75"]
        ).all(), f"{metric} 25% 分位应小于等于 75% 分位"

        assert df[f"{metric}_percentile"].between(0, 100).all(), (
            f"{metric} 当前百分位应在 0~100 之间"
        )

    assert df["samples"].min() > 2000, "10 年历史样本数偏少，请检查接口"


def main():
    # 1. 名称 / 代码解析
    print("=== 指数名称解析 ===")
    for item in ["沪深300", "创业板", "399006", "000852.SH"]:
        print(f"{item:>12} -> {resolve_index(item)}")

    # 2. 三大指数汇总（新版模块默认覆盖 8 个指数，这里只取探针关注的 3 个）
    frames = [get_index_valuation(name) for name in PROBE_INDEXES]
    summary = pd.concat(frames, ignore_index=True)
    print_summary(summary, "沪深300 / 创业板指 / 中证1000 近10年估值")
    check_summary(summary)
    print("\n数据区间：",
          summary["history_start"].min(),
          "->",
          summary["history_end"].max())

    # 3. 支持用代码或别名查询单个指数
    one = get_index_valuation("000300")
    print_summary(one, "单个指数查询（传入代码 000300）")

    # 4. 原始历史序列
    history = get_index_valuation_history("创业板指", metric="PB")
    print("\n=== 创业板指 PB 历史序列（末尾 5 行） ===")
    print(history.tail(5).to_string(index=False))
    print("区间：", history["date"].min().date(), "->", history["date"].max().date(),
          "样本数：", len(history))

    print("\n全部校验通过。")


if __name__ == "__main__":
    main()
