import pandas as pd

from seepsight.investigation_history import build_investigation_history


def test_orders_recorded_events_and_counts_investigations():
    history = pd.DataFrame([
        {"investigation_id":"I1","finding_id":"F1","event":"Assigned","event_at":"2026-02-02T10:00:00Z"},
        {"investigation_id":"I1","finding_id":"F1","event":"Created","event_at":"2026-02-01T10:00:00Z"},
        {"investigation_id":"I2","finding_id":"F2","event":"Reviewed","event_at":"2026-02-03T10:00:00Z"},
    ])
    result = build_investigation_history(history)
    assert result["metrics"]["events"] == 3
    assert result["metrics"]["investigations"] == 2
    assert result["table"].iloc[0]["event"] == "Created"


def test_filters_by_explicit_investigation_or_finding_id():
    history = pd.DataFrame([
        {"investigation_id":"I1","finding_id":"F1","event":"Created","event_at":"2026-01-01"},
        {"investigation_id":"I2","finding_id":"F2","event":"Created","event_at":"2026-01-02"},
    ])
    result = build_investigation_history(history, finding_id="F2")
    assert result["metrics"]["events"] == 1
    assert result["table"].iloc[0]["investigation_id"] == "I2"


def test_invalid_or_undated_events_are_withheld():
    history = pd.DataFrame([
        {"investigation_id":"I1","finding_id":"F1","event":"Created","event_at":"2026-01-01"},
        {"investigation_id":"I2","finding_id":"F2","event":"Unknown date","event_at":None},
    ])
    result = build_investigation_history(history)
    assert result["metrics"]["events"] == 1
    assert result["metrics"]["withheld"] == 1


def test_missing_history_is_not_fabricated():
    result = build_investigation_history(pd.DataFrame())
    assert result["metrics"]["events"] == 0
    assert "No investigation history events" in result["summary"]


def test_missing_required_fields_are_reported():
    result = build_investigation_history(pd.DataFrame([{"investigation_id":"I1"}]))
    assert result["metrics"]["withheld"] == 1
    assert "required event fields are missing" in result["summary"]



def test_repeated_source_indexes_do_not_break_event_history():
    history = pd.DataFrame([
        {"investigation_id": "I1", "finding_id": "F1",
         "event": "Created", "event_at": "2026-01-01T10:00:00Z"},
        {"investigation_id": "I2", "finding_id": "F2",
         "event": "Reviewed", "event_at": "2026-01-02T10:00:00Z"},
    ], index=[9, 9])
    result = build_investigation_history(history)
    assert result["metrics"]["events"] == 2
    assert set(result["table"]["investigation_id"]) == {"I1", "I2"}
