"""Owner-only deletion tests for durable company procurement workspaces."""

import unittest
from unittest.mock import MagicMock, patch

from seepsight import firestore_db


def snapshot(snapshot_id, payload):
    item = MagicMock()
    item.id = snapshot_id
    item.to_dict.return_value = payload
    return item


class CompanyWorkspaceDeletionTests(unittest.TestCase):
    def test_delete_analysis_removes_its_revisions_and_orphaned_case_history(self):
        company = MagicMock()
        analyses = MagicMock()
        cases = MagicMock()
        company.collection.side_effect = lambda name: {
            "analyses": analyses,
            "cases": cases,
        }[name]
        analysis_ref = analyses.document.return_value
        analysis_ref.get.return_value.exists = True
        analysis_ref.get.return_value.to_dict.return_value = {
            "workspace_status": "complete",
            "dataset_group_id": "group-a",
        }
        case_ref = MagicMock()
        case = snapshot("case-a", {"dataset_group_id": "group-a"})
        case.reference = case_ref
        client = MagicMock()

        with patch.object(firestore_db, "_company_owner_ref", return_value=company):
            with patch.object(
                firestore_db, "_stream_query_pages",
                side_effect=[iter([]), iter([case]), iter([])],
            ):
                with patch.object(firestore_db, "get_firestore_client", return_value=client):
                    with patch.object(firestore_db, "write_company_audit_event"):
                        deleted = firestore_db.delete_company_analysis_workspace(
                            "company-a", "analysis-a"
                        )

        self.assertTrue(deleted)
        client.recursive_delete.assert_any_call(analysis_ref)
        client.recursive_delete.assert_any_call(case_ref)
        company.set.assert_called_once_with({"latest_analysis_id": None}, merge=True)

    def test_delete_analysis_preserves_case_history_when_dataset_group_is_shared(self):
        company = MagicMock()
        analyses = MagicMock()
        company.collection.return_value = analyses
        analysis_ref = analyses.document.return_value
        analysis_ref.get.return_value.exists = True
        analysis_ref.get.return_value.to_dict.return_value = {
            "workspace_status": "complete",
            "dataset_group_id": "group-a",
        }
        other = snapshot("analysis-b", {
            "workspace_status": "complete",
            "dataset_group_id": "group-a",
        })
        client = MagicMock()

        with patch.object(firestore_db, "_company_owner_ref", return_value=company):
            with patch.object(
                firestore_db, "_stream_query_pages",
                side_effect=[iter([other]), iter([other])],
            ):
                with patch.object(firestore_db, "get_firestore_client", return_value=client):
                    with patch.object(firestore_db, "write_company_audit_event"):
                        deleted = firestore_db.delete_company_analysis_workspace(
                            "company-a", "analysis-a"
                        )

        self.assertTrue(deleted)
        client.recursive_delete.assert_called_once_with(analysis_ref)
        company.collection.assert_called_once_with("analyses")

    def test_delete_analysis_protects_incomplete_workspace(self):
        company = MagicMock()
        analysis_ref = company.collection.return_value.document.return_value
        analysis_ref.get.return_value.exists = True
        analysis_ref.get.return_value.to_dict.return_value = {
            "workspace_status": "saving",
        }

        with patch.object(firestore_db, "_company_owner_ref", return_value=company):
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                firestore_db.delete_company_analysis_workspace(
                    "company-a", "analysis-a"
                )

        analysis_ref.set.assert_not_called()

    def test_clear_company_data_deletes_workspace_collections_but_preserves_audit(self):
        company = MagicMock()
        collections = {
            name: MagicMock()
            for name in ("datasets", "analyses", "cases", "connections")
        }
        company.collection.side_effect = lambda name: collections[name]
        docs = {
            "datasets": [snapshot("dataset-a", {})],
            "analyses": [snapshot("analysis-a", {})],
            "cases": [snapshot("case-a", {})],
            "connections": [snapshot("connection-a", {})],
        }
        for name, items in docs.items():
            for item in items:
                item.reference = MagicMock()
        client = MagicMock()

        with patch.object(firestore_db, "_company_owner_ref", return_value=company):
            with patch.object(
                firestore_db, "_stream_query_pages",
                side_effect=[iter(docs[name]) for name in (
                    "datasets", "analyses", "cases", "connections"
                )],
            ):
                with patch.object(firestore_db, "get_firestore_client", return_value=client):
                    with patch.object(firestore_db, "write_company_audit_event") as audit:
                        result = firestore_db.clear_company_workspace_data("company-a")

        self.assertTrue(result["cleared"])
        self.assertEqual(result["deleted"], {
            "datasets": 1, "analyses": 1, "cases": 1, "connections": 1,
        })
        self.assertEqual(client.recursive_delete.call_count, 4)
        company.set.assert_called_once_with({"latest_analysis_id": None}, merge=True)
        self.assertEqual(audit.call_args.args[1], "company.workspace_data_cleared")
        self.assertNotIn("members", [call.args[0] for call in company.collection.call_args_list])
        self.assertNotIn("audit_events", [call.args[0] for call in company.collection.call_args_list])


if __name__ == "__main__":
    unittest.main()
