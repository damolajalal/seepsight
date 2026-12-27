import pandas as pd

from seepsight.procurement_alerts import build_procurement_alerts


def test_alerts_only_explicit_high_findings_and_overdue_actions():
    findings = pd.DataFrame([
        {"finding_id":"F1","severity":"high","status":"open","title":"Price variance"},
        {"finding_id":"F2","severity":"low","status":"open","title":"Minor issue"},
        {"finding_id":"F3","severity":"critical","status":"closed","title":"Resolved"},
    ])
    actions = pd.DataFrame([
        {"action_id":"A1","action":"Review invoice","status":"open","due_date":"2026-01-01"},
        {"action_id":"A2","action":"Complete review","status":"completed","due_date":"2026-01-01"},
    ])
    result = build_procurement_alerts(findings, actions, as_of_date="2026-01-15")
    assert result["metrics"]["alerts"] == 2
    assert set(result["table"]["source_reference"]) == {"F1", "A1"}


def test_missing_status_and_due_dates_do_not_create_alerts():
    findings = pd.DataFrame([{"finding_id":"F1","severity":"high","status":None}])
    actions = pd.DataFrame([{"action_id":"A1","action":"Review","status":"open","due_date":None}])
    result = build_procurement_alerts(findings, actions, as_of_date="2026-01-15")
    assert result["metrics"]["alerts"] == 0
    assert result["metrics"]["withheld"] == 2


def test_not_overdue_actions_do_not_alert():
    actions = pd.DataFrame([{"action_id":"A1","action":"Review","status":"open","due_date":"2026-02-01"}])
    result = build_procurement_alerts(pd.DataFrame(), actions, as_of_date="2026-01-15")
    assert result["metrics"]["alerts"] == 0


def test_empty_sources_do_not_invent_alerts():
    result = build_procurement_alerts(pd.DataFrame(), pd.DataFrame(), as_of_date="2026-01-15")
    assert result["metrics"]["alerts"] == 0
    assert "0 recorded review alerts" in result["summary"]


def test_alerts_are_review_prompts_not_loss_claims_or_notifications():
    result = build_procurement_alerts(
        pd.DataFrame([{"finding_id":"F1","severity":"high","status":"open"}]),
        pd.DataFrame(), as_of_date="2026-01-15")
    assert "not proof of loss" in result["summary"]
    assert "No notifications" in result["summary"]


def test_duplicate_finding_and_action_ids_are_withheld_from_alerts():
    findings = pd.DataFrame([
        {"finding_id": "F1", "severity": "high", "status": "open"},
        {"finding_id": "F1", "severity": "low", "status": "closed"},
    ])
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Review one", "status": "open", "due_date": "2026-01-01"},
        {"action_id": "A1", "action": "Review other", "status": "blocked", "due_date": "2026-01-02"},
    ])
    result = build_procurement_alerts(findings, actions, as_of_date="2026-01-15")
    assert result["metrics"]["alerts"] == 0
    assert result["metrics"]["withheld"] == 4


def test_mixed_timezone_action_due_dates_use_lagos_calendar_date():
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Near midnight", "status": "open", "due_date": "2026-01-14T23:30:00-02:00"},
        {"action_id": "A2", "action": "Earlier local day", "status": "open", "due_date": "2026-01-14T00:30:00+02:00"},
    ])
    result = build_procurement_alerts(pd.DataFrame(), actions, as_of_date="2026-01-15")
    assert set(result["table"]["source_reference"]) == {"A2"}



def test_timezone_aware_as_of_date_uses_lagos_calendar_date():
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Review", "status": "open",
         "due_date": "2026-01-14T23:30:00-02:00"},
    ])
    result = build_procurement_alerts(
        pd.DataFrame(), actions, as_of_date="2026-01-15T00:30:00+02:00"
    )
    # The supplied instant is 2026-01-14 in Lagos, so the action is not overdue.
    assert result["metrics"]["alerts"] == 0


def test_repeated_source_indexes_do_not_break_alert_row_mapping():
    findings = pd.DataFrame([
        {"finding_id": "F1", "severity": "high", "status": "open"},
        {"finding_id": "F2", "severity": "critical", "status": "active"},
    ], index=[7, 7])
    actions = pd.DataFrame([
        {"action_id": "A1", "action": "Review one", "status": "open",
         "due_date": "2026-01-01"},
        {"action_id": "A2", "action": "Review two", "status": "blocked",
         "due_date": "2026-01-02"},
    ], index=[3, 3])
    result = build_procurement_alerts(
        findings, actions, as_of_date="2026-01-15"
    )
    assert set(result["table"]["source_reference"]) == {"F1", "F2", "A1", "A2"}
    assert result["metrics"]["alerts"] == 4



def test_missing_finding_labels_fall_back_without_crashing():
    findings = pd.DataFrame([{
        "finding_id": "F1", "severity": "high", "status": "open",
        "title": pd.NA, "finding_type": "Price variance",
    }])
    result = build_procurement_alerts(findings, pd.DataFrame(), as_of_date="2026-01-15")
    assert result["metrics"]["alerts"] == 1
    assert result["table"].iloc[0]["message"] == "Price variance"


def test_blank_action_text_is_withheld_from_overdue_alerts():
    actions = pd.DataFrame([{
        "action_id": "A1", "action": "   ", "status": "open",
        "due_date": "2026-01-01",
    }])
    result = build_procurement_alerts(pd.DataFrame(), actions, as_of_date="2026-01-15")
    assert result["metrics"]["alerts"] == 0
    assert result["metrics"]["withheld"] == 1

def test_invalid_as_of_date_does_not_crash_or_create_false_overdue_alerts():
    findings = pd.DataFrame([{
        "finding_id": "F1", "severity": "high", "status": "open",
        "title": "Recorded finding",
    }])
    actions = pd.DataFrame([{
        "action_id": "A1", "action": "Review overdue action",
        "status": "open", "due_date": "2020-01-01",
    }])
    result = build_procurement_alerts(
        findings, actions, as_of_date="not-a-date"
    )
    assert result["metrics"]["finding_alerts"] == 1
    assert result["metrics"]["overdue_action_alerts"] == 0
    assert result["metrics"]["invalid_as_of_date"] == 1
    assert result["metrics"]["unassessed_actions"] == 1
    assert set(result["table"]["source_reference"]) == {"F1"}
    assert "no current date was substituted" in result["summary"]


def test_alert_metrics_include_date_assessment_fields_for_empty_sources():
    result = build_procurement_alerts(
        pd.DataFrame(), pd.DataFrame(), as_of_date="not-a-date"
    )
    assert result["metrics"]["invalid_as_of_date"] == 0
    assert result["metrics"]["unassessed_actions"] == 0

