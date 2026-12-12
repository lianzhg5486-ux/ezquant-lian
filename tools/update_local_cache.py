"""本地缓存更新程序（可联网）。

看板 fundflow_dashboard.py 只读取本地缓存，本程序负责所有联网采集。

用法：
    python tools/update_local_cache.py                 # 更新全部模块
    python tools/update_local_cache.py --only flow     # 只更新指定模块
    python tools/update_local_cache.py --list          # 列出模块名
    python tools/update_local_cache.py --dry-run       # 只检查缓存状态

模块名：
    flow         ETF 资金流（份额 + NAV + 资金流 CSV + 完整性 JSON）
    broad        宽基指数估值 PE/PB 历史缓存
    industry     行业指数估值 snapshot.json
    macro        国债收益率 + 融资融券
    jiucaishuo   韭圈儿估值与回撤（性价比看板）
    danjuan      蛋卷估值快照（性价比看板回退数据源）

设计原则：
    1. 完全独立于 Streamlit，不 import 看板。
    2. 复用各模块已有的数据获取与增量缓存函数，不重复实现采集。
    3. 单个模块失败不影响其他模块继续执行。
    4. 不因缓存过期就全量重建；增量策略由各模块自身决定。
    5. 结果写入 output/cache_status.json，供看板只读展示。
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback

import pandas as pd
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Windows 控制台默认 GBK，输出 ✓/✗ 等符号会抛 UnicodeEncodeError。
# 这里把 stdout/stderr 切到 UTF-8 并容错，避免因打印失败中断更新流程。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

OUTPUT = ROOT / "output"
STATUS_PATH = OUTPUT / "cache_status.json"


# ============================================================
# 状态记录
# ============================================================

def _now():
    return datetime.now().isoformat(timespec="seconds")


def _load_status():
    if not STATUS_PATH.exists():
        return {"updated_at": None, "modules": {}}
    try:
        payload = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            payload.setdefault("modules", {})
            return payload
    except (OSError, ValueError, TypeError):
        pass
    return {"updated_at": None, "modules": {}}


def _save_status(status):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    temp = STATUS_PATH.with_suffix(".json.tmp")
    temp.write_text(
        json.dumps(status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp.replace(STATUS_PATH)


# ============================================================
# 各模块更新函数
# ============================================================

def update_flow():
    """ETF 资金流：份额 + NAV + 资金流 CSV + 完整性 JSON。"""
    from ezquant.fundflow import (
        ALL_FLOW_ETF_POOL,
        DEFAULT_START,
        build_flow_category_board,
        get_flow_board,
        get_flow_integrity,
    )

    detail = get_flow_board(
        etf_pool=ALL_FLOW_ETF_POOL,
        start=DEFAULT_START,
        include_total=True,
        # 并发沿用 fundflow.SSE_MAX_WORKERS（默认 3），此处不再压到串行。
        sh_request_interval=1.0,
        sh_max_retries=3,
    )

    category = build_flow_category_board(
        detail.drop(columns=["合计"], errors="ignore")
    )

    OUTPUT.mkdir(parents=True, exist_ok=True)
    detail_path = OUTPUT / "宽基ETF_日度资金流.csv"
    category_path = OUTPUT / "宽基ETF_指数分类日度资金流.csv"
    detail.to_csv(detail_path, encoding="utf-8-sig")
    category.to_csv(category_path, encoding="utf-8-sig")

    integrity = get_flow_integrity(detail) or {}
    integrity_payload = {
        "saved_at": _now(),
        "total": integrity.get("total"),
        "success_count": integrity.get("success_count"),
        "failed_count": integrity.get("failed_count"),
        "complete": integrity.get("complete"),
        "failures": integrity.get("failures", []),
    }
    integrity_path = OUTPUT / "fundflow_integrity.json"
    integrity_path.write_text(
        json.dumps(integrity_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    valid = detail.dropna(how="all")
    data_until = None
    if not valid.empty:
        last = pd.Timestamp(valid.index.max())
        data_until = last.strftime("%Y-%m-%d")

    return {
        "status": "ok" if integrity.get("complete") else "partial",
        "data_until": data_until,
        "detail": (
            f"ETF {integrity.get('success_count')}/{integrity.get('total')} 只成功，"
            f"失败 {integrity.get('failed_count')} 只"
        ),
        "complete": integrity.get("complete"),
        "files": [str(detail_path), str(category_path), str(integrity_path)],
    }


def update_broad():
    """宽基指数估值：PE/PB 历史缓存（增量，不重建）。"""
    from ezquant.index_valuation_GPT import get_all_index_valuations

    frame = get_all_index_valuations(
        force_refresh=False,
        allow_stale=True,
        continue_on_error=True,
    )
    if frame is None or frame.empty:
        raise RuntimeError("宽基估值未返回任何数据")

    data_until = None
    if "valuation_date" in frame.columns:
        dates = frame["valuation_date"].dropna()
        if not dates.empty:
            data_until = str(max(dates))

    return {
        "status": "ok",
        "data_until": data_until,
        "detail": f"{len(frame)} 个指数",
    }


def update_industry():
    """行业指数估值：snapshot.json（20h 有效期内直接复用缓存）。"""
    from ezquant.industry_valuation import get_industry_valuation_data

    payload = get_industry_valuation_data(force_refresh=False)
    indices = payload.get("indices") or []
    return {
        "status": "ok",
        "data_until": payload.get("api", {}).get("data_as_of"),
        "detail": f"{len(indices)} 个行业指数",
    }


def update_macro():
    """宏观：国债收益率 + 融资融券。"""
    from ezquant.macrodata import (
        get_margin_frame,
        get_ten_year_yield_frame,
    )

    yield_frame, yield_source = get_ten_year_yield_frame(
        years=10, force_refresh=False
    )
    margin_frame, margin_source = get_margin_frame(
        years=10, force_refresh=False
    )

    dates = []
    for frame in (yield_frame, margin_frame):
        if frame is not None and not frame.empty:
            dates.append(frame.index.max())

    data_until = None
    if dates:
        data_until = pd.Timestamp(max(dates)).strftime("%Y-%m-%d")

    return {
        "status": "ok",
        "data_until": data_until,
        "detail": (
            f"收益率来源 {yield_source}；"
            f"融资融券来源 {margin_source}"
        ),
    }


def update_jiucaishuo():
    """韭圈儿估值与回撤：写入 output/jiucaishuo_cache/。"""
    from ezquant.jiucaishuo_live import (
        VALUE_BOARD_ADDITIONAL_INDEXES,
        get_jiucaishuo_index_valuations,
        get_jiucaishuo_performance,
        normalize_index_code,
        save_performance_cache,
        save_valuation_cache,
    )
    from ezquant.index_valuation_GPT import INDEX_POOL

    pool = {**INDEX_POOL, **VALUE_BOARD_ADDITIONAL_INDEXES}

    valuations = get_jiucaishuo_index_valuations(tuple(pool.values()))
    save_valuation_cache(
        {"fetched_at": _now(), "valuations": valuations}
    )

    performance = {}
    errors = []
    for name, code in pool.items():
        try:
            performance[normalize_index_code(code)] = (
                get_jiucaishuo_performance(code, period="y10")
            )
        except Exception as exc:
            errors.append(f"{name}：{exc}")

    save_performance_cache(
        {"fetched_at": _now(), "performance": performance}
    )

    return {
        "status": "ok" if not errors else "partial",
        "data_until": None,
        "detail": (
            f"估值 {len(valuations)} 个指数；"
            f"表现 {len(performance)} 个；失败 {len(errors)} 个"
        ),
    }


def update_danjuan():
    """蛋卷估值快照：写入 output/danjuan_cache/index_valuations.json。"""
    from ezquant.valuation import get_all_index_valuations, save_snapshot_cache

    frame = get_all_index_valuations()
    if frame is None or frame.empty:
        raise RuntimeError("蛋卷估值未返回任何数据")
    save_snapshot_cache(frame)
    return {
        "status": "ok",
        "data_until": None,
        "detail": f"{len(frame)} 条指数快照",
    }


MODULES = {
    "flow": ("ETF 资金流", update_flow),
    "broad": ("宽基指数估值", update_broad),
    "industry": ("行业指数估值", update_industry),
    "macro": ("宏观数据", update_macro),
    "jiucaishuo": ("韭圈儿性价比", update_jiucaishuo),
    "danjuan": ("蛋卷估值快照", update_danjuan),
}


# ============================================================
# 主流程
# ============================================================

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="更新 ezquant-lian 本地缓存（可联网）"
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=sorted(MODULES),
        help="只更新指定模块",
    )
    parser.add_argument(
        "--list", action="store_true", help="列出模块名后退出"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印将要更新的模块，不执行",
    )
    args = parser.parse_args(argv)

    if args.list:
        for key, (label, _) in MODULES.items():
            print(f"{key:12s} {label}")
        return 0

    selected = args.only or list(MODULES)

    if args.dry_run:
        print("将更新以下模块（dry-run，未执行）：")
        for key in selected:
            print(f"  {key:12s} {MODULES[key][0]}")
        return 0

    status = _load_status()
    status["updated_at"] = _now()
    status.setdefault("modules", {})

    failures = 0
    print(f"开始更新本地缓存：{len(selected)} 个模块\n")

    for key in selected:
        label, func = MODULES[key]
        print(f"[{key}] {label} ...")
        try:
            result = func()
            result["updated_at"] = _now()
            status["modules"][key] = result
            print(
                f"    ✓ {result.get('status')} | "
                f"数据截至 {result.get('data_until') or '未知'} | "
                f"{result.get('detail', '')}"
            )
        except Exception as exc:
            failures += 1
            status["modules"][key] = {
                "status": "failed",
                "updated_at": _now(),
                "data_until": None,
                "detail": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(limit=5),
            }
            print(f"    ✗ 失败：{type(exc).__name__}: {exc}")

    _save_status(status)

    print(f"\n完成：{len(selected) - failures} 成功，{failures} 失败")
    print(f"状态已写入：{STATUS_PATH}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
