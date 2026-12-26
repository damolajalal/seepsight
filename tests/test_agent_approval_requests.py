from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from seepsight import firestore_db


def test_create_agent_approval_request_persists_only_registered_write_action():
    company = MagicMock()
    with patch.object(firestore_db, "_company_ref", return_value=company), patch.object(
        firestore_db.st, "session_state",
        {"seepsight_auth": {"uid": "requester-1"}},
    ), patch.object(firestore_db, "_write_company_audit_event_to_ref") as audit:
        result = firestore_db.create_agent_approval_request(
            "company-1",
            {
                "tool_name": "create_jira_follow_up",
                "summary": "Create one consolidated investigation",
                "objective": "Review the linked procurement findings",
                "evidence_refs": ["F-1", "PO-1"],
            },
        )

    assert result["status"] == "pending"
    doc = company.collection.return_value.document.return_value
    payload = doc.create.call_args.args[0]
    assert payload["requester_uid"] == "requester-1"
    assert payload["status"] == "pending"
    assert payload["tool_name"] == "create_jira_follow_up"
    assert payload["expires_at"] > payload["created_at"]
    audit.assert_called_once()


@pytest.mark.parametrize("tool_name", ["investigate_finding", "run_arbitrary_code", ""])
def test_create_agent_approval_request_rejects_non_write_or_unknown_tools(tool_name):
    with patch.object(firestore_db, "_company_ref") as company_ref:
        with pytest.raises(ValueError):
            firestore_db.create_agent_approval_request(
                "company-1",
                {"tool_name": tool_name, "summary": "Review", "objective": "Review"},
            )
    company_ref.assert_not_called()


def test_create_agent_approval_request_bounds_summary_and_evidence():
    with pytest.raises(ValueError):
        firestore_db.create_agent_approval_request(
            "company-1",
            {"tool_name": "create_jira_follow_up", "summary": "", "objective": "Review"},
        )
    with pytest.raises(ValueError):
        firestore_db.create_agent_approval_request(
            "company-1",
            {
                "tool_name": "create_jira_follow_up", "summary": "Review",
                "objective": "Review", "evidence_refs": [str(i) for i in range(26)],
            },
        )


def test_get_company_agent_approval_requests_is_bounded_and_company_scoped():
    company = MagicMock()
    query = company.collection.return_value.order_by.return_value.limit.return_value
    snapshot = MagicMock()
    snapshot.id = "request-1"
    snapshot.to_dict.return_value = {"status": "pending", "tool_name": "create_jira_follow_up"}
    query.stream.return_value = [snapshot]
    with patch.object(firestore_db, "_company_ref", return_value=company):
        items = firestore_db.get_company_agent_approval_requests("company-1", limit=10)
    assert items[0]["request_id"] == "request-1"
    company.collection.assert_called_once_with("agent_approval_requests")
    with pytest.raises(ValueError):
        firestore_db.get_company_agent_approval_requests("company-1", limit=101)


def test_review_agent_approval_request_is_owner_only_and_one_way():
    company = MagicMock()
    reference = company.collection.return_value.document.return_value
    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.to_dict.return_value = {
        "status": "pending",
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    reference.get.return_value = snapshot
    transaction = MagicMock()
    with patch.object(firestore_db, "_company_owner_ref", return_value=company), patch.object(
        firestore_db, "get_firestore_client"
    ) as client, patch.object(
        firestore_db.st, "session_state",
        {"seepsight_auth": {"uid": "owner-1"}},
    ), patch("firebase_admin.firestore.transactional", side_effect=lambda fn: fn), patch.object(
        firestore_db, "_write_company_audit_event_to_ref"
    ) as audit:
        client.return_value.transaction.return_value = transaction
        result = firestore_db.review_agent_approval_request(
            "company-1", "request-1", "approve", "Reviewed evidence"
        )

    assert result == {"request_id": "request-1", "status": "approved"}
    updates = transaction.update.call_args.args[1]
    assert updates["status"] == "approved"
    assert updates["reviewer_uid"] == "owner-1"
    audit.assert_called_once()


def test_review_agent_approval_request_refuses_already_reviewed_request():
    company = MagicMock()
    reference = company.collection.return_value.document.return_value
    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.to_dict.return_value = {
        "status": "approved",
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    reference.get.return_value = snapshot
    with patch.object(firestore_db, "_company_owner_ref", return_value=company), patch.object(
        firestore_db, "get_firestore_client"
    ) as client, patch("firebase_admin.firestore.transactional", side_effect=lambda fn: fn):
        client.return_value.transaction.return_value = MagicMock()
        with pytest.raises(ValueError, match="Only pending"):
            firestore_db.review_agent_approval_request(
                "company-1", "request-1", "reject"
            )


def test_expired_approval_request_cannot_be_approved():
    company = MagicMock()
    reference = company.collection.return_value.document.return_value
    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.to_dict.return_value = {
        "status": "pending",
        "expires_at": datetime.now(timezone.utc) - timedelta(minutes=1),
    }
    reference.get.return_value = snapshot
    transaction = MagicMock()
    with patch.object(firestore_db, "_company_owner_ref", return_value=company), patch.object(
        firestore_db, "get_firestore_client"
    ) as client, patch("firebase_admin.firestore.transactional", side_effect=lambda fn: fn):
        client.return_value.transaction.return_value = transaction
        result = firestore_db.review_agent_approval_request(
            "company-1", "request-1", "approve"
        )
    assert result["status"] == "expired"
    transaction.update.assert_called_once()
    assert transaction.update.call_args.args[1]["status"] == "expired"
