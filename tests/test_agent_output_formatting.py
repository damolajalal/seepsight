import pandas as pd

from seepsight.management_action_tracker import format_management_action_tracker
from seepsight.investigation_history import format_investigation_history
from seepsight.procurement_performance_report import format_procurement_performance_report
from seepsight.savings_opportunity_tracker import format_savings_opportunity_tracker
from seepsight.procurement_alerts import format_procurement_alerts
from seepsight.financial_exposure_intelligence import format_financial_exposure_intelligence


def test_management_action_output_uses_real_line_breaks():
    result = {"summary": "Summary", "table": pd.DataFrame([{
        "action_id": "A1", "status": "open", "action": "Review",
        "owner": None, "due_date": pd.NaT,
    }])}
    rendered = format_management_action_tracker(result)
    assert "\n" in rendered
    assert "\\n" not in rendered


def test_investigation_history_output_uses_real_line_breaks():
    result = {"summary": "Summary", "table": pd.DataFrame([{
        "event_at": pd.Timestamp("2026-01-01T00:00:00Z"),
        "investigation_id": "I1", "event": "Created",
    }])}
    rendered = format_investigation_history(result)
    assert "\n" in rendered
    assert "\\n" not in rendered


def test_performance_report_output_uses_real_line_breaks():
    result = {"summary": "Summary", "table": pd.DataFrame([{
        "period": "2026-Q1", "metric_name": "on_time", "median": 90,
        "unit": "percent", "mean": 90, "minimum": 90, "maximum": 90,
        "observations": 1,
    }])}
    rendered = format_procurement_performance_report(result)
    assert "\n" in rendered
    assert "\\n" not in rendered


def test_savings_tracker_output_uses_real_line_breaks():
    result = {"summary": "Summary", "value_summary": pd.DataFrame([{
        "currency": "NGN", "potential_value": 100, "realised_value": 50,
    }])}
    rendered = format_savings_opportunity_tracker(result)
    assert "\n" in rendered
    assert "\\n" not in rendered


def test_alert_output_uses_real_line_breaks():
    result = {"summary": "Summary", "table": pd.DataFrame([{
        "priority": "high", "alert_type": "Finding", "source_reference": "F1",
        "message": "Review",
    }])}
    rendered = format_procurement_alerts(result)
    assert "\n" in rendered
    assert "\\n" not in rendered


def test_financial_exposure_output_uses_real_line_breaks():
    result = {"summary": "Summary", "table": pd.DataFrame([{
        "currency": "NGN", "potential_exposure": 100,
        "findings_with_recorded_exposure": 1,
    }])}
    rendered = format_financial_exposure_intelligence(result)
    assert "\n" in rendered
    assert "\\n" not in rendered
