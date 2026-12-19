"""一键运行创业板指数量化特征与未来收益研究。

运行：
    python quant_research/run.py
    python -m quant_research.run
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_research.audit import audit_cache
from quant_research.config import OUTPUT_DIR, TARGET_COLUMNS
from quant_research.features import build_panel
from quant_research.models import available_models, evaluate_models
from quant_research.stats import (
    compute_vif,
    correlation_matrix,
    describe_variables,
    momentum_group_returns,
    plot_correlation_heatmap,
    run_ols,
)


def _write_csv(frame: pd.DataFrame, name: str) -> None:
    frame.to_csv(OUTPUT_DIR / name, encoding="utf-8-sig")


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("[quant_research] 审计本地缓存...")
    audit = audit_cache()
    if not audit["usable_for_research"]:
        print("[quant_research] 缓存不满足研究要求，已停止。")
        print(json.dumps(audit, ensure_ascii=False, indent=2))
        return 1

    print("[quant_research] 计算 X 特征与 Y 标签...")
    panel = build_panel()
    _write_csv(panel, "panel.csv")

    print("[quant_research] 统计摘要与相关性...")
    _write_csv(describe_variables(panel), "variable_describe.csv")
    corr = correlation_matrix(panel)
    _write_csv(corr, "correlation.csv")
    plot_correlation_heatmap(corr)

    print("[quant_research] OLS/HAC 回归与 VIF...")
    ols = pd.concat([run_ols(panel, target) for target in TARGET_COLUMNS], ignore_index=True)
    _write_csv(ols, "ols_summary.csv")
    _write_csv(compute_vif(panel), "vif.csv")
    _write_csv(momentum_group_returns(panel), "momentum_groups.csv")

    print("[quant_research] 时间序列验证与模型比较...")
    metrics, predictions = [], []
    for target in TARGET_COLUMNS:
        fold_metrics, fold_predictions = evaluate_models(panel, target, available_models())
        metrics.append(fold_metrics)
        predictions.append(fold_predictions)
    _write_csv(pd.concat(metrics, ignore_index=True), "model_metrics.csv")
    _write_csv(pd.concat(predictions, ignore_index=True), "model_predictions.csv")

    valid = panel.dropna(subset=["X1", "Y1"])
    summary = {
        "symbol": "sz399006",
        "audit": audit,
        "sample_rows": int(len(panel)),
        "valid_rows_y1": int(len(valid)),
        "sample_start": str(panel.index[0].date()),
        "sample_end": str(panel.index[-1].date()),
        "ols_note": "OLS 为全样本解释性回归，采用 HAC/Newey-West 稳健标准误；滞后阶数按预测周期 5/10/20 设置。",
        "signal_note": "X 在 t 日收盘后可得；Y 使用未来收盘价；ExecRet 使用 t+1 日开盘价买入作为实际可执行价格诊断。",
        "validation_note": "Ridge/RF/XGBoost 采用时间顺序 purged walk-forward，最大预测周期 20 日 + 5 日 embargo 隔离，不打乱样本。",
        "artifacts": sorted(p.name for p in OUTPUT_DIR.iterdir() if p.is_file()),
    }
    with (OUTPUT_DIR / "run_summary.json").open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)

    print(f"[quant_research] 完成，结果目录：{OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
