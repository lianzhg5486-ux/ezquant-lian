
"""
沪深300 ETF 净申购金额观测

运行：
python examples/observation/etf_flow.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib.pyplot as plt

from ezquant.observation.etf_flow import get_etf_flow


def main():
    result = get_etf_flow(
        index_code="000300",
        days=22,
    )

    members = result["members"]
    summary = result["summary"]
    details = result["details"]

    print("\n" + "=" * 65)
    print("沪深300 ETF 净申购金额估算")
    print("=" * 65)

    print(f"\nETF 数量：{len(members)}")

    print("\n【ETF 成员名单】")
    print(members.to_string(index=False))

    print("\n【最近22个交易日净申购金额】单位：亿元")
    print(summary.to_string(index=False))

    latest_date = summary["日期"].max()

    latest = details[
        details["日期"] == latest_date
    ].sort_values(
        "净申购金额_亿元",
        ascending=False,
    )

    print("\n【最新交易日 ETF 明细】")

    print(
        latest[
            [
                "ETF代码",
                "ETF名称",
                "净申购金额_亿元",
                "数据状态",
            ]
        ].to_string(index=False)
    )

    output = ROOT / "output"
    output.mkdir(exist_ok=True)

    summary.to_csv(
        output / "沪深300ETF_每日净申购估算.csv",
        index=False,
        encoding="utf-8-sig",
    )

    details.to_csv(
        output / "沪深300ETF_净申购明细.csv",
        index=False,
        encoding="utf-8-sig",
    )

    plot_data = summary.dropna(
        subset=["净申购金额_亿元"]
    )

    if not plot_data.empty:
        plt.figure(figsize=(13, 5))

        plt.bar(
            plot_data["日期"].dt.strftime("%m-%d"),
            plot_data["净申购金额_亿元"],
        )

        plt.axhline(0, linewidth=0.8)

        plt.title("沪深300 ETF 每日净申购金额估算")
        plt.xlabel("交易日")
        plt.ylabel("净申购金额（亿元）")

        plt.xticks(rotation=45)
        plt.tight_layout()

        plt.savefig(
            output / "沪深300ETF_每日净申购估算.png",
            dpi=150,
        )

        plt.show()

    print(f"\n文件已保存到：{output}")


if __name__ == "__main__":
    main()
