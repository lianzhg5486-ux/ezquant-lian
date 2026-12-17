# -*- coding: utf-8 -*-
"""一次性把 etf_daily 资金流缓存迁移为「资金规模」缓存。

口径：资金规模（亿元） = 单位净值 × 基金份额 / 1e8（每日时点存量）。

设计要点
--------
1. 纯本地迁移：只读取每个 etf_daily/{code}.pkl 里已有的 Share、NAV 两列，
   在其上计算 Scale，不调用任何行情/份额接口，绝不联网、不重新下载历史数据。
2. 保留原始字段：Share、NAV 原样保留；旧 Flow 列被 Scale 取代。
3. 安全写入：统一走 fundflow._write_cache（临时文件 → 校验 → .pkl.bak 备份 → 原子替换），
   失败时原文件不动。
4. 幂等：已是最新版本且含有效 Scale 列的文件直接跳过，反复运行不产生重复计算。
5. 不删除、不重命名、不移动任何文件；.pkl.bak 备份由 _write_cache 自然生成。

运行：
    python tools/migrate_flow_to_scale.py
    python tools/migrate_flow_to_scale.py --cache-dir D:/some/fundflow_cache  # 指定缓存
    python tools/migrate_flow_to_scale.py --dry-run                          # 仅预演

迁移后看板（examples/observation/fundflow_dashboard.py）会自动展示资金规模；
即使未运行本脚本，只读层也会用 Share×NAV 现场兜底计算，但建议先迁移以固化结果。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ezquant.fundflow import (  # noqa: E402
    DEFAULT_CACHE_DIR,
    FLOW_CACHE_VERSION,
    _write_cache,
    calc_scale,
)


def migrate_one(path: Path, dry_run: bool = False) -> str:
    """迁移单个 PKL，返回状态标记：migrated / skipped / error。"""
    try:
        frame = pd.read_pickle(path)
    except Exception as exc:
        print(f"  [读取失败] {path.name}: {exc}")
        return "error"

    if not isinstance(frame, pd.DataFrame) or frame.empty:
        print(f"  [跳过-空文件] {path.name}")
        return "skipped"

    if not {"Share", "NAV"}.issubset(frame.columns):
        print(f"  [跳过-缺字段] {path.name} 缺少 Share/NAV，无法本地计算规模")
        return "error"

    old_version = frame.attrs.get("flow_cache_version", 0)
    has_scale = "Scale" in frame.columns

    # 已是最新版本且含 Scale 列 → 幂等跳过。
    if old_version == FLOW_CACHE_VERSION and has_scale:
        print(f"  [跳过-已迁移] {path.name}")
        return "skipped"

    share = pd.to_numeric(frame["Share"], errors="coerce")
    nav = pd.to_numeric(frame["NAV"], errors="coerce")
    nav = nav.where(nav > 0)  # 无效净值按缺失处理

    scale = calc_scale(share, nav)

    result = pd.DataFrame(
        {"Share": share, "NAV": nav, "Scale": scale}
    )
    result.index = frame.index
    result.index.name = frame.index.name or "Date"
    result.attrs["flow_cache_version"] = FLOW_CACHE_VERSION

    if dry_run:
        valid = int(scale.notna().sum())
        print(
            f"  [预演] {path.name}: "
            f"{len(result)} 行，有效规模 {valid}，"
            f"最新 {scale.dropna().iloc[-1]:.2f} 亿元"
            if valid else f"  [预演] {path.name}: 无有效规模"
        )
        return "migrated"

    _write_cache(path, result)
    valid = int(scale.notna().sum())
    print(
        f"  [已迁移] {path.name}: "
        f"{len(result)} 行，有效规模 {valid}，"
        f"版本 v{old_version} → v{FLOW_CACHE_VERSION}"
    )
    return "migrated"


def main() -> int:
    parser = argparse.ArgumentParser(description="资金流缓存 → 资金规模缓存（纯本地迁移）")
    parser.add_argument(
        "--cache-dir",
        default=str(DEFAULT_CACHE_DIR),
        help=f"fundflow_cache 目录（默认 {DEFAULT_CACHE_DIR}）",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅预演，不写文件")
    args = parser.parse_args()

    etf_dir = Path(args.cache_dir) / "etf_daily"
    print(f"[迁移] 目标目录: {etf_dir}")
    print("[迁移] 纯本地计算：只读取 Share/NAV，不联网、不重新下载历史数据。")
    if args.dry_run:
        print("[迁移] 预演模式：不写入任何文件。")
    print()

    if not etf_dir.exists():
        print(f"[迁移] 目录不存在: {etf_dir}")
        return 1

    # 只处理正式 .pkl，glob 不会匹配 .pkl.bak，避免读旧版本。
    files = sorted(etf_dir.glob("*.pkl"))
    if not files:
        print("[迁移] 没有可迁移的 .pkl 文件。")
        return 0

    counts = {"migrated": 0, "skipped": 0, "error": 0}
    for path in files:
        counts[migrate_one(path, dry_run=args.dry_run)] += 1

    print()
    print(
        f"[迁移] 完成：迁移 {counts['migrated']}，"
        f"跳过 {counts['skipped']}，失败 {counts['error']}，共 {len(files)} 个文件。"
    )
    return 1 if counts["error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
