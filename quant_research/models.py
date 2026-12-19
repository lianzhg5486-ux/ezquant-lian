"""时间顺序验证与机器学习模型比较。

标签存在重叠，训练/验证边界按最大预测周期 + embargo 隔离，且全程不打乱时间顺序。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from quant_research.config import FEATURE_COLUMNS, HORIZONS, RANDOM_STATE


MAX_HORIZON = max(HORIZONS.values())


def purged_walk_forward_splits(
    n_samples: int,
    n_splits: int = 4,
    horizon: int = MAX_HORIZON,
    embargo: int = 5,
):
    """生成按时间递增的 train/test 索引；train 与 test 之间留出 horizon+embargo。"""
    if n_splits < 1:
        raise ValueError("n_splits 至少为 1")
    if horizon < 1 or embargo < 0:
        raise ValueError("horizon 必须为正，embargo 不能为负")
    test_size = n_samples // (n_splits + 1)
    first_test = n_samples - n_splits * test_size
    if test_size < 1 or first_test < 1:
        raise ValueError("样本不足，无法生成时间序列切分")

    for fold in range(n_splits):
        test_start = first_test + fold * test_size
        test_end = test_start + test_size
        train_end = test_start - horizon - embargo
        if train_end < 50:
            continue
        yield np.arange(0, train_end), np.arange(test_start, test_end), fold + 1


def available_models() -> tuple[str, ...]:
    return ("ridge", "random_forest", "xgboost")


def build_model(name: str, random_state: int = RANDOM_STATE):
    """构建模型；仅使用成熟库实现，不重复手写算法。"""
    if name == "ridge":
        return make_pipeline(StandardScaler(), Ridge(alpha=1.0, random_state=random_state))
    if name == "random_forest":
        return RandomForestRegressor(
            n_estimators=200,
            min_samples_leaf=5,
            random_state=random_state,
            n_jobs=-1,
        )
    if name == "xgboost":
        from xgboost import XGBRegressor
        return XGBRegressor(
            n_estimators=300,
            max_depth=3,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            objective="reg:squarederror",
            random_state=random_state,
            n_jobs=-1,
        )
    raise ValueError(f"未知模型：{name}")


def _metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    direction = float(np.mean(np.sign(y_true) == np.sign(y_pred)))
    return {
        "r2": float(r2_score(y_true, y_pred)),
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "rmse": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "direction_accuracy": direction,
        "n": int(len(y_true)),
    }


def evaluate_models(
    panel: pd.DataFrame,
    target: str,
    model_names: tuple[str, ...] = available_models(),
    n_splits: int = 4,
    embargo: int = 5,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """DIC 风格滚动验证：返回各折指标与全样本外预测。"""
    frame = panel[[*FEATURE_COLUMNS, target]].dropna()
    X = frame[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
    y = frame[target].to_numpy(dtype=float)
    splits = list(purged_walk_forward_splits(len(frame), n_splits, MAX_HORIZON, embargo))
    if not splits:
        raise ValueError("没有可用的时间序列验证折")

    metric_rows, prediction_frames = [], []
    for name in model_names:
        all_true, all_pred = [], []
        for train_idx, test_idx, fold in splits:
            model = build_model(name)
            model.fit(X[train_idx], y[train_idx])
            pred = model.predict(X[test_idx])
            row = {"target": target, "model": name, "fold": fold,
                   "train_end": str(frame.index[train_idx[-1]].date()),
                   "test_start": str(frame.index[test_idx[0]].date()),
                   "test_end": str(frame.index[test_idx[-1]].date())}
            row.update(_metrics(y[test_idx], pred))
            metric_rows.append(row)
            all_true.extend(y[test_idx])
            all_pred.extend(pred)
            prediction_frames.append(pd.DataFrame({
                "date": frame.index[test_idx],
                "target": target,
                "model": name,
                "fold": fold,
                "actual": y[test_idx],
                "predicted": pred,
            }))
        row = {"target": target, "model": name, "fold": "OOS_ALL"}
        row.update(_metrics(np.asarray(all_true), np.asarray(all_pred)))
        metric_rows.append(row)

    return pd.DataFrame(metric_rows), pd.concat(prediction_frames, ignore_index=True)
