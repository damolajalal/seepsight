"""Tests for confirmed, tenant-scoped procurement knowledge memory."""
import unittest
from unittest.mock import MagicMock, patch

from seepsight import procurement_memory


def _record(**overrides):
    value = {
        "category": "policy",
        "source_type": "case",
        "statement": "Invoices above the approval threshold require a second review.",
        "evidence_summary": "Recorded in the approved procurement policy case.",
        "source_ids": ["CASE-12", "POLICY-3"],
        "confidence": 0.95,
        "confirmed": True,
        "dataset_group_id": "group-a",
    }
    value.update(overrides)
    return value


class ProcurementMemoryTests(unittest.TestCase):
    def test_unconfirmed_or_invalid_memory_is_rejected(self):
        invalid_records = [
            {"confirmed": False},
            {"source_ids": []},
            {"category": "unsupported"},
            {"confidence": float("inf")},
            {"source_ids": ["bad/id"]},
        ]
        for changes in invalid_records:
            with self.subTest(changes=changes):
                with self.assertRaises((TypeError, ValueError)):
                    procurement_memory.validate_memory_record(_record(**changes))

    def test_memory_record_requires_evidence_identifiers_and_confirmation(self):
        clean = procurement_memory.validate_memory_record(_record())
        self.assertEqual(clean["source_ids"], ["CASE-12", "POLICY-3"])
        self.assertEqual(clean["dataset_group_id"], "group-a")
        self.assertEqual(clean["confidence"], 0.95)

    def test_memory_id_is_deterministic_and_dataset_scoped(self):
        first = procurement_memory._memory_id("company-a", "group-a", "policy", "Same rule")
        second = procurement_memory._memory_id("company-a", "group-a", "policy", " same   RULE ")
        other_dataset = procurement_memory._memory_id("company-a", "group-b", "policy", "Same rule")
        other_company = procurement_memory._memory_id("company-b", "group-a", "policy", "Same rule")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other_dataset)
        self.assertNotEqual(first, other_company)

    def test_memory_context_includes_provenance_and_never_invents_sources(self):
        context = procurement_memory.format_memory_context([{
            "category": "policy",
            "statement": "Two approvals are required.",
            "source_ids": ["POL-1"],
            "confidence": 0.9,
            "evidence_summary": "Approved policy record.",
            "status": "active",
        }])
        self.assertIn("Two approvals are required.", context)
        self.assertIn("POL-1", context)
        self.assertIn("supporting context", context)
        self.assertNotIn("POL-2", context)

    def test_memory_context_skips_malformed_or_archived_records(self):
        context = procurement_memory.format_memory_context([
            {"category": "policy", "statement": "No source"},
            {"category": "policy", "statement": "Old rule", "source_ids": ["OLD"], "status": "archived"},
        ])
        self.assertEqual(context, "")

    def test_memory_retrieval_excludes_other_dataset_groups(self):
        snapshots = [
            MagicMock(to_dict=lambda: {"dataset_group_id": None, "status": "active", "statement": "company-wide"}),
            MagicMock(to_dict=lambda: {"dataset_group_id": "group-a", "status": "active", "statement": "matching"}),
            MagicMock(to_dict=lambda: {"dataset_group_id": "group-b", "status": "active", "statement": "other"}),
        ]
        company = MagicMock()
        company.collection.return_value.where.return_value = "query"
        with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company), patch.object(
            procurement_memory.firestore_db, "_stream_query_pages", return_value=iter(snapshots)
        ):
            result = procurement_memory.get_company_memory("company-a", "group-a")
        self.assertEqual([item["statement"] for item in result], ["company-wide", "matching"])

    def test_memory_save_uses_verified_company_collection_and_audits(self):
        ref = MagicMock()
        ref.get.return_value.exists = False
        collection = MagicMock()
        collection.document.return_value = ref
        company = MagicMock()
        company.collection.return_value = collection
        with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company), patch.object(
            procurement_memory.firestore_db, "_write_company_audit_event_to_ref"
        ) as audit:
            memory_id = procurement_memory.save_company_memory("company-a", _record())
        self.assertEqual(len(memory_id), 40)
        ref.set.assert_called_once()
        audit.assert_called_once()


    def test_proposal_is_pending_and_never_written_as_confirmed(self):
        ref = MagicMock()
        ref.get.return_value.exists = False
        collection = MagicMock()
        collection.document.return_value = ref
        company = MagicMock()
        company.collection.return_value = collection
        with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company), patch.object(
            procurement_memory.firestore_db, "_write_company_audit_event_to_ref"
        ) as audit:
            result = procurement_memory.propose_company_memory(
                "company-a", _record(confirmed=False)
            )
        self.assertEqual(result["status"], "pending_review")
        payload = ref.set.call_args.args[0]
        self.assertFalse(payload["confirmed"])
        self.assertEqual(payload["status"], "pending_review")
        audit.assert_called_once()

    def test_active_memory_proposal_is_not_downgraded(self):
        ref = MagicMock()
        ref.get.return_value.exists = True
        ref.get.return_value.to_dict.return_value = {"status": "active"}
        collection = MagicMock()
        collection.document.return_value = ref
        company = MagicMock()
        company.collection.return_value = collection
        with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company):
            result = procurement_memory.propose_company_memory("company-a", _record())
        self.assertTrue(result["already_confirmed"])
        ref.set.assert_not_called()

    def test_review_confirms_pending_memory_and_audits_reviewer(self):
        ref = MagicMock()
        ref.get.return_value.exists = True
        ref.get.return_value.to_dict.return_value = {"status": "pending_review"}
        collection = MagicMock()
        collection.document.return_value = ref
        company = MagicMock()
        company.collection.return_value = collection
        with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company), patch.object(
            procurement_memory.firestore_db, "_write_company_audit_event_to_ref"
        ) as audit:
            result = procurement_memory.review_company_memory(
                "company-a", "memory-1", "reviewer-1", "confirm", "Checked against policy."
            )
        self.assertEqual(result["status"], "active")
        update = ref.update.call_args.args[0]
        self.assertTrue(update["confirmed"])
        self.assertEqual(update["reviewed_by"], "reviewer-1")
        audit.assert_called_once()

    def test_review_rejects_invalid_or_repeated_state_transitions(self):
        with self.assertRaises(ValueError):
            procurement_memory.review_company_memory(
                "company-a", "memory-1", "reviewer-1", "publish"
            )
        ref = MagicMock()
        ref.get.return_value.exists = True
        ref.get.return_value.to_dict.return_value = {"status": "rejected"}
        collection = MagicMock()
        collection.document.return_value = ref
        company = MagicMock()
        company.collection.return_value = collection
        with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company):
            with self.assertRaises(ValueError):
                procurement_memory.review_company_memory(
                    "company-a", "memory-1", "reviewer-1", "confirm"
                )
        ref.update.assert_not_called()


    def test_pending_memory_retrieval_returns_only_pending_records(self):
        snapshots = [
            MagicMock(to_dict=lambda: {"memory_id": "pending-1", "status": "pending_review"}),
            MagicMock(to_dict=lambda: {"memory_id": "active-1", "status": "active"}),
        ]
        company = MagicMock()
        company.collection.return_value.where.return_value = "query"
        with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company), patch.object(
            procurement_memory.firestore_db, "_stream_query_pages", return_value=iter(snapshots)
        ):
            result = procurement_memory.get_pending_company_memory("company-a")
        self.assertEqual([item["memory_id"] for item in result], ["pending-1"])


if __name__ == "__main__":
    unittest.main()
