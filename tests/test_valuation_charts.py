import pandas as pd

from ezquant.index_valuation_GPT import INDEX_POOL
from ezquant.industry_valuation import INDUSTRY_INDEX_POOL


def _history(values, p25=10.0, p75=20.0):
    dates = pd.date_range("2024-01-01", periods=len(values), freq="D")
    return pd.DataFrame(
        {
            "date": dates,
            "value": values,
            "p25": p25,
            "p75": p75,
        }
    )


def _load_dashboard_module():
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    path = root / "examples" / "observation" / "fundflow_dashboard.py"
    spec = importlib.util.spec_from_file_location(
        "fundflow_dashboard_under_test", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DASHBOARD = _load_dashboard_module()


def test_metric_chart_uses_single_trace_and_two_percentile_lines():
    fig, missing = DASHBOARD._make_metric_valuation_chart(
        _history([12.0, 13.0, 14.0]),
        "沪深300",
        "PE",
        DASHBOARD.VALUATION_PE_COLOR,
    )

    assert missing == []
    assert len(fig.data) == 1
    assert fig.data[0].line.color == DASHBOARD.VALUATION_PE_COLOR

    horizontal = [shape for shape in fig.layout.shapes if shape.type == "line"]
    assert len(horizontal) == 2
    assert all(shape.line.dash == "dash" for shape in horizontal)
    assert "沪深300 PE" in fig.layout.title.text

    # 单纵轴：layout 中不存在第二个 y 轴
    assert "yaxis2" not in fig.layout.to_plotly_json()


def test_metric_chart_reports_missing_percentiles_without_faking_them():
    history = _history([12.0, 13.0, 14.0])
    history["p25"] = float("nan")
    history["p75"] = float("nan")

    fig, missing = DASHBOARD._make_metric_valuation_chart(
        history,
        "沪深300",
        "PB",
        DASHBOARD.VALUATION_PB_COLOR,
    )

    assert missing == ["P25", "P75"]
    assert len(fig.layout.shapes) == 0
    assert fig.data[0].line.color == DASHBOARD.VALUATION_PB_COLOR


def test_metric_chart_uses_p25_p75_from_data_layer_unchanged():
    history = _history([12.0, 13.0, 14.0], p25=11.5, p75=19.25)

    fig, missing = DASHBOARD._make_metric_valuation_chart(
        history,
        "全指医药",
        "PE",
        DASHBOARD.VALUATION_PE_COLOR,
    )

    assert missing == []
    ys = sorted(shape.y0 for shape in fig.layout.shapes)
    assert ys == [11.5, 19.25]


def test_metric_chart_returns_none_for_empty_history():
    fig, missing = DASHBOARD._make_metric_valuation_chart(
        pd.DataFrame(columns=["date", "value", "p25", "p75"]),
        "沪深300",
        "PE",
        DASHBOARD.VALUATION_PE_COLOR,
    )

    assert fig is None
    assert missing == []


def test_chart_colors_are_blue_for_pe_and_red_for_pb():
    assert DASHBOARD.VALUATION_PE_COLOR.upper() == "#2563EB"
    assert DASHBOARD.VALUATION_PB_COLOR.upper() == "#E53935"


def test_broad_and_industry_pools_are_fully_rendered():
    assert len(INDEX_POOL) == 8
    assert len(INDUSTRY_INDEX_POOL) == 13
