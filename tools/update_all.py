"""一键更新 EAQUANT 全部本地数据。

按顺序执行：
    1. examples/observation/update_caches.py  联网更新五类缓存
    2. tech_analysis.generate_data            增量更新指数行情缓存
    3. web/export_data.py                     导出前端只读数据快照

任一步失败立即停止，使用当前 Python 解释器，并以项目根目录为工作目录。

运行：
    python tools/update_all.py
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STEPS = (
    (
        "update_caches",
        (sys.executable, str(ROOT / "examples" / "observation" / "update_caches.py")),
    ),
    ("generate_data", (sys.executable, "-m", "tech_analysis.generate_data")),
    ("export_data", (sys.executable, str(ROOT / "web" / "export_data.py"))),
)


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


def main() -> int:
    print(f"[一键更新] 项目根目录：{ROOT}", flush=True)
    print(f"[一键更新] Python：{sys.executable}\n", flush=True)

    for index, (name, command) in enumerate(STEPS, start=1):
        if not run_step(index, name, command):
            print("[一键更新] 已停止，后续步骤未执行。", flush=True)
            return 1

    print("\n[一键更新] 全部阶段完成。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
