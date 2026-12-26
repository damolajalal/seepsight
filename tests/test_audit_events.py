"""Tests for bounded, credential-safe company audit events."""

import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

from seepsight import firestore_db


class CompanyAuditEventTests(unittest.TestCase):
    def test_audit_event_filters_secrets_and_persists_company_scoped_event(self):
        company = MagicMock()
        with patch.object(firestore_db, "_company_ref", return_value=company):
            event_id = firestore_db.write_company_audit_event(
                "company-a",
                "dataset.records_saved",
                "dataset",
                "dataset-a",
                {
                    "record_count": 12,
                    "api_key": "must-not-persist",
                    "nested": {"password": "hidden", "status": "complete"},
                    "amount": Decimal("10.000000000000000009"),
                },
            )

        self.assertTrue(event_id)
        event_ref = company.collection.return_value.document.return_value
        payload = event_ref.create.call_args.args[0]
        self.assertNotIn("api_key", payload["details"])
        self.assertNotIn("password", payload["details"]["nested"])
        self.assertEqual(payload["details"]["record_count"], 12)
        self.assertEqual(
            payload["details"]["amount"],
            {"__seepsight_decimal__": "10.000000000000000009"},
        )

    def test_audit_sink_failure_is_non_blocking(self):
        with patch.object(
            firestore_db, "_company_ref",
            side_effect=RuntimeError("Firestore unavailable"),
        ):
            result = firestore_db.write_company_audit_event(
                "company-a", "dataset.records_saved", "dataset", "dataset-a", {}
            )
        self.assertIsNone(result)

    def test_audit_event_rejects_oversized_details(self):
        with self.assertRaisesRegex(ValueError, "size limit"):
            firestore_db.write_company_audit_event(
                "company-a", "dataset.records_saved", "dataset", "dataset-a",
                {"description": "x" * 13_000},
            )

    def test_audit_event_rejects_invalid_event_names(self):
        with self.assertRaises(ValueError):
            firestore_db.write_company_audit_event(
                "company-a", "UPLOAD SECRET", "dataset", "dataset-a", {}
            )


    def test_recent_audit_events_are_bounded_and_company_scoped(self):
        company = MagicMock()
        query = company.collection.return_value.order_by.return_value.limit.return_value
        snapshot = MagicMock()
        snapshot.id = "event-1"
        snapshot.to_dict.return_value = {
            "event_type": "agent.step_completed",
            "resource_type": "agent_step",
            "details": {"tool_name": "investigate_finding"},
        }
        query.stream.return_value = [snapshot]
        with patch.object(firestore_db, "_company_ref", return_value=company):
            events = firestore_db.get_company_audit_events("company-a", limit=25)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_id"], "event-1")
        self.assertEqual(events[0]["event_type"], "agent.step_completed")
        company.collection.assert_called_once_with("audit_events")
        company.collection.return_value.order_by.assert_called_once_with(
            "created_at", direction="DESCENDING"
        )
        company.collection.return_value.order_by.return_value.limit.assert_called_once_with(25)

    def test_audit_event_retrieval_rejects_unbounded_limits(self):
        for limit in (0, 501, True, "10"):
            with self.subTest(limit=limit):
                with self.assertRaises(ValueError):
                    firestore_db.get_company_audit_events("company-a", limit=limit)


if __name__ == "__main__":
    unittest.main()
