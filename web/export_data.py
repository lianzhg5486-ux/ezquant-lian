# -*- coding: utf-8 -*-
"""为独立 Web 前端导出只读数据快照（不联网 / 不改现有缓存 / 不改业务代码）。

设计原则
--------
1. 只新增本脚本，不修改 ezquant/ 下任何现有 Python 文件，也不写 output/。
2. 所有指标直接复用现有计算函数，口径与 Streamlit 看板完全一致：
   - 资金流：ezquant.fundflow.load_flow_dashboard_data / summarize_recent_flow
             / sort_interval_summary / flow_coverage
   - 性价比：ezquant.jiucaishuo_live.build_jiucaishuo_valuation_board 等
   本脚本不重新定义资金流公式，也不重新计算任何评分。
3. 全程 local_only=True / 只读 PKL，不触发任何联网或缓存写入。
4. 缓存缺失或损坏时打印明确错误并以非零码退出，绝不用 0 填补。

运行（项目任意目录均可）：
    python web/export_data.py

输出：
    web/data/flow.json       资金流看板数据（给人/其他工具查看）
    web/data/valuation.json  性价比看板数据（给人/其他工具查看）
    web/data/bundle.js       两镜数据打包，供前端 file:// 直接打开时加载
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

# 项目根目录（web/ 的上一级），确保可 import ezquant。
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ezquant.fundflow import (  # noqa: E402
    FLOW_DISPLAY_START,
    FLOW_ETF_POOLS,
    FlowCacheError,
    flow_coverage,
    load_flow_dashboard_data,
    sort_interval_summary,
    summarize_recent_flow,
)
from ezquant.jiucaishuo_live import (  # noqa: E402
    VALUE_BOARD_ADDITIONAL_INDEXES,
    VALUE_BOARD_DISPLAY_CODES,
    build_jiucaishuo_valuation_board,
    get_jiucaishuo_index_valuations,
    get_jiucaishuo_performance,
    merge_valuation_sources,
    normalize_index_code,
)
from ezquant.valuation import get_all_index_valuations  # noqa: E402
from ezquant.data import INDEX_POOL  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"

# 评分口径说明（仅作页面展示文案，公式本体仍在现有 Python 模块中）。
VALUATION_FORMULAS = {
    "PE评分": "10 × (1 − PE百分位/100)，百分位越低分越高",
    "PB评分": "10 × (1 − PB百分位/100)，百分位越低分越高",
    "估值评分": "(PE评分 + PB评分) / 2，满分 10；任一项缺失则留空",
    "回撤评分": "min(10, |当前回撤| / |窗口最大回撤| × 10)，满分 10",
    "总评分": "估值评分 + 回撤评分，满分 20；任一分项缺失则留空",
    "评分档位": "按满分 20 五等分：<4 低性价比 / <8 偏低 / <12 中等 / <16 偏高 / ≥16 高性价比",
}


def _clean(value):
    """把 pandas/numpy 标量转成 JSON 可序列化值；NaN/NaT/Inf 一律转 null。"""
    if value is None:
        return None
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return None
        return round(number, 6)
    if isinstance(value, (pd.Timestamp, datetime, date)):
        if isinstance(value, (datetime, pd.Timestamp)) and pd.isna(value):
            return None
        if hasattr(value, "strftime"):
            return value.strftime("%Y-%m-%d") if isinstance(value, (date, datetime, pd.Timestamp)) else str(value)
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _clean(val) for key, val in value.items()}
    # 兜底：先用 pd.isna 判断标量缺失
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value if isinstance(value, (str, int)) else str(value)


def _index_to_date_strings(index) -> list[str]:
    out = []
    for item in index:
        if hasattr(item, "strftime"):
            out.append(item.strftime("%Y-%m-%d"))
        else:
            out.append(str(item))
    return out


def _frame_to_columns(frame: pd.DataFrame) -> dict:
    """列式结构：dates + series[{name, data}]，便于 ECharts 直接使用。"""
    frame = frame.sort_index()
    series = []
    for column in frame.columns:
        series.append(
            {
                "name": str(column),
                "data": [_clean(v) for v in frame[column].tolist()],
            }
        )
    return {"dates": _index_to_date_strings(frame.index), "series": series}


def _rows_from_frame(frame: pd.DataFrame) -> list[dict]:
    rows = []
    for _, row in frame.iterrows():
        rows.append({str(col): _clean(row[col]) for col in frame.columns})
    return rows


def export_flow() -> dict:
    """导出资金流看板数据（只读 PKL，口径与现有看板一致）。"""
    detail, category, status = load_flow_dashboard_data(start=FLOW_DISPLAY_START)

    if detail.empty:
        raise FlowCacheError("资金流明细缓存为空，未生成 flow.json。")

    interval = sort_interval_summary(
        summarize_recent_flow(category), pinned=("全部合计",)
    )
    coverage = flow_coverage(detail)

    # ETF 名称 -> 分类 反查（沿用 FLOW_ETF_POOLS 业务分类，不重新分类）
    category_of = {
        name: cat for cat, pool in FLOW_ETF_POOLS.items() for name in pool
    }
    etf_meta = []
    for record in status.to_dict("records"):
        etf_meta.append(
            {
                "name": _clean(record.get("名称")),
                "code": _clean(record.get("代码")),
                "category": category_of.get(record.get("名称"), "—"),
                "available": bool(record.get("可用")),
                "reason": _clean(record.get("原因")) or "",
                "valid_count": int(record.get("有效值") or 0),
            }
        )

    payload = {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "data_start": _index_to_date_strings(detail.index)[0],
            "data_end": _index_to_date_strings(detail.index)[-1],
            "display_start": FLOW_DISPLAY_START,
            "unit": "亿元",
            "source": "output/fundflow_cache/etf_daily/{code}.pkl（只读）",
            "formula": "每日资金流(亿元) = (当日份额 − 上一交易日份额) × 当日单位净值 / 100000000",
            "note": "所有数值为基于份额与净值的估算值，非交易所官方净申赎金额。区间累计口径由现有 recent_flow_window 计算。",
        },
        "categories": list(FLOW_ETF_POOLS.keys()),
        "etf_meta": etf_meta,
        "coverage": _rows_from_frame(coverage),
        "interval_summary": _rows_from_frame(interval),
        "detail": _frame_to_columns(detail),
        "category": _frame_to_columns(category),
    }
    return payload


def export_valuation() -> dict:
    """导出性价比看板数据（只读本地快照，评分由现有函数计算）。"""
    index_pool = {**INDEX_POOL, **VALUE_BOARD_ADDITIONAL_INDEXES}

    valuations = get_jiucaishuo_index_valuations(
        tuple(index_pool.values()), local_only=True
    )
    danjuan = get_all_index_valuations(local_only=True)
    board_valuations = merge_valuation_sources(
        index_pool, valuations, danjuan, VALUE_BOARD_DISPLAY_CODES
    )

    performances = {}
    performance_errors = []
    for name, code in index_pool.items():
        try:
            performances[normalize_index_code(code)] = (
                get_jiucaishuo_performance(code, period="y10", local_only=True)
            )
        except (RuntimeError, ValueError) as exc:
            performance_errors.append(f"{name}: {exc}")

    board = build_jiucaishuo_valuation_board(
        index_pool, FLOW_ETF_POOLS, board_valuations, performances
    )

    # 各缓存快照的抓取时间，用于页面展示数据时效。
    fetched = {
        "valuations": _snapshot_time(ROOT / "output/jiucaishuo_cache/valuations.json"),
        "performance": _snapshot_time(ROOT / "output/jiucaishuo_cache/performance_y10.json"),
        "danjuan": _snapshot_time(ROOT / "output/valuation_cache/danjuan_snapshot.json"),
    }

    return {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "unit": {
                "PE/PB/股息率": "倍 / 倍 / %",
                "ROE": "%",
                "当前回撤/窗口最大回撤": "%",
                "评分": "满分 20",
            },
            "source": "output/jiucaishuo_cache/*.json + output/valuation_cache/danjuan_snapshot.json（只读）",
            "formula": VALUATION_FORMULAS,
            "fetched_at": fetched,
            "performance_errors": performance_errors,
            "note": "评分、档位、估值区间、ETF 对应均由现有 ezquant.jiucaishuo_live 函数计算，前端仅展示不做二次计算。",
        },
        "columns": list(board.columns),
        "rows": _rows_from_frame(board),
    }


def _snapshot_time(path: Path):
    try:
        with open(path, encoding="utf-8") as handle:
            obj = json.load(handle)
        return obj.get("fetched_at") if isinstance(obj, dict) else None
    except Exception:
        return None


def _write_json(name: str, payload: dict) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / name
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, allow_nan=False, indent=2)
    return path


def main() -> int:
    print(f"[export_data] 项目根目录: {ROOT}")
    print("[export_data] 只读模式：不联网、不修改任何现有缓存与业务代码。\n")

    try:
        flow = export_flow()
        flow_path = _write_json("flow.json", flow)
        print(f"[export_data] OK 资金流 -> {flow_path}")
        print(
            f"    日期 {flow['meta']['data_start']} ~ {flow['meta']['data_end']}，"
            f"ETF {len(flow['etf_meta'])} 只，分类 {len(flow['categories'])} 个"
        )
    except Exception as exc:
        print(f"[export_data] FAIL 资金流导出失败：{exc}", file=sys.stderr)
        return 1

    try:
        valuation = export_valuation()
        val_path = _write_json("valuation.json", valuation)
        print(f"[export_data] OK 性价比 -> {val_path}")
        print(f"    指数 {len(valuation['rows'])} 个，字段 {len(valuation['columns'])} 列")
        if valuation["meta"]["performance_errors"]:
            print(
                f"    提示：{len(valuation['meta']['performance_errors'])} 个指数回撤缓存缺失"
            )
    except Exception as exc:
        print(f"[export_data] FAIL 性价比导出失败：{exc}", file=sys.stderr)
        return 1

    # 打包成 JS：file:// 直接打开时 fetch 本地 JSON 会被浏览器 CORS 限制，
    # 用 <script> 挂载全局变量的方式可绕过，保证双击 index.html 即可运行。
    try:
        bundle = (
            "/* 由 web/export_data.py 自动生成，请勿手工修改。 */\n"
            "window.__EAQUANT_DATA__ = "
            + json.dumps(
                {"flow": flow, "valuation": valuation},
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            )
            + ";\n"
        )
        bundle_path = DATA_DIR / "bundle.js"
        with open(bundle_path, "w", encoding="utf-8") as handle:
            handle.write(bundle)
        print(f"[export_data] OK 前端数据打包 -> {bundle_path}")
    except Exception as exc:
        print(f"[export_data] FAIL 数据打包失败：{exc}", file=sys.stderr)
        return 1

    print("\n[export_data] 完成。前端数据已就绪，直接用浏览器打开 web/index.html 即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
