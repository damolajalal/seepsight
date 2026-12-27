import pandas as pd

from seepsight.procurement_performance_report import build_procurement_performance_report


def sample():
    return pd.DataFrame([
        {"entity_id":"S1","metric_name":"on_time_rate","metric_value":90,"unit":"percent","period":"2026-Q1"},
        {"entity_id":"S2","metric_name":"on_time_rate","metric_value":80,"unit":"percent","period":"2026-Q1"},
        {"entity_id":"S3","metric_name":"on_time_rate","metric_value":70,"unit":"percent","period":"2026-Q1"},
        {"entity_id":"S1","metric_name":"invoice_cycle","metric_value":4,"unit":"days","period":"2026-Q1"},
    ])


def test_report_summarises_each_metric_unit_and_period_separately():
    result = build_procurement_performance_report(sample())
    assert result["metrics"]["metric_groups"] == 2
    rate = result["table"].query("metric_name == 'on_time_rate'").iloc[0]
    assert rate["median"] == 80
    assert rate["observations"] == 3


def test_report_filters_explicit_period():
    result = build_procurement_performance_report(sample(), period="2026-Q1")
    assert set(result["table"]["period"]) == {"2026-Q1"}


def test_different_units_are_never_aggregated_together():
    result = build_procurement_performance_report(sample())
    assert set(result["table"]["unit"]) == {"percent", "days"}


def test_invalid_values_are_withheld():
    frame = sample()
    frame.loc[0, "metric_value"] = "not recorded"
    result = build_procurement_performance_report(frame)
    assert result["metrics"]["withheld"] == 1
    assert result["metrics"]["observations"] == 3


def test_missing_metrics_do_not_create_reported_performance():
    result = build_procurement_performance_report(pd.DataFrame())
    assert result["metrics"]["observations"] == 0
    assert "No procurement performance metric observations" in result["summary"]


def test_report_does_not_claim_benchmark_or_effectiveness():
    result = build_procurement_performance_report(sample())
    assert "not targets, industry benchmarks" in result["summary"]



def test_repeated_source_indexes_do_not_break_performance_grouping():
    frame = sample()
    frame.index = [5, 5, 8, 8]
    result = build_procurement_performance_report(frame)
    assert result["metrics"]["observations"] == 4
    assert result["metrics"]["metric_groups"] == 2


def test_large_finite_metric_values_keep_a_finite_mean():
    frame = pd.DataFrame([
        {"metric_name": "unit_cost", "metric_value": 1e308, "unit": "NGN",
         "period": "2026-Q1"},
        {"metric_name": "unit_cost", "metric_value": 1e308, "unit": "NGN",
         "period": "2026-Q1"},
    ])
    result = build_procurement_performance_report(frame)
    row = result["table"].iloc[0]
    assert row["mean"] == 1e308
    assert row["median"] == 1e308
    assert row["minimum"] == 1e308
    assert row["maximum"] == 1e308
