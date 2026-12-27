from unittest.mock import patch

from seepsight.agent_execution import execute_agent_step


def workspace():
    return {"company_id": "co-1", "demo_mode": False}


def read_step():
    return {"step": 1, "tool_name": "investigate_finding",
            "execution": "deterministic_read_only", "status": "planned"}


def action_step():
    return {"step": 1, "tool_name": "create_jira_follow_up",
            "execution": "approval_required", "status": "needs_approval"}


def auth():
    return {"authenticated_company_id": "co-1", "authenticated_user_id": "user-1"}


def test_dispatch_invokes_only_explicit_handler_after_company_preflight():
    calls = []
    result = execute_agent_step(
        read_step(), {"workspace": workspace()},
        {"investigate_finding": lambda ctx: calls.append(ctx["tool_name"]) or {
            "status": "success", "evidence_refs": ["F-12", "PO-9"]
        }},
        **auth(),
    )
    assert result["status"] == "success"
    assert result["executed"] is True
    assert calls == ["investigate_finding"]
    assert result["transition"]["event"]["evidence_refs"] == ["F-12", "PO-9"]


def test_dispatch_fails_closed_for_missing_handler_and_unknown_tool():
    calls = []
    handlers = {"investigate_finding": lambda ctx: calls.append("called") or {}}
    missing = execute_agent_step(read_step(), {"workspace": workspace()}, {}, **auth())
    unknown_step = {**read_step(), "tool_name": "run_arbitrary_code"}
    unknown = execute_agent_step(unknown_step, {"workspace": workspace()}, handlers, **auth())
    assert not missing["executed"] and not unknown["executed"]
    assert calls == []


def test_dispatch_blocks_wrong_company_before_handler():
    calls = []
    result = execute_agent_step(
        read_step(), {"workspace": workspace()},
        {"investigate_finding": lambda ctx: calls.append("called") or {
            "evidence_refs": ["F-1"]
        }},
        authenticated_company_id="other-company",
        authenticated_user_id="user-1",
    )
    assert result["status"] == "not_authorised"
    assert not result["executed"]
    assert calls == []


def test_read_only_success_without_evidence_is_not_reported_as_success():
    result = execute_agent_step(
        read_step(), {"workspace": workspace()},
        {"investigate_finding": lambda ctx: {"status": "success", "evidence_refs": []}},
        **auth(),
    )
    assert result["executed"]
    assert result["status"] == "insufficient_evidence"
    assert result["transition"]["ok"]
    assert result["transition"]["step"]["status"] == "insufficient_evidence"


def test_write_action_requires_approval_before_handler_and_external_reference_after():
    calls = []
    handlers = {"create_jira_follow_up": lambda ctx: calls.append("created") or {
        "status": "success", "external_reference": "PROC-42"
    }}
    blocked = execute_agent_step(
        action_step(), {"workspace": workspace()}, handlers, **auth()
    )
    assert blocked["status"] == "needs_approval"
    assert not blocked["executed"]
    assert calls == []

    with patch(
        "seepsight.firestore_db.get_company_agent_approval_request",
        return_value={
            "request_id": "approval-1", "status": "approved",
            "tool_name": "create_jira_follow_up", "reviewer_uid": "owner-1",
            "expires_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ) + __import__("datetime").timedelta(hours=1),
        },
    ), patch(
        "seepsight.firestore_db.claim_agent_approval_request",
        return_value={"request_id": "approval-1", "status": "executing"},
    ), patch(
        "seepsight.firestore_db.finish_agent_approval_request",
        return_value={"request_id": "approval-1", "status": "completed"},
    ) as finish:
        approved = execute_agent_step(
            action_step(), {"workspace": workspace()}, handlers,
            approval_request_id="approval-1", **auth()
        )
    assert approved["status"] == "success"
    assert approved["executed"]
    assert calls == ["created"]
    assert approved["transition"]["step"]["external_reference"] == "PROC-42"
    finish.assert_called_once_with("co-1", "approval-1", "completed",
                                  external_reference="PROC-42")




def test_write_action_cannot_be_authorised_by_a_boolean_without_persisted_approval():
    calls = []
    result = execute_agent_step(
        action_step(), {"workspace": workspace()},
        {"create_jira_follow_up": lambda ctx: calls.append("called") or {
            "status": "success", "external_reference": "PROC-9"
        }},
        approval_granted=True, **auth(),
    )
    assert result["status"] == "needs_approval"
    assert not result["executed"]
    assert calls == []


def test_write_action_rejects_approval_for_a_different_tool():
    calls = []
    with patch(
        "seepsight.firestore_db.get_company_agent_approval_request",
        return_value={
            "request_id": "approval-2", "status": "approved",
            "tool_name": "send_supplier_communication",
            "reviewer_uid": "owner-1",
            "expires_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ) + __import__("datetime").timedelta(hours=1),
        },
    ):
        result = execute_agent_step(
            action_step(), {"workspace": workspace()},
            {"create_jira_follow_up": lambda ctx: calls.append("called") or {
                "status": "success", "external_reference": "PROC-9"
            }},
            approval_request_id="approval-2", **auth(),
        )
    assert result["status"] == "needs_approval"
    assert not result["executed"]
    assert calls == []


def test_payment_action_still_requires_verified_authority_matrix():
    step = {"step": 1, "tool_name": "approve_payment",
            "execution": "approval_required", "status": "needs_approval"}
    calls = []
    result = execute_agent_step(
        step, {"workspace": workspace()},
        {"approve_payment": lambda ctx: calls.append("paid") or {
            "external_reference": "PAY-1"
        }},
        approval_granted=True, authority_verified=True, **auth()
    )
    assert result["status"] == "not_authorised"
    assert not result["executed"]
    assert calls == []
    assert "server-verified authority matrix" in result["error"]


def test_handler_exception_is_recorded_as_failure_without_leaking_exception_text():
    def broken(_ctx):
        raise RuntimeError("private connector detail")
    result = execute_agent_step(
        read_step(), {"workspace": workspace()},
        {"investigate_finding": broken}, **auth()
    )
    assert result["status"] == "failed"
    assert result["executed"]
    assert result["transition"]["event"]["to_status"] == "failed"
    assert "private connector detail" not in str(result)


def test_execution_persists_company_scoped_audit_event_with_evidence():
    with patch("seepsight.firestore_db.write_company_audit_event", return_value="event-1") as audit:
        result = execute_agent_step(
            read_step(), {"workspace": workspace()},
            {"investigate_finding": lambda ctx: {
                "status": "success", "evidence_refs": ["F-12", "PO-9"]
            }},
            **auth(),
        )
    assert result["status"] == "success"
    audit.assert_called_once()
    args = audit.call_args.args
    assert args[0] == "co-1"
    assert args[1] == "agent.step_completed"
    assert args[2] == "agent_step"
    assert args[4]["tool_name"] == "investigate_finding"
    assert args[4]["evidence_refs"] == ["F-12", "PO-9"]


def test_blocked_execution_is_audited_without_invoking_handler():
    calls = []
    with patch("seepsight.firestore_db.write_company_audit_event", return_value="event-2") as audit:
        result = execute_agent_step(
            read_step(), {"workspace": workspace()},
            {"investigate_finding": lambda ctx: calls.append("called") or {
                "status": "success", "evidence_refs": ["F-1"]
            }},
            authenticated_company_id="other-company",
            authenticated_user_id="user-1",
        )
    assert result["status"] == "not_authorised"
    assert calls == []
    audit.assert_called_once()
    assert audit.call_args.args[1] == "agent.step_blocked"
    assert audit.call_args.args[4]["status"] == "not_authorised"


def test_demo_execution_does_not_write_company_audit_event():
    demo = {"company_id": "co-1", "demo_mode": True, "kind": "demo"}
    with patch("seepsight.firestore_db.write_company_audit_event") as audit:
        result = execute_agent_step(
            read_step(), {"workspace": demo},
            {"investigate_finding": lambda ctx: {
                "status": "success", "evidence_refs": ["F-1"]
            }},
            **auth(),
        )
    assert result["status"] == "success"
    audit.assert_not_called()


def test_expired_persisted_approval_cannot_reach_write_handler_or_claim():
    from datetime import datetime, timedelta, timezone

    calls = []
    with patch(
        "seepsight.firestore_db.get_company_agent_approval_request",
        return_value={
            "request_id": "approval-expired", "status": "approved",
            "tool_name": "create_jira_follow_up", "reviewer_uid": "owner-1",
            "expires_at": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
    ), patch(
        "seepsight.firestore_db.claim_agent_approval_request"
    ) as claim:
        result = execute_agent_step(
            action_step(), {"workspace": workspace()},
            {"create_jira_follow_up": lambda ctx: calls.append("called") or {
                "status": "success", "external_reference": "PROC-99"
            }},
            approval_request_id="approval-expired", **auth(),
        )
    assert result["status"] == "needs_approval"
    assert not result["executed"]
    assert calls == []
    claim.assert_not_called()


def test_replayed_or_unclaimable_approval_cannot_reach_write_handler():
    from datetime import datetime, timedelta, timezone

    calls = []
    with patch(
        "seepsight.firestore_db.get_company_agent_approval_request",
        return_value={
            "request_id": "approval-used", "status": "approved",
            "tool_name": "create_jira_follow_up", "reviewer_uid": "owner-1",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        },
    ), patch(
        "seepsight.firestore_db.claim_agent_approval_request",
        return_value={"request_id": "approval-used", "status": "completed"},
    ) as claim:
        result = execute_agent_step(
            action_step(), {"workspace": workspace()},
            {"create_jira_follow_up": lambda ctx: calls.append("called") or {
                "status": "success", "external_reference": "PROC-100"
            }},
            approval_request_id="approval-used", **auth(),
        )
    assert result["status"] == "needs_approval"
    assert not result["executed"]
    assert calls == []
    claim.assert_called_once_with("co-1", "approval-used", "create_jira_follow_up")

def test_consumed_approval_is_finalized_when_step_cannot_enter_running_state():
    from datetime import datetime, timedelta, timezone

    calls = []
    invalid_terminal_step = {
        **action_step(), "status": "success"
    }
    with patch(
        "seepsight.firestore_db.get_company_agent_approval_request",
        return_value={
            "request_id": "approval-transition-failure", "status": "approved",
            "tool_name": "create_jira_follow_up", "reviewer_uid": "owner-1",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        },
    ), patch(
        "seepsight.firestore_db.claim_agent_approval_request",
        return_value={"request_id": "approval-transition-failure", "status": "executing"},
    ) as claim, patch(
        "seepsight.firestore_db.finish_agent_approval_request",
        return_value={"status": "failed"},
    ) as finish, patch(
        "seepsight.firestore_db.write_company_audit_event",
        return_value="event-1",
    ):
        result = execute_agent_step(
            invalid_terminal_step, {"workspace": workspace()},
            {"create_jira_follow_up": lambda ctx: calls.append("called") or {
                "status": "success", "external_reference": "PROC-FAIL"
            }},
            approval_request_id="approval-transition-failure", **auth(),
        )

    assert result["status"] == "failed"
    assert result["executed"] is False
    assert not result["transition"]["ok"]
    assert calls == []
    claim.assert_called_once_with(
        "co-1", "approval-transition-failure", "create_jira_follow_up"
    )
    finish.assert_called_once_with(
        "co-1", "approval-transition-failure", "failed"
    )

def test_failed_approval_finalization_keeps_consumed_request_fail_closed():
    from datetime import datetime, timedelta, timezone

    calls = []
    invalid_terminal_step = {**action_step(), "status": "success"}
    with patch(
        "seepsight.firestore_db.get_company_agent_approval_request",
        return_value={
            "request_id": "approval-finalize-error", "status": "approved",
            "tool_name": "create_jira_follow_up", "reviewer_uid": "owner-1",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        },
    ), patch(
        "seepsight.firestore_db.claim_agent_approval_request",
        return_value={"request_id": "approval-finalize-error", "status": "executing"},
    ) as claim, patch(
        "seepsight.firestore_db.finish_agent_approval_request",
        side_effect=RuntimeError("database unavailable"),
    ) as finish, patch(
        "seepsight.firestore_db.write_company_audit_event",
        return_value="event-2",
    ):
        result = execute_agent_step(
            invalid_terminal_step, {"workspace": workspace()},
            {"create_jira_follow_up": lambda ctx: calls.append("called") or {
                "status": "success", "external_reference": "PROC-FAIL"
            }},
            approval_request_id="approval-finalize-error", **auth(),
        )

    assert result["status"] == "failed"
    assert result["executed"] is False
    assert calls == []
    claim.assert_called_once_with(
        "co-1", "approval-finalize-error", "create_jira_follow_up"
    )
    finish.assert_called_once_with(
        "co-1", "approval-finalize-error", "failed"
    )



def test_successful_external_action_surfaces_failed_approval_record_finalization():
    from datetime import datetime, timedelta, timezone

    calls = []
    with patch(
        "seepsight.firestore_db.get_company_agent_approval_request",
        return_value={
            "request_id": "approval-finalize-after-success", "status": "approved",
            "tool_name": "create_jira_follow_up", "reviewer_uid": "owner-1",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        },
    ), patch(
        "seepsight.firestore_db.claim_agent_approval_request",
        return_value={"request_id": "approval-finalize-after-success", "status": "executing"},
    ) as claim, patch(
        "seepsight.firestore_db.finish_agent_approval_request",
        side_effect=RuntimeError("database unavailable"),
    ) as finish, patch(
        "seepsight.firestore_db.write_company_audit_event",
        return_value="event-3",
    ):
        result = execute_agent_step(
            action_step(), {"workspace": workspace()},
            {"create_jira_follow_up": lambda ctx: calls.append("created") or {
                "status": "success", "external_reference": "PROC-101"
            }},
            approval_request_id="approval-finalize-after-success", **auth(),
        )

    assert result["status"] == "success"
    assert result["executed"] is True
    assert result["approval_finalization_status"] == "finalization_pending"
    assert "could not be finalised" in result["warning"]
    assert result["result"]["external_reference"] == "PROC-101"
    assert calls == ["created"]
    claim.assert_called_once_with(
        "co-1", "approval-finalize-after-success", "create_jira_follow_up"
    )
    finish.assert_called_once_with(
        "co-1", "approval-finalize-after-success", "completed",
        external_reference="PROC-101",
    )
