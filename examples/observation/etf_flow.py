"""
ETF 资金流看板示例
==================
沪深300 ETF 最近 N 个交易日每日净流入。

口径：
净流入 = (当日份额 - 上一交易日份额) × 当日单位净值 / 1e8

用法：
python examples/observation/etf_flow.py
"""

import sys
import os

sys.path.insert(
    0,
    os.path.dirname(
        os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))
        )
    )
)

import pandas as pd

from ezquant.fundflow import (
    get_flow_board,
    format_flow_board,
    list_flow_etfs,
)


def main():

    # 1. 查看沪深300 ETF 篮子
    pool = list_flow_etfs()

    print("沪深300 资金流 ETF 篮子：")

    for name, code in pool.items():
        print(f"  {name:<16} {code}")

    # 2. 获取资金流数据
    board = get_flow_board(days=22)

    print("\n沪深300 分类净流入 · 最近22个交易日（亿元）")
    print("口径：份额变化 × 资金归属日单位净值（估算）")

    print(format_flow_board(board))

    # 3. 各 ETF 累计净流入
    print("\n各 ETF 近22日累计净流入（亿元）：")

    cum = (
        board.drop(columns=["合计"])
        .sum()
        .sort_values(ascending=False)
    )

    print(cum.round(2).to_string())

    # 4. 导出 CSV
    output = os.path.join(
        os.path.dirname(
            os.path.dirname(
                os.path.dirname(os.path.abspath(__file__))
            )
        ),
        "output"
    )

    os.makedirs(output, exist_ok=True)

    board.to_csv(
        os.path.join(output, "沪深300ETF_资金流看板.csv"),
        encoding="utf-8-sig"
    )

    print(f"\n文件已保存到：{output}")


if __name__ == "__main__":

    pd.set_option(
        "display.unicode.east_asian_width",
        True
    )

    main()