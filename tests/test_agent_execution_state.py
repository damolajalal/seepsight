from seepsight.agent_execution_state import transition_agent_step


def read_step():
    return {"step": 1, "tool_name": "investigate_finding",
            "execution": "deterministic_read_only", "status": "planned"}


def action_step():
    return {"step": 2, "tool_name": "create_jira_follow_up",
            "execution": "approval_required", "status": "needs_approval"}


def test_read_only_step_requires_permission_and_evidence_before_success():
    running = transition_agent_step(read_step(), "running", permission_status="success")
    assert running["ok"] and running["status"] == "running"
    missing_evidence = transition_agent_step(running["step"], "success")
    assert missing_evidence["ok"]
    assert missing_evidence["status"] == "insufficient_evidence"
    assert missing_evidence["step"]["status"] == "insufficient_evidence"
    assert missing_evidence["event"]["to_status"] == "insufficient_evidence"
    success = transition_agent_step(running["step"], "success", evidence_refs=["F-1", "PO-2"])
    assert success["ok"]
    assert success["event"]["evidence_refs"] == ["F-1", "PO-2"]


def test_read_only_step_cannot_start_without_permission():
    result = transition_agent_step(read_step(), "running", permission_status="not_authorised")
    assert not result["ok"]
    assert result["status"] == "not_authorised"


def test_external_action_cannot_run_without_approval():
    result = transition_agent_step(action_step(), "running", approval_granted=False)
    assert not result["ok"]
    assert result["status"] == "needs_approval"


def test_external_action_requires_approval_and_external_reference_for_success():
    running = transition_agent_step(action_step(), "running", approval_granted=True,
                                    permission_status="success")
    assert running["ok"]
    missing_ref = transition_agent_step(running["step"], "success", approval_granted=True)
    assert not missing_ref["ok"]
    success = transition_agent_step(running["step"], "success", approval_granted=True,
                                    external_reference="JIRA-123")
    assert success["ok"]
    assert success["step"]["external_reference"] == "JIRA-123"


def test_failed_step_requires_reason_and_terminal_state_cannot_restart():
    running = transition_agent_step(read_step(), "running")
    missing_reason = transition_agent_step(running["step"], "failed")
    assert not missing_reason["ok"]
    failed = transition_agent_step(running["step"], "failed", error_message="Source system unavailable")
    assert failed["ok"]
    retry = transition_agent_step(failed["step"], "running")
    assert not retry["ok"]


def test_transition_event_records_timestamp_and_source_reference():
    result = transition_agent_step(read_step(), "running", occurred_at="2026-12-26T12:00:00Z")
    assert result["event"]["occurred_at"] == "2026-12-26T12:00:00Z"
