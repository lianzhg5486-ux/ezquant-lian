"""创业板指数量化研究模块测试。"""

import numpy as np
import pandas as pd
import pytest

from quant_research import audit as audit_module
from quant_research import features, models, stats
from quant_research.config import FEATURE_COLUMNS, TARGET_COLUMNS


@pytest.fixture
def price_csv(tmp_path):
    dates = pd.bdate_range("2020-01-01", periods=300)
    trend = np.linspace(1000, 1600, len(dates))
    wave = 80 * np.sin(np.arange(len(dates)) / 12)
    close = trend + wave
    open_ = close * (0.999 + 0.001 * np.cos(np.arange(len(dates)) / 7))
    volume = 1e8 * (1 + 0.15 * np.sin(np.arange(len(dates)) / 9))
    frame = pd.DataFrame({
        "date": dates.strftime("%Y-%m-%d"),
        "open": open_,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": volume,
        "turnover": 0.01,
        "amount": close * volume,
        "cci": 0.0,
    })
    path = tmp_path / "sz399006.csv"
    frame.to_csv(path, index=False)
    return path


def test_audit_reports_amount_and_usability(price_csv, tmp_path, monkeypatch):
    monkeypatch.setattr(audit_module, "OUTPUT_DIR", tmp_path / "out")
    info = audit_module.audit_cache(price_csv)
    assert info["symbol"] == "sz399006"
    assert info["amount_available"] is True
    assert info["usable_for_research"] is True
    assert info["missing_required_fields"] == []
    assert info["numeric_quality"]["amount"]["nan"] == 0


def test_rolling_regression_score_formula():
    close = pd.Series(np.exp(0.001 * np.arange(100)))
    slope, r2, score = features.rolling_regression(close, 25)
    assert slope.iloc[30] == pytest.approx(0.001, rel=1e-8)
    assert r2.iloc[30] == pytest.approx(1.0, rel=1e-8)
    assert score.iloc[30] == pytest.approx(0.001 * 252, rel=1e-8)


def test_panel_has_all_features_targets_and_executable_diagnostic(price_csv):
    panel = features.build_panel(price_csv)
    for column in (*FEATURE_COLUMNS, *TARGET_COLUMNS, "mom25_slope", "mom25_r2",
                   "mom60_slope", "mom60_r2", "ExecRet5"):
        assert column in panel.columns
    assert panel["X8"].notna().sum() > 0
    assert panel["X1"].notna().sum() > 0

    frame = features.load_price_frame(price_csv)
    expected_y1 = frame["close"].shift(-5) / frame["close"] - 1
    pd.testing.assert_series_equal(panel["Y1"], expected_y1, check_names=False)
    expected_exec = frame["close"].shift(-5) / frame["open"].shift(-1) - 1
    pd.testing.assert_series_equal(panel["ExecRet5"], expected_exec, check_names=False)


def test_features_do_not_use_future_data(price_csv):
    full = features.build_panel(price_csv)
    frame = pd.read_csv(price_csv)
    cutoff = len(frame) - 31
    frame.loc[cutoff + 1:, ["close", "amount"]] *= 1.5
    changed_csv = price_csv.parent / "changed.csv"
    frame.to_csv(changed_csv, index=False)
    changed = features.build_panel(changed_csv)

    pd.testing.assert_frame_equal(
        full.iloc[:cutoff][list(FEATURE_COLUMNS)],
        changed.iloc[:cutoff][list(FEATURE_COLUMNS)],
        check_exact=False,
        rtol=1e-9,
    )
    assert not np.allclose(full.iloc[cutoff]["Y1"], changed.iloc[cutoff]["Y1"])


def test_purged_splits_preserve_order_and_label_boundary():
    splits = list(models.purged_walk_forward_splits(300, n_splits=2, horizon=20, embargo=5))
    assert len(splits) == 2
    for train_idx, test_idx, fold in splits:
        assert fold in (1, 2)
        assert np.all(np.diff(train_idx) == 1)
        assert np.all(np.diff(test_idx) == 1)
        assert train_idx.max() + 20 + 5 < test_idx.min()


def test_stats_ols_hac_vif_and_groups(price_csv):
    panel = features.build_panel(price_csv)
    ols = stats.run_ols(panel, "Y1")
    assert set(ols["term"]) == {"const", *FEATURE_COLUMNS}
    assert (ols["hac_lags"] == 5).all()
    assert np.isfinite(ols["p_value"]).all()
    assert ols["r2"].between(0, 1).all()

    vif = stats.compute_vif(panel)
    assert set(vif["feature"]) == set(FEATURE_COLUMNS)
    assert np.isfinite(vif["vif"]).all()

    groups = stats.momentum_group_returns(panel)
    assert len(groups) >= 2
    assert {"group", "n", "mean_Y1", "mean_ExecRet5"}.issubset(groups.columns)


def test_models_run_on_purged_time_splits(price_csv):
    panel = features.build_panel(price_csv)
    metrics, predictions = models.evaluate_models(
        panel, "Y1", model_names=("ridge", "random_forest", "xgboost"), n_splits=2
    )
    oos = metrics[metrics["fold"] == "OOS_ALL"]
    assert set(oos["model"]) == {"ridge", "random_forest", "xgboost"}
    assert np.isfinite(oos["r2"]).all()
    assert not predictions.empty
    assert ["ridge", "random_forest", "xgboost"] == list(dict.fromkeys(predictions["model"]))
