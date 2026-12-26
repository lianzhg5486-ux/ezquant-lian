# -*- coding: utf-8 -*-
"""为独立 Web 前端导出只读数据快照（不联网 / 不改现有缓存 / 不改业务代码）。

设计原则
--------
1. 只读取现有缓存并导出快照，不修改 ezquant/ 下任何现有 Python 文件，也不写 output/。
2. 所有指标直接复用现有计算函数，口径与 Streamlit 看板完全一致：
   - 资金规模：ezquant.fundflow.load_flow_dashboard_data / flow_coverage
     （规模 = NAV × Share / 1e8，由现有 calc_scale 计算）
   - 性价比：ezquant.jiucaishuo_live.build_jiucaishuo_valuation_board 等
   - 技术分析：只读 tech_analysis 行情缓存，复用 tech_signals 计算指标
   本脚本不重新定义资金规模公式，也不重新计算任何评分或指标。
3. 全程 local_only=True / 只读 PKL，不触发任何联网或缓存写入。
4. 缓存缺失或损坏时打印明确错误并以非零码退出，绝不用 0 填补。

运行（项目任意目录均可）：
    python web/export_data.py

输出：
    web/data/flow.json       资金规模看板数据（给人/其他工具查看）
    web/data/valuation.json  性价比看板数据（给人/其他工具查看）
    web/data/technical.json  技术分析数据（给人/其他工具查看）
    web/data/bundle.js       三镜数据打包，供前端 file:// 直接打开时加载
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
from tech_analysis.index_data import DEFAULT_INDEX_POOL  # noqa: E402
from tech_analysis.signals import tech_signals  # noqa: E402
from tech_analysis.indicators import ema  # noqa: E402
from tech_analysis.generate_data import (  # noqa: E402
    ETF_ALL_POOL,
    OUTPUT_DIR as TECH_CACHE_DIR,
    QFQ_OUTPUT_DIR as ETF_QFQ_CACHE_DIR,
)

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


def _scale_summary_rows(board):
    """生成各序列的资金规模区间汇总（展示聚合；规模本身由现有模块计算）。

    规模是时点存量，统计口径为：期初 / 最新 / 变化 / 区间最高 / 区间最低。
    """
    rows = []
    for name in board.columns:
        series = pd.to_numeric(board[name], errors="coerce").dropna().sort_index()
        if series.empty:
            continue
        first = float(series.iloc[0])
        latest = float(series.iloc[-1])
        change = latest - first
        change_pct = (change / first * 100) if first != 0 else None
        rows.append({
            "名称": name,
            "区间起点": series.index[0].strftime("%Y-%m-%d"),
            "区间交易日数": int(len(series)),
            "期初规模（亿元）": first,
            "最新规模（亿元）": latest,
            "规模变化（亿元）": change,
            "变化幅度（%）": change_pct,
            "区间最高（亿元）": float(series.max()),
            "区间最低（亿元）": float(series.min()),
        })
    return rows


def export_flow() -> dict:
    """导出资金规模看板数据（只读 PKL，口径与现有看板一致）。"""
    detail, category, status = load_flow_dashboard_data(start=FLOW_DISPLAY_START)

    if detail.empty:
        raise FlowCacheError("资金规模明细缓存为空，未生成 flow.json。")

    summary = _scale_summary_rows(category)
    # 市场合计置顶
    summary.sort(key=lambda r: r["名称"] != "全部合计")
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
            "source": "output/fundflow_cache/etf_daily/{code}.pkl（只读，Scale 列）",
            "formula": "每日资金规模(亿元) = 单位净值 × 基金份额 / 100000000（每日时点存量，不是资金流/累计资金流）",
            "note": "资金规模为时点存量；区间变化为最新规模减期初规模。缺失份额/净值保留 NaN，不补零。",
        },
        "categories": list(FLOW_ETF_POOLS.keys()),
        "etf_meta": etf_meta,
        "coverage": _rows_from_frame(coverage),
        "interval_summary": [_clean(r) for r in summary],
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


def export_technical() -> dict:
    """导出技术分析数据（只读本地行情缓存 + 复用现有指标函数，不联网）。

    复用 tech_analysis 的缓存 CSV 与 tech_signals 指标计算，口径与
    index_board 看板一致：CCI 直接取缓存中已预计算的 CCI60 列。
    """
    # 前端展示列：行情 + 主图均线/布林 + 副图指标
    fields = [
        "Open", "High", "Low", "Close", "Volume",
        "MA5", "MA20", "MA60",
        "EMA5", "EMA10", "EMA20", "EMA60",
        "boll_upper", "boll_mid", "boll_lower",
        "dif", "dea", "macd", "RSI14", "CCI60", "ATR14",
    ]
    indices = {}
    errors = []
    latest_date = ""
    symbol_specs = [
        (name, symbol, TECH_CACHE_DIR) for name, symbol in DEFAULT_INDEX_POOL.items()
    ] + [
        (code, symbol, ETF_QFQ_CACHE_DIR) for code, symbol in ETF_ALL_POOL.items()
    ]
    for name, symbol, cache_dir in symbol_specs:
        path = cache_dir / f"{symbol}.csv"
        if not path.exists():
            errors.append(f"{name}（{symbol}）缺少本地行情缓存")
            continue
        try:
            frame = pd.read_csv(path)
            required = {"date", "open", "close", "high", "low", "volume", "cci"}
            missing = required - set(frame.columns)
            if missing:
                errors.append(f"{name}（{symbol}）缓存缺少字段 {sorted(missing)}")
                continue
            frame["date"] = pd.to_datetime(frame["date"], errors="raise")
            frame = frame.set_index("date").sort_index()
            for col in ("open", "close", "high", "low", "volume", "cci"):
                frame[col] = pd.to_numeric(frame[col], errors="coerce")
            frame = frame.rename(
                columns={
                    "open": "Open", "close": "Close", "high": "High",
                    "low": "Low", "volume": "Volume", "cci": "CCI60",
                }
            )
            # 各指数独立使用本地缓存中最早的有效交易日，不再统一截断到 2016-01-01。
            frame = frame.loc[frame["Close"].notna()]
            signals = tech_signals(frame)
            # EMA 复用现有 indicators.ema，口径与行情软件一致。
            for period in (5, 10, 20, 60):
                signals[f"EMA{period}"] = ema(frame["Close"], period)

            dates = [d.strftime("%Y-%m-%d") for d in signals.index]
            if dates and dates[-1] > latest_date:
                latest_date = dates[-1]
            indices[symbol] = {
                "name": name,
                "symbol": symbol,
                "start": dates[0] if dates else "",
                "dates": dates,
                "series": {f: _clean_list(signals[f].tolist()) for f in fields},
            }
        except Exception as exc:
            errors.append(f"{name}（{symbol}）读取失败：{exc}")

    return {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "data_end": latest_date,
            "history_start": min(
                (it["start"] for it in indices.values() if it["start"]), default=""
            ),
            "source": "指数：output/index_data_tech_analysis/*.csv；ETF：output/index_data_tech_analysis_qfq/*.csv（前复权，只读）",
            "note": "行情来自本地 CSV 缓存，ETF 统一使用腾讯前复权行情；各标的以自身最早有效交易日为起点（indices[symbol].dates[0]），不统一截断；指标由现有 tech_analysis.signals.tech_signals 计算，CCI 取缓存预计算列；不联网、不重复下载。",
            "errors": errors,
        },
        "indices": indices,
    }


def _clean_list(values):
    """把一列数值转成 JSON 安全列表；NaN/Inf 一律转 null。"""
    out = []
    for value in values:
        if value is None:
            out.append(None)
            continue
        try:
            number = float(value)
            out.append(round(number, 4) if math.isfinite(number) else None)
        except (TypeError, ValueError):
            out.append(None)
    return out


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
        print(f"[export_data] OK 资金规模 -> {flow_path}")
        print(
            f"    日期 {flow['meta']['data_start']} ~ {flow['meta']['data_end']}，"
            f"ETF {len(flow['etf_meta'])} 只，分类 {len(flow['categories'])} 个"
        )
    except Exception as exc:
        print(f"[export_data] FAIL 资金规模导出失败：{exc}", file=sys.stderr)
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

    try:
        technical = export_technical()
        tech_path = _write_json("technical.json", technical)
        print(f"[export_data] OK 技术分析 -> {tech_path}")
        print(
            f"    指数 {len(technical['indices'])} 个，各指数独立起点"
            f"（最早 {technical['meta']['history_start']}），数据至 {technical['meta']['data_end']}"
        )
        if technical["meta"]["errors"]:
            print(f"    提示：{len(technical['meta']['errors'])} 个指数缓存异常")
    except Exception as exc:
        print(f"[export_data] FAIL 技术分析导出失败：{exc}", file=sys.stderr)
        return 1

    # 打包成 JS：file:// 直接打开时 fetch 本地 JSON 会被浏览器 CORS 限制，
    # 用 <script> 挂载全局变量的方式可绕过，保证双击 index.html 即可运行。
    try:
        bundle = (
            "/* 由 web/export_data.py 自动生成，请勿手工修改。 */\n"
            "window.__EAQUANT_DATA__ = "
            + json.dumps(
                {"flow": flow, "valuation": valuation, "technical": technical},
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
