"""一键更新 EAQUANT 全部本地数据。

按顺序执行：
    1. examples/observation/update_caches.py  联网更新五类缓存
    2. tech_analysis.generate_data            增量更新指数与 ETF 技术分析行情缓存
    3. web/export_data.py                     导出前端只读数据快照

技术分析数据的更新区间可通过 --start / --end 指定；默认只更新最近 20 天，
区间之外已有历史缓存保持不变。任一步失败立即停止，使用当前 Python 解释器，
并以项目根目录为工作目录。

运行：
    python tools/update_all.py                              # 默认最近 20 天
    python tools/update_all.py --start 2026-11-01 --end 2026-12-18
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RECENT_DAYS = 20


def _parse_cli_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"日期格式应为 YYYY-MM-DD，实际为 {value!r}"
        ) from exc


def _resolve_date_window(
    start: date | None, end: date | None, today: date
) -> tuple[date, date]:
    """确定技术分析更新区间：默认最近 DEFAULT_RECENT_DAYS 天。"""
    if start is None and end is None:
        return today - timedelta(days=DEFAULT_RECENT_DAYS - 1), today
    upper = end or today
    lower = start or (upper - timedelta(days=DEFAULT_RECENT_DAYS - 1))
    if lower > upper:
        raise ValueError("开始日期不能晚于结束日期")
    return lower, upper


def build_steps(start_date: date | None = None, end_date: date | None = None):
    """构造各步骤命令，并把日期区间透传给 generate_data.py。"""
    generate_command = [sys.executable, "-m", "tech_analysis.generate_data"]
    if start_date is not None:
        generate_command.extend(["--start", start_date.isoformat()])
    if end_date is not None:
        generate_command.extend(["--end", end_date.isoformat()])
    return (
        (
            "update_caches",
            (sys.executable, str(ROOT / "examples" / "observation" / "update_caches.py")),
        ),
        ("generate_data", tuple(generate_command)),
        ("export_data", (sys.executable, str(ROOT / "web" / "export_data.py"))),
    )


STEPS = build_steps()


def run_step(index: int, name: str, command: tuple[str, ...]) -> bool:
    """执行单个步骤，返回是否成功。"""
    print(f"[一键更新] [{index}/{len(STEPS)}] {name} 开始", flush=True)
    started = time.perf_counter()
    try:
        result = subprocess.run(command, cwd=ROOT, check=False)
        returncode = result.returncode
        error = ""
    except OSError as exc:
        returncode = 1
        error = f"：{exc}"
    elapsed = time.perf_counter() - started

    status = "成功" if returncode == 0 else f"失败（退出码 {returncode}{error}）"
    print(
        f"[一键更新] [{index}/{len(STEPS)}] {name} {status}，耗时 {elapsed:.2f} 秒",
        flush=True,
    )
    return returncode == 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="一键更新 EAQUANT 全部本地数据")
    parser.add_argument("--start", type=_parse_cli_date, default=None, help="技术分析开始日期 YYYY-MM-DD")
    parser.add_argument("--end", type=_parse_cli_date, default=None, help="技术分析结束日期 YYYY-MM-DD")
    args = parser.parse_args([] if argv is None else argv)

    try:
        start_date, end_date = _resolve_date_window(args.start, args.end, date.today())
    except ValueError as exc:
        parser.error(str(exc))

    print(f"[一键更新] 项目根目录：{ROOT}", flush=True)
    print(f"[一键更新] Python：{sys.executable}", flush=True)
    print(f"[一键更新] 技术分析更新区间：{start_date} ~ {end_date}\n", flush=True)

    steps = build_steps(start_date=start_date, end_date=end_date)
    for index, (name, command) in enumerate(steps, start=1):
        if not run_step(index, name, command):
            print("[一键更新] 已停止，后续步骤未执行。", flush=True)
            return 1

    print("\n[一键更新] 全部阶段完成。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
