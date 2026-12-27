import pandas as pd

from seepsight.management_action_tracker import track_management_actions


def test_tracks_status_and_explicit_overdue_dates():
    actions = pd.DataFrame([
        {"action_id":"A1","action":"Review duplicate invoice","status":"open","due_date":"2026-01-01","owner":"Team"},
        {"action_id":"A2","action":"Confirm receipt","status":"completed","due_date":"2025-12-01"},
        {"action_id":"A3","action":"Obtain quote","status":"in_progress","due_date":"2026-02-01"},
    ])
    result = track_management_actions(actions, as_of_date="2026-01-15")
    assert result["metrics"]["overdue"] == 1
    assert result["metrics"]["completed"] == 1
    assert result["table"].iloc[0]["action_id"] == "A1"


def test_missing_due_date_is_not_assumed_overdue():
    actions = pd.DataFrame([{"action_id":"A1","action":"Follow up","status":"open"}])
    result = track_management_actions(actions, as_of_date="2026-01-15")
    assert result["metrics"]["overdue"] == 0
    assert result["table"].iloc[0]["due_date_status"] == "No recorded due date"


def test_unknown_status_and_duplicate_ids_are_withheld():
    actions = pd.DataFrame([
        {"action_id":"A1","action":"One","status":"open"},
        {"action_id":"A1","action":"Duplicate","status":"open"},
        {"action_id":"A2","action":"Other","status":"maybe"},
    ])
    result = track_management_actions(actions, as_of_date="2026-01-15")
    assert result["table"].empty
    assert result["metrics"]["withheld"] == 3


def test_missing_action_register_does_not_invent_actions():
    result = track_management_actions(pd.DataFrame())
    assert result["metrics"]["total"] == 0
    assert "cannot be assessed" in result["summary"]


def test_completed_and_cancelled_actions_are_not_overdue():
    actions = pd.DataFrame([
        {"action_id":"A1","action":"Done","status":"completed","due_date":"2025-01-01"},
        {"action_id":"A2","action":"Stopped","status":"cancelled","due_date":"2025-01-01"},
    ])
    result = track_management_actions(actions, as_of_date="2026-01-01")
    assert result["metrics"]["overdue"] == 0


def test_mixed_timezone_due_dates_use_lagos_calendar_date():
    actions = pd.DataFrame([
        {"action_id":"A1","action":"Near midnight","status":"open","due_date":"2026-01-14T23:30:00-02:00"},
        {"action_id":"A2","action":"Earlier local day","status":"open","due_date":"2026-01-14T00:30:00+02:00"},
    ])
    result = track_management_actions(actions, as_of_date="2026-01-15")
    by_id = result["table"].set_index("action_id")
    assert bool(by_id.loc["A1", "overdue"]) is False
    assert bool(by_id.loc["A2", "overdue"]) is True



def test_timezone_aware_as_of_date_uses_lagos_calendar_date():
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Review", "status": "open",
         "due_date": "2026-01-14T23:30:00-02:00"},
    ])
    result = track_management_actions(
        actions, as_of_date="2026-01-15T00:30:00+02:00"
    )
    assert result["metrics"]["overdue"] == 0


def test_repeated_source_indexes_do_not_break_action_tracking():
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Review one", "status": "open",
         "due_date": "2026-01-01"},
        {"action_id": "A2", "action": "Review two", "status": "blocked",
         "due_date": "2026-01-02"},
    ], index=[4, 4])
    result = track_management_actions(actions, as_of_date="2026-01-15")
    assert set(result["table"]["action_id"]) == {"A1", "A2"}
    assert result["metrics"]["overdue"] == 2


def test_invalid_due_date_is_distinguished_from_missing_due_date():
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Malformed date", "status": "open",
         "due_date": "not-a-date"},
        {"action_id": "A2", "action": "No date", "status": "open",
         "due_date": None},
        {"action_id": "A3", "action": "Blank date", "status": "open",
         "due_date": "   "},
    ])
    result = track_management_actions(actions, as_of_date="2026-01-15")
    by_id = result["table"].set_index("action_id")
    assert by_id.loc["A1", "due_date_status"] == "Invalid recorded due date"
    assert by_id.loc["A2", "due_date_status"] == "No recorded due date"
    assert by_id.loc["A3", "due_date_status"] == "No recorded due date"
    assert result["metrics"]["invalid_due_dates"] == 1
    assert result["metrics"]["overdue"] == 0
    assert "1 non-empty due-date values could not be parsed" in result["summary"]


def test_empty_and_missing_registers_keep_a_consistent_metric_schema():
    expected = {
        "total", "open", "in_progress", "blocked", "completed", "cancelled",
        "overdue", "withheld", "invalid_due_dates", "invalid_as_of_date",
    }
    empty = track_management_actions(pd.DataFrame())
    missing = track_management_actions(pd.DataFrame([{"action_id": "A1"}]))
    assert set(empty["metrics"]) == expected
    assert set(missing["metrics"]) == expected
    assert empty["metrics"]["cancelled"] == 0
    assert missing["metrics"]["invalid_due_dates"] == 0


def test_invalid_as_of_date_does_not_use_system_date_or_mark_actions_overdue():
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Review", "status": "open",
         "due_date": "2020-01-01"},
    ])
    result = track_management_actions(actions, as_of_date="not-a-date")
    row = result["table"].iloc[0]
    assert result["metrics"]["overdue"] == 0
    assert result["metrics"]["invalid_as_of_date"] == 1
    assert bool(row["overdue"]) is False
    assert row["due_date_status"] == "Unable to assess: invalid as-of date"
    assert pd.isna(row["days_overdue"])
    assert "no current date was substituted" in result["summary"]


def test_invalid_as_of_date_metric_is_present_for_empty_and_missing_registers():
    empty = track_management_actions(pd.DataFrame())
    missing = track_management_actions(pd.DataFrame([{"action_id": "A1"}]))
    assert empty["metrics"]["invalid_as_of_date"] == 0
    assert missing["metrics"]["invalid_as_of_date"] == 0

