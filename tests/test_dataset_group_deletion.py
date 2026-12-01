"""Owner deletion tests for complete saved dataset groups."""

import unittest
from unittest.mock import MagicMock, patch

from seepsight import firestore_db


def snapshot(snapshot_id, payload):
    item = MagicMock()
    item.id = snapshot_id
    item.to_dict.return_value = payload
    item.reference = MagicMock()
    item.reference.id = snapshot_id
    return item


class DatasetGroupDeletionTests(unittest.TestCase):
    def test_owner_delete_removes_dataset_analysis_and_case_history(self):
        company = MagicMock()
        collections = {name: MagicMock() for name in ("datasets", "analyses", "cases")}
        company.collection.side_effect = lambda name: collections[name]
        docs = [
            [snapshot("file-a", {"dataset_group_id": "group-a"})],
            [snapshot("group-a", {"dataset_group_id": "group-a", "workspace_status": "complete"})],
            [snapshot("case-a", {"dataset_group_id": "group-a"})],
        ]
        client = MagicMock()

        with patch.object(firestore_db, "_company_owner_ref", return_value=company):
            with patch.object(
                firestore_db, "_stream_query_pages",
                side_effect=[iter(items) for items in docs] + [iter([])],
            ):
                with patch.object(firestore_db, "get_firestore_client", return_value=client):
                    with patch.object(firestore_db, "write_company_audit_event") as audit:
                        result = firestore_db.delete_company_dataset_group("company-a", "group-a")

        self.assertTrue(result)
        self.assertEqual(client.recursive_delete.call_count, 3)
        company.set.assert_called_once_with({"latest_analysis_id": None}, merge=True)
        self.assertEqual(audit.call_args.args[1], "dataset_group.deleted_by_owner")

    def test_owner_delete_returns_false_when_group_has_no_records(self):
        company = MagicMock()
        collections = {name: MagicMock() for name in ("datasets", "analyses", "cases")}
        company.collection.side_effect = lambda name: collections[name]

        with patch.object(firestore_db, "_company_owner_ref", return_value=company):
            with patch.object(
                firestore_db, "_stream_query_pages",
                side_effect=[iter([]), iter([]), iter([])],
            ):
                result = firestore_db.delete_company_dataset_group("company-a", "missing")

        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()
