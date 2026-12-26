import pandas as pd

from seepsight.procurement_performance_benchmark import benchmark_procurement_performance


def sample():
    return pd.DataFrame([
        {"entity_id":"S1","entity_type":"supplier","metric_name":"on_time_rate","metric_value":90,"unit":"percent","period":"2026-Q1"},
        {"entity_id":"S2","entity_type":"supplier","metric_name":"on_time_rate","metric_value":80,"unit":"percent","period":"2026-Q1"},
        {"entity_id":"S3","entity_type":"supplier","metric_name":"on_time_rate","metric_value":70,"unit":"percent","period":"2026-Q1"},
    ])


def test_compares_like_for_like_internal_peer_cohort():
    result = benchmark_procurement_performance(sample())
    assert len(result["table"]) == 3
    assert set(result["table"]["peer_median"]) == {80.0}
    assert set(result["table"]["peer_count"]) == {3}


def test_different_units_and_periods_are_not_mixed():
    frame = sample()
    frame.loc[2, "unit"] = "basis_points"
    result = benchmark_procurement_performance(frame)
    assert result["table"].empty


def test_small_cohort_is_withheld():
    result = benchmark_procurement_performance(sample().iloc[:2])
    assert result["table"].empty
    assert result["metrics"]["withheld"] == 2


def test_duplicate_entity_metric_period_is_withheld():
    frame = pd.concat([sample(), sample().iloc[[0]]], ignore_index=True)
    result = benchmark_procurement_performance(frame)
    assert result["table"].empty
    assert result["metrics"]["withheld"] == 4


def test_invalid_values_and_missing_required_fields_are_withheld():
    frame = sample()
    frame.loc[0, "metric_value"] = "unknown"
    result = benchmark_procurement_performance(frame)
    assert result["table"].empty
    assert result["metrics"]["withheld"] == 3
    missing = benchmark_procurement_performance(pd.DataFrame({"entity_id":["S1"]}))
    assert "required fields are missing" in missing["summary"]


def test_no_industry_benchmark_or_better_worse_claim():
    result = benchmark_procurement_performance(sample())
    assert "not industry benchmarks" in result["summary"]
    assert "not labelled better" in result["summary"]


def test_invalid_minimum_peer_threshold_is_rejected():
    for value in (True, 2, 0, "3", 3.5):
        result = benchmark_procurement_performance(sample(), minimum_peers=value)
        assert result["table"].empty
        assert "minimum_peers must be an integer of at least 3" in result["summary"]
