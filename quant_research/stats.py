"""统计摘要、相关性、OLS/HAC、VIF 与动量分组分析。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor

from quant_research.config import (
    EXEC_RETURNS,
    FEATURE_COLUMNS,
    HORIZONS,
    OUTPUT_DIR,
    TARGET_COLUMNS,
)


def _significance(p_value: float) -> str:
    if not np.isfinite(p_value):
        return ""
    if p_value < 0.01:
        return "***"
    if p_value < 0.05:
        return "**"
    if p_value < 0.10:
        return "*"
    return ""


def analysis_frame(panel: pd.DataFrame, target: str | None = None) -> pd.DataFrame:
    columns = [*FEATURE_COLUMNS, *TARGET_COLUMNS]
    if target:
        columns.append(target)
    return panel[list(dict.fromkeys(columns))].dropna()


def describe_variables(panel: pd.DataFrame) -> pd.DataFrame:
    return panel[[*FEATURE_COLUMNS, *TARGET_COLUMNS]].describe().T


def correlation_matrix(panel: pd.DataFrame) -> pd.DataFrame:
    return panel[[*FEATURE_COLUMNS, *TARGET_COLUMNS]].corr()


def plot_correlation_heatmap(corr: pd.DataFrame, path=None) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import seaborn as sns

    path = path or OUTPUT_DIR / "correlation_heatmap.png"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(12, 9), dpi=120)
    sns.heatmap(corr, annot=True, fmt=".2f", cmap="coolwarm", center=0,
                square=True, cbar_kws={"shrink": 0.8}, ax=ax)
    ax.set_title("创业板指数特征与未来收益相关性")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def run_ols(panel: pd.DataFrame, target: str) -> pd.DataFrame:
    """OLS + Newey-West/HAC 稳健标准误；HAC 滞后阶数按预测周期设置。"""
    frame = analysis_frame(panel, target)
    X = sm.add_constant(frame[list(FEATURE_COLUMNS)], has_constant="add")
    model = sm.OLS(frame[target], X).fit(
        cov_type="HAC",
        cov_kwds={"maxlags": HORIZONS[target]},
    )
    rows = []
    for term in model.params.index:
        p_value = float(model.pvalues[term])
        rows.append({
            "target": target,
            "term": term,
            "coef": float(model.params[term]),
            "std_err": float(model.bse[term]),
            "t_value": float(model.tvalues[term]),
            "p_value": p_value,
            "significance": _significance(p_value),
            "r2": float(model.rsquared),
            "adj_r2": float(model.rsquared_adj),
            "n_obs": int(model.nobs),
            "hac_lags": HORIZONS[target],
        })
    return pd.DataFrame(rows)


def compute_vif(panel: pd.DataFrame) -> pd.DataFrame:
    frame = panel[list(FEATURE_COLUMNS)].dropna()
    X = sm.add_constant(frame, has_constant="add")
    values = X.to_numpy(dtype=float)
    rows = []
    for index, column in enumerate(X.columns):
        if column == "const":
            continue
        try:
            value = float(variance_inflation_factor(values, index))
        except Exception:
            value = float("inf")
        rows.append({"feature": column, "vif": value, "high_collinearity": value >= 10})
    return pd.DataFrame(rows).sort_values("vif", ascending=False)


def momentum_group_returns(panel: pd.DataFrame, n_groups: int = 5) -> pd.DataFrame:
    frame = panel[["X1", *TARGET_COLUMNS, *EXEC_RETURNS]].dropna(subset=["X1"])
    codes = pd.qcut(frame["X1"], q=n_groups, labels=False, duplicates="drop")
    frame = frame.assign(group_code=codes).dropna(subset=["group_code"])
    rows = []
    for code, group in frame.groupby("group_code"):
        row = {
            "group": f"Q{int(code) + 1}",
            "n": int(len(group)),
            "x1_min": float(group["X1"].min()),
            "x1_max": float(group["X1"].max()),
            "x1_mean": float(group["X1"].mean()),
        }
        for column in (*TARGET_COLUMNS, *EXEC_RETURNS):
            row[f"mean_{column}"] = float(group[column].mean())
            row[f"median_{column}"] = float(group[column].median())
        rows.append(row)
    return pd.DataFrame(rows)
