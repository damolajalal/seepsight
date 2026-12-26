from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import MagicMock, patch

from seepsight import firestore_db


class AgentApprovalRequestTests(unittest.TestCase):
    def test_create_agent_approval_request_persists_only_registered_write_action(self):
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
                {"company_id": "company-1", "demo_mode": False},
            )
        self.assertEqual(result["status"], "pending")
        doc = company.collection.return_value.document.return_value
        payload = doc.create.call_args.args[0]
        self.assertEqual(payload["requester_uid"], "requester-1")
        self.assertEqual(payload["status"], "pending")
        self.assertEqual(payload["tool_name"], "create_jira_follow_up")
        self.assertGreater(payload["expires_at"], payload["created_at"])
        audit.assert_called_once()

    def test_create_agent_approval_request_rejects_demo_or_wrong_company_workspace(self):
        request = {
            "tool_name": "create_jira_follow_up",
            "summary": "Create an investigation", "objective": "Review findings",
        }
        for workspace in (
            {"company_id": "company-1", "demo_mode": True, "kind": "demo"},
            {"company_id": "company-2", "demo_mode": False},
        ):
            with self.subTest(workspace=workspace), self.assertRaises(PermissionError):
                firestore_db.create_agent_approval_request(
                    "company-1", request, workspace
                )

    def test_create_agent_approval_request_rejects_non_write_or_unknown_tools(self):
        for tool_name in ("investigate_finding", "run_arbitrary_code", ""):
            with self.subTest(tool_name=tool_name), patch.object(
                firestore_db, "_company_ref"
            ) as company_ref:
                with self.assertRaises(ValueError):
                    firestore_db.create_agent_approval_request(
                        "company-1",
                        {"tool_name": tool_name, "summary": "Review", "objective": "Review"},
                        {"company_id": "company-1", "demo_mode": False},
                    )
                company_ref.assert_not_called()

    def test_create_agent_approval_request_bounds_summary_and_evidence(self):
        with self.assertRaises(ValueError):
            firestore_db.create_agent_approval_request(
                "company-1",
                {"tool_name": "create_jira_follow_up", "summary": "", "objective": "Review"},
                {"company_id": "company-1", "demo_mode": False},
            )
        with self.assertRaises(ValueError):
            firestore_db.create_agent_approval_request(
                "company-1",
                {
                    "tool_name": "create_jira_follow_up", "summary": "Review",
                    "objective": "Review", "evidence_refs": [str(i) for i in range(26)],
                },
                {"company_id": "company-1", "demo_mode": False},
            )

    def test_get_company_agent_approval_requests_is_bounded_and_company_scoped(self):
        company = MagicMock()
        query = company.collection.return_value.order_by.return_value.limit.return_value
        snapshot = MagicMock()
        snapshot.id = "request-1"
        snapshot.to_dict.return_value = {
            "status": "pending", "tool_name": "create_jira_follow_up"
        }
        query.stream.return_value = [snapshot]
        with patch.object(firestore_db, "_company_ref", return_value=company):
            items = firestore_db.get_company_agent_approval_requests("company-1", limit=10)
        self.assertEqual(items[0]["request_id"], "request-1")
        company.collection.assert_called_once_with("agent_approval_requests")
        with self.assertRaises(ValueError):
            firestore_db.get_company_agent_approval_requests("company-1", limit=101)

    def test_review_agent_approval_request_is_owner_only_and_one_way(self):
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
        ), patch("google.cloud.firestore.transactional", side_effect=lambda fn: fn), patch.object(
            firestore_db, "_write_company_audit_event_to_ref"
        ) as audit:
            client.return_value.transaction.return_value = transaction
            result = firestore_db.review_agent_approval_request(
                "company-1", "request-1", "approve", "Reviewed evidence"
            )
        self.assertEqual(result, {"request_id": "request-1", "status": "approved"})
        updates = transaction.update.call_args.args[1]
        self.assertEqual(updates["status"], "approved")
        self.assertEqual(updates["reviewer_uid"], "owner-1")
        audit.assert_called_once()

    def test_review_agent_approval_request_refuses_already_reviewed_request(self):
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
        ) as client, patch("google.cloud.firestore.transactional", side_effect=lambda fn: fn):
            client.return_value.transaction.return_value = MagicMock()
            with self.assertRaisesRegex(ValueError, "Only pending"):
                firestore_db.review_agent_approval_request(
                    "company-1", "request-1", "reject"
                )

    def test_expired_approval_request_cannot_be_approved(self):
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
        ) as client, patch("google.cloud.firestore.transactional", side_effect=lambda fn: fn):
            client.return_value.transaction.return_value = transaction
            result = firestore_db.review_agent_approval_request(
                "company-1", "request-1", "approve"
            )
        self.assertEqual(result["status"], "expired")
        transaction.update.assert_called_once()
        self.assertEqual(transaction.update.call_args.args[1]["status"], "expired")

    def test_approved_request_is_atomically_claimed_once_for_the_matching_tool(self):
        company = MagicMock()
        reference = company.collection.return_value.document.return_value
        snapshot = MagicMock()
        snapshot.exists = True
        snapshot.to_dict.return_value = {
            "status": "approved", "tool_name": "create_jira_follow_up",
            "reviewer_uid": "owner-1",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        }
        reference.get.return_value = snapshot
        transaction = MagicMock()
        with patch.object(firestore_db, "_company_ref", return_value=company), patch.object(
            firestore_db, "get_firestore_client"
        ) as client, patch.object(
            firestore_db.st, "session_state",
            {"seepsight_auth": {"uid": "executor-1"}},
        ), patch("google.cloud.firestore.transactional", side_effect=lambda fn: fn), patch.object(
            firestore_db, "_write_company_audit_event_to_ref"
        ):
            client.return_value.transaction.return_value = transaction
            result = firestore_db.claim_agent_approval_request(
                "company-1", "request-1", "create_jira_follow_up"
            )
        self.assertEqual(result["status"], "executing")
        updates = transaction.update.call_args.args[1]
        self.assertEqual(updates["status"], "executing")
        self.assertEqual(updates["executor_uid"], "executor-1")

    def test_approved_request_cannot_be_claimed_twice_or_for_another_tool(self):
        company = MagicMock()
        reference = company.collection.return_value.document.return_value
        snapshot = MagicMock()
        snapshot.exists = True
        snapshot.to_dict.return_value = {
            "status": "executing", "tool_name": "create_jira_follow_up",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        }
        reference.get.return_value = snapshot
        with patch.object(firestore_db, "_company_ref", return_value=company), patch.object(
            firestore_db, "get_firestore_client"
        ) as client, patch.object(
            firestore_db.st, "session_state",
            {"seepsight_auth": {"uid": "executor-1"}},
        ), patch("google.cloud.firestore.transactional", side_effect=lambda fn: fn):
            client.return_value.transaction.return_value = MagicMock()
            with self.assertRaisesRegex(ValueError, "not approved"):
                firestore_db.claim_agent_approval_request(
                    "company-1", "request-1", "create_jira_follow_up"
                )

    def test_finish_approval_request_requires_claiming_executor_and_terminal_status(self):
        company = MagicMock()
        reference = company.collection.return_value.document.return_value
        snapshot = MagicMock()
        snapshot.exists = True
        snapshot.to_dict.return_value = {
            "status": "executing", "executor_uid": "executor-1",
        }
        reference.get.return_value = snapshot
        transaction = MagicMock()
        with patch.object(firestore_db, "_company_ref", return_value=company), patch.object(
            firestore_db, "get_firestore_client"
        ) as client, patch.object(
            firestore_db.st, "session_state",
            {"seepsight_auth": {"uid": "executor-1"}},
        ), patch("google.cloud.firestore.transactional", side_effect=lambda fn: fn), patch.object(
            firestore_db, "_write_company_audit_event_to_ref"
        ):
            client.return_value.transaction.return_value = transaction
            result = firestore_db.finish_agent_approval_request(
                "company-1", "request-1", "completed", "PROC-12"
            )
        self.assertEqual(result["status"], "completed")
        updates = transaction.update.call_args.args[1]
        self.assertEqual(updates["status"], "completed")
        self.assertEqual(updates["external_reference"], "PROC-12")


if __name__ == "__main__":
    unittest.main()
