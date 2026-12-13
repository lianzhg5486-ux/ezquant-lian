"""
离线自检入口
============
`python -m tech_analysis`            用合成行情验证指标计算链路
`python -m tech_analysis --etf 沪深300ETF`  拉取真实行情并打印最新快照

技术分析程序统一放在本包内；联网取数仍走 ezquant.data，保持单一数据源。
"""

from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

from tech_analysis.signals import latest_snapshot


def _force_utf8_stdout() -> None:
    """Windows 控制台默认不是 UTF-8，避免中文指标标签乱码。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _synthetic_frame(days: int = 260, seed: int = 7) -> pd.DataFrame:
    """构造一段带趋势与波动的合成日线，用于离线自检。"""
    rng = np.random.default_rng(seed)
    index = pd.bdate_range("2024-01-01", periods=days)
    steps = rng.normal(0.0004, 0.012, days)
    close = 100 * np.exp(np.cumsum(steps))
    close_series = pd.Series(close, index=index)
    return pd.DataFrame(
        {
            "Open": close_series.shift(1).fillna(close_series.iloc[0]),
            "High": close_series * 1.008,
            "Low": close_series * 0.992,
            "Close": close_series,
            "Volume": rng.integers(800_000, 2_000_000, days).astype(float),
        },
        index=index,
    )


def _print_snapshot(snapshot: pd.Series, title: str) -> None:
    columns = [
        "Close",
        "MA5",
        "MA20",
        "MA60",
        "RSI14",
        "dif",
        "dea",
        "macd",
        "boll_upper",
        "boll_lower",
        "trend",
        "cross",
        "rsi_state",
        "boll_state",
    ]
    print(f"\n{title}（{snapshot.name:%Y-%m-%d}）")
    print("-" * 46)
    for column in columns:
        if column in snapshot.index and pd.notna(snapshot[column]):
            value = snapshot[column]
            if isinstance(value, (int, float, np.floating)):
                print(f"{column:<12}{value:>14.4f}")
            else:
                print(f"{column:<12}{value:>14}")


def main(argv=None) -> int:
    _force_utf8_stdout()
    parser = argparse.ArgumentParser(description="技术分析模块自检")
    parser.add_argument(
        "--etf",
        help="ETF 名称或代码；省略时使用合成行情离线自检",
    )
    parser.add_argument("--start", default="2023-01-01", help="真实行情起始日期")
    args = parser.parse_args(argv)

    if args.etf:
        from ezquant.data import get_etf

        frame = get_etf(args.etf, start=args.start)
        title = f"{args.etf} 技术指标快照"
    else:
        frame = _synthetic_frame()
        title = "合成行情技术指标快照"

    _print_snapshot(latest_snapshot(frame), title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
