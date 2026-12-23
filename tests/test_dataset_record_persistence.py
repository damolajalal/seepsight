"""Tests for durable company procurement record storage."""

import json
import unittest
import zlib
from decimal import Decimal
from unittest.mock import MagicMock, patch

from seepsight import firestore_db


class DatasetRecordPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.company = MagicMock()
        self.dataset_ref = MagicMock()
        self.company.collection.return_value.document.return_value = self.dataset_ref
        self.records = MagicMock()
        self.dataset_ref.collection.return_value = self.records
        self.batch = MagicMock()
        self.client = MagicMock()
        self.client.batch.return_value = self.batch
        self.company_patch = patch.object(
            firestore_db, "_company_ref", return_value=self.company
        )
        self.company_patch.start()
        self.addCleanup(self.company_patch.stop)
        self.client_patch = patch.object(
            firestore_db, "get_firestore_client", return_value=self.client
        )
        self.client_patch.start()
        self.addCleanup(self.client_patch.stop)
        self.audit_patch = patch.object(
            firestore_db, "write_company_audit_event", return_value="audit-id"
        )
        self.audit_patch.start()
        self.addCleanup(self.audit_patch.stop)

    def test_dataset_metadata_can_be_promoted_after_all_upload_parts_are_saved(self):
        metadata = {
            "status": "complete",
            "original_file_saved": True,
            "source_records_saved": True,
            "records_saved": True,
            "mapping_saved": True,
        }
        with patch.object(firestore_db, "_write_company_audit_event_to_ref"):
            saved = firestore_db.save_company_dataset(
                "company-a", "dataset-a", metadata
            )

        self.assertEqual(saved, "dataset-a")
        written = self.dataset_ref.set.call_args.args[0]
        self.assertEqual(written["status"], "complete")
        self.assertTrue(written["original_file_saved"])
        self.assertTrue(written["source_records_saved"])
        self.assertTrue(written["records_saved"])
        self.assertTrue(written["mapping_saved"])

    def test_records_are_written_and_marked_complete(self):
        saved = firestore_db.save_dataset_records(
            "company-a",
            "dataset-a",
            [{"po_id": "PO-1", "_source_tag": "original", "unit_price": Decimal("12.340000000000000009")}],
        )

        self.assertEqual(saved, 1)
        self.batch.set.assert_called_once()
        chunk_payload = self.batch.set.call_args.args[1]
        self.assertEqual(
            self.records.document.call_args.args[0],
            "chunk_00000000",
        )
        decoded = json.loads(zlib.decompress(chunk_payload["payload_zlib_json"]))
        self.assertEqual(decoded[0]["po_id"], "PO-1")
        self.assertEqual(decoded[0]["_source_tag"], "original")
        self.assertEqual(
            decoded[0]["unit_price"],
            {"__seepsight_decimal__": "12.340000000000000009"},
        )
        self.assertEqual(decoded[0]["_record_number"], 0)
        final_state = self.dataset_ref.set.call_args_list[-1].args[0]
        self.assertTrue(final_state["records_saved"])
        self.assertEqual(final_state["records_status"], "complete")
        self.assertEqual(final_state["records_storage_format"], "zlib-json-v1")
        self.assertEqual(final_state["record_count"], 1)

    def test_failed_batch_marks_dataset_records_incomplete(self):
        self.batch.commit.side_effect = RuntimeError("write failed")
        with self.assertRaisesRegex(RuntimeError, "could not be saved completely"):
            firestore_db.save_dataset_records(
                "company-a", "dataset-a", [{"po_id": "PO-1"}]
            )
        states = [call.args[0] for call in self.dataset_ref.set.call_args_list]
        self.assertEqual(states[0]["records_status"], "saving")
        self.assertEqual(states[-1]["records_status"], "failed")
        self.assertFalse(states[-1]["records_saved"])

    def test_source_rows_use_separate_status_and_collection(self):
        saved = firestore_db.save_dataset_records(
            "company-a",
            "dataset-a",
            [{"Original PO Number": "0000123", "Original Amount": "123.4500"}],
            collection_name="source_records",
        )
        self.assertEqual(saved, 1)
        self.assertEqual(
            self.dataset_ref.set.call_args_list[-1].args[0]["source_records_status"],
            "complete",
        )
        self.assertTrue(
            self.dataset_ref.set.call_args_list[-1].args[0]["source_records_saved"]
        )
        self.assertEqual(
            self.records.document.call_args.args[0],
            "chunk_00000000",
        )
        final_state = self.dataset_ref.set.call_args_list[-1].args[0]
        self.assertEqual(final_state["source_records_storage_format"], "zlib-json-v1")
        self.assertEqual(final_state["source_record_count"], 1)
        self.dataset_ref.collection.assert_any_call("source_records_chunks")

    def test_reads_records_and_restores_decimal_values(self):
        metadata = MagicMock(exists=True)
        metadata.to_dict.return_value = {
            "records_status": "complete",
            "records_storage_format": "zlib-json-v1",
            "record_count": 1,
        }
        self.dataset_ref.get.return_value = metadata
        chunk = MagicMock()
        chunk.to_dict.return_value = {
            "chunk_index": 0,
            "record_count": 1,
            "payload_zlib_json": zlib.compress(json.dumps([{
                "po_id": "PO-1",
                "_source_tag": "original",
                "unit_price": {"__seepsight_decimal__": "0.100000000000000009"},
                "_record_number": 0,
            }]).encode("utf-8")),
        }

        with patch.object(
            firestore_db, "_stream_query_pages", return_value=iter([chunk])
        ):
            values = firestore_db.get_dataset_records("company-a", "dataset-a")

        self.assertEqual(values[0]["po_id"], "PO-1")
        self.assertEqual(values[0]["_source_tag"], "original")
        self.assertEqual(values[0]["unit_price"], Decimal("0.100000000000000009"))
        self.assertNotIn("_record_number", values[0])

    def test_search_scans_middle_records_and_reports_complete_coverage(self):
        metadata = MagicMock(exists=True)
        metadata.to_dict.return_value = {"records_status": "complete", "record_count": 7}
        self.dataset_ref.get.return_value = metadata

        snapshots = []
        for number in range(7):
            row = MagicMock()
            row.to_dict.return_value = {
                "po_id": f"PO-{number}",
                "supplier": "Target Supplier" if number == 3 else "Other Supplier",
                "_record_number": number,
            }
            snapshots.append(row)

        with patch.object(firestore_db, "_stream_query_pages", return_value=iter(snapshots)):
            result = firestore_db.search_dataset_records(
                "company-a", "dataset-a", ["Target Supplier"], limit=5
            )

        self.assertEqual(result["scanned_count"], 7)
        self.assertEqual(result["match_count"], 1)
        self.assertEqual(result["records"][0]["po_id"], "PO-3")
        self.assertTrue(result["coverage_complete"])
        self.assertFalse(result["scan_limited"])

    def test_search_read_budget_reports_partial_coverage_not_no_match(self):
        metadata = MagicMock(exists=True)
        metadata.to_dict.return_value = {"records_status": "complete", "record_count": 7}
        self.dataset_ref.get.return_value = metadata

        snapshots = []
        for number in range(7):
            row = MagicMock()
            row.to_dict.return_value = {
                "po_id": f"PO-{number}", "supplier": "Other Supplier",
                "_record_number": number,
            }
            snapshots.append(row)

        with patch.object(firestore_db, "_stream_query_pages", return_value=iter(snapshots)):
            result = firestore_db.search_dataset_records(
                "company-a", "dataset-a", ["Missing Supplier"], limit=5, scan_limit=3
            )

        self.assertEqual(result["scanned_count"], 3)
        self.assertEqual(result["match_count"], 0)
        self.assertFalse(result["coverage_complete"])
        self.assertTrue(result["scan_limited"])

    def test_search_complete_no_match_is_distinguished_from_partial_scan(self):
        metadata = MagicMock(exists=True)
        metadata.to_dict.return_value = {"records_status": "complete", "record_count": 2}
        self.dataset_ref.get.return_value = metadata
        snapshots = []
        for number in range(2):
            row = MagicMock()
            row.to_dict.return_value = {
                "po_id": f"PO-{number}", "supplier": "Other Supplier",
                "_record_number": number,
            }
            snapshots.append(row)

        with patch.object(firestore_db, "_stream_query_pages", return_value=iter(snapshots)):
            result = firestore_db.search_dataset_records(
                "company-a", "dataset-a", ["Missing Supplier"], limit=5
            )

        self.assertEqual(result["match_count"], 0)
        self.assertTrue(result["coverage_complete"])
        self.assertFalse(result["scan_limited"])

    def test_search_can_explicitly_scan_more_than_default_read_budget(self):
        total = 5001
        metadata = MagicMock(exists=True)
        metadata.to_dict.return_value = {
            "records_status": "complete",
            "record_count": total,
        }
        self.dataset_ref.get.return_value = metadata
        snapshots = []
        for number in range(total):
            row = MagicMock()
            row.to_dict.return_value = {
                "po_id": f"PO-{number}",
                "supplier": "Target Supplier" if number == total - 1 else "Other Supplier",
                "_record_number": number,
            }
            snapshots.append(row)

        with patch.object(
            firestore_db, "_stream_query_pages", return_value=iter(snapshots)
        ):
            result = firestore_db.search_dataset_records(
                "company-a", "dataset-a", ["Target Supplier"],
                limit=5, scan_limit=None,
            )

        self.assertEqual(result["scanned_count"], total)
        self.assertEqual(result["match_count"], 1)
        self.assertEqual(result["records"][0]["po_id"], f"PO-{total - 1}")
        self.assertTrue(result["coverage_complete"])
        self.assertFalse(result["scan_limited"])

    def test_search_rejects_unbounded_result_limits(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 25"):
            firestore_db.search_dataset_records(
                "company-a", "dataset-a", ["PO-1"], limit=26
            )
        with self.assertRaisesRegex(ValueError, "between 1 and 25"):
            firestore_db.search_dataset_records(
                "company-a", "dataset-a", ["PO-1"], limit=250000
            )

    def test_search_rejects_unbounded_scan_budgets(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 5000"):
            firestore_db.search_dataset_records(
                "company-a", "dataset-a", ["PO-1"], scan_limit=5001
            )

    def test_dataset_deletion_recursively_removes_company_records(self):
        snapshot = MagicMock(exists=True)
        snapshot.to_dict.return_value = {"storage": None}
        self.dataset_ref.get.return_value = snapshot
        with patch.object(firestore_db, "_company_ref", return_value=self.company):
            with patch.object(firestore_db, "get_firestore_client", return_value=self.client):
                with patch.object(firestore_db, "write_company_audit_event"):
                    deleted = firestore_db.delete_company_dataset(
                        "company-a", "dataset-a"
                    )
        self.assertTrue(deleted)
        self.client.recursive_delete.assert_called_once_with(self.dataset_ref)
        self.assertEqual(
            self.dataset_ref.set.call_args.args[0]["deletion_status"],
            "deleting",
        )

    def test_dataset_delete_recursively_removes_original_file_chunks(self):
        snapshot = MagicMock(exists=True)
        snapshot.to_dict.return_value = {
            "original_file_status": "complete",
            "original_file": {"filename": "orders.csv", "chunk_count": 1},
        }
        self.dataset_ref.get.return_value = snapshot
        with patch.object(firestore_db, "_company_ref", return_value=self.company):
            with patch.object(firestore_db, "get_firestore_client", return_value=self.client):
                with patch.object(firestore_db, "write_company_audit_event"):
                    deleted = firestore_db.delete_company_dataset("company-a", "dataset-a")
        self.assertTrue(deleted)
        self.client.recursive_delete.assert_called_once_with(self.dataset_ref)

    def test_missing_dataset_records_are_not_reported_as_empty_success(self):
        metadata = MagicMock(exists=False)
        self.dataset_ref.get.return_value = metadata
        with self.assertRaises(FileNotFoundError):
            firestore_db.get_dataset_records("company-a", "missing-dataset")
        
    def test_upload_record_count_is_bounded_before_writes(self):
        class OversizedList(list):
            def __len__(self):
                return 250_001

        records = OversizedList()
        with self.assertRaisesRegex(ValueError, "250,000 records"):
            firestore_db.save_dataset_records(
                "company-a", "dataset-a", records
            )
        self.dataset_ref.set.assert_not_called()

    def test_cross_company_dataset_delete_is_denied(self):
        with patch.object(
            firestore_db, "_company_ref",
            side_effect=PermissionError("cross-company access denied"),
        ):
            with self.assertRaises(PermissionError):
                firestore_db.delete_company_dataset("company-b", "dataset-a")
        self.client.recursive_delete.assert_not_called()

    def test_firestore_document_ids_are_bounded(self):
        with self.assertRaisesRegex(ValueError, "128 UTF-8 bytes"):
            firestore_db._validate_id("x" * 129, "dataset_id")

    def test_invalid_records_are_rejected_before_writes(self):
        with self.assertRaisesRegex(TypeError, "Each procurement record"):
            firestore_db.save_dataset_records(
                "company-a", "dataset-a", [{"po_id": "PO-1"}, "not-a-record"]
            )
        self.dataset_ref.set.assert_not_called()
        self.client.batch.assert_not_called()

    def test_cross_company_record_write_is_denied_before_firestore_client(self):
        with patch.object(
            firestore_db, "_company_ref",
            side_effect=PermissionError("cross-company access denied"),
        ):
            with self.assertRaises(PermissionError):
                firestore_db.save_dataset_records(
                    "company-b", "dataset-a", [{"po_id": "PO-1"}]
                )
        self.client.batch.assert_not_called()

    def test_cross_company_record_search_is_denied_before_dataset_reads(self):
        self.company.collection.reset_mock()
        with patch.object(
            firestore_db, "_company_ref",
            side_effect=PermissionError("cross-company access denied"),
        ):
            with self.assertRaises(PermissionError):
                firestore_db.search_dataset_records(
                    "company-b", "dataset-a", ["PO-1"]
                )

        self.company.collection.assert_not_called()
        self.dataset_ref.get.assert_not_called()

    def test_oversized_record_is_rejected_before_writes(self):
        with self.assertRaisesRegex(ValueError, "too large"):
            firestore_db.save_dataset_records(
                "company-a", "dataset-a", [{"payload": "x" * 810_000}]
            )
        self.dataset_ref.set.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class CompanyPriceHistoryPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.company = MagicMock()
        self.collection = MagicMock()
        self.price_ref = MagicMock()
        self.price_ref.id = "price-123"
        self.collection.document.return_value = self.price_ref
        self.company.collection.return_value = self.collection
        self.company_patch = patch.object(
            firestore_db, "_company_ref", return_value=self.company
        )
        self.company_patch.start()
        self.addCleanup(self.company_patch.stop)

    def test_price_record_is_company_scoped_and_keeps_comparison_context(self):
        with patch.object(firestore_db, "_write_company_audit_event_to_ref"):
            record_id = firestore_db.save_company_price_record(
                "company-a",
                {
                    "item": "Maize",
                    "unit": "bag",
                    "price": "12500.50",
                    "currency": "NGN",
                    "observed_on": "2026-12-20",
                    "supplier": "Supplier A",
                    "market": "Lagos",
                    "source_type": "supplier_quote",
                    "source_reference": "QUOTE-88",
                },
            )

        self.assertEqual(record_id, "price-123")
        self.company.collection.assert_called_once_with("price_history")
        saved = self.price_ref.create.call_args.args[0]
        self.assertEqual(saved["item"], "Maize")
        self.assertEqual(saved["item_key"], "maize")
        self.assertEqual(saved["unit"], "bag")
        self.assertEqual(saved["currency"], "NGN")
        self.assertEqual(saved["price"], "12500.50")
        self.assertEqual(saved["supplier"], "Supplier A")
        self.assertEqual(saved["source_type"], "supplier_quote")

    def test_price_record_rejects_invalid_price_and_currency(self):
        base = {
            "item": "Maize", "unit": "bag", "price": "0",
            "currency": "NGN", "observed_on": "2026-12-20",
        }
        with self.assertRaisesRegex(ValueError, "positive number"):
            firestore_db.save_company_price_record("company-a", base)

        base["price"] = "1200"
        base["currency"] = "Naira"
        with self.assertRaisesRegex(ValueError, "currency"):
            firestore_db.save_company_price_record("company-a", base)

    def test_price_history_metadata_reports_when_matching_records_are_truncated(self):
        query = MagicMock()
        self.collection.order_by.return_value = query
        snapshots = []
        for identifier in ("p1", "p2", "p3"):
            snapshot = MagicMock()
            snapshot.id = identifier
            snapshot.to_dict.return_value = {
                "item": "Maize", "item_key": "maize",
                "currency": "NGN", "unit": "bag",
            }
            snapshots.append(snapshot)

        with patch.object(
            firestore_db, "_stream_query_pages", return_value=iter(snapshots)
        ), patch.object(firestore_db, "write_company_audit_event"):
            result = firestore_db.get_company_price_history(
                "company-a", limit=2, include_metadata=True
            )

        self.assertEqual(result["returned_count"], 2)
        self.assertEqual([row["price_record_id"] for row in result["records"]], ["p1", "p2"])
        self.assertTrue(result["truncated"])

    def test_price_history_metadata_reports_complete_result_when_no_extra_record_exists(self):
        query = MagicMock()
        self.collection.order_by.return_value = query
        snapshot = MagicMock()
        snapshot.id = "p1"
        snapshot.to_dict.return_value = {
            "item": "Maize", "item_key": "maize",
            "currency": "NGN", "unit": "bag",
        }

        with patch.object(
            firestore_db, "_stream_query_pages", return_value=iter([snapshot])
        ), patch.object(firestore_db, "write_company_audit_event"):
            result = firestore_db.get_company_price_history(
                "company-a", limit=2, include_metadata=True
            )

        self.assertEqual(result["returned_count"], 1)
        self.assertFalse(result["truncated"])

    def test_price_history_filters_source_type_before_applying_limit(self):
        query = MagicMock()
        self.collection.order_by.return_value = query
        rows = []
        for identifier, source_type in (
            ("new-manual", "manual"),
            ("new-quote", "supplier_quote"),
            ("old-quote", "supplier_quote"),
        ):
            snapshot = MagicMock()
            snapshot.id = identifier
            snapshot.to_dict.return_value = {
                "item": "Maize", "item_key": "maize",
                "currency": "NGN", "unit": "bag",
                "source_type": source_type,
            }
            rows.append(snapshot)

        with patch.object(
            firestore_db, "_stream_query_pages", return_value=iter(rows)
        ), patch.object(firestore_db, "write_company_audit_event"):
            result = firestore_db.get_company_price_history(
                "company-a", item="Maize", currency="NGN", unit="bag",
                source_type="supplier_quote", limit=1, include_metadata=True,
            )

        self.assertEqual(
            [row["price_record_id"] for row in result["records"]],
            ["new-quote"],
        )
        self.assertTrue(result["truncated"])

    def test_price_history_rejects_boolean_limit(self):
        with self.assertRaisesRegex(ValueError, "limit must be between"):
            firestore_db.get_company_price_history("company-a", limit=True)

    def test_price_history_keeps_legacy_positional_limit_argument(self):
        query = MagicMock()
        self.collection.order_by.return_value = query
        snapshots = []
        for identifier in ("p1", "p2", "p3"):
            snapshot = MagicMock()
            snapshot.id = identifier
            snapshot.to_dict.return_value = {
                "item": "Maize", "item_key": "maize",
                "currency": "NGN", "unit": "bag",
            }
            snapshots.append(snapshot)

        with patch.object(
            firestore_db, "_stream_query_pages", return_value=iter(snapshots)
        ), patch.object(firestore_db, "write_company_audit_event"):
            result = firestore_db.get_company_price_history(
                "company-a", None, None, None, 2
            )

        self.assertEqual(len(result), 2)
        self.assertEqual([row["price_record_id"] for row in result], ["p1", "p2"])

    def test_price_history_filters_item_currency_and_unit(self):
        query = MagicMock()
        self.collection.order_by.return_value = query
        rows = []
        for identifier, item, currency, unit in (
            ("p1", "Maize", "NGN", "bag"),
            ("p2", "Maize", "USD", "bag"),
            ("p3", "Rice", "NGN", "bag"),
            ("p4", "Maize", "NGN", "tonne"),
        ):
            snapshot = MagicMock()
            snapshot.id = identifier
            snapshot.to_dict.return_value = {
                "item": item, "item_key": item.casefold(),
                "currency": currency, "unit": unit,
            }
            rows.append(snapshot)

        with patch.object(firestore_db, "_stream_query_pages", return_value=iter(rows)), \
             patch.object(firestore_db, "write_company_audit_event"):
            result = firestore_db.get_company_price_history(
                "company-a", item="MAIZE", currency="NGN", unit="bag"
            )

        self.assertEqual([row["price_record_id"] for row in result], ["p1"])



class CompanyGoalPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.company = MagicMock()
        self.collection = MagicMock()
        self.goal_ref = MagicMock()
        self.goal_ref.id = "goal-123"
        self.collection.document.return_value = self.goal_ref
        self.company.collection.return_value = self.collection
        self.company_patch = patch.object(
            firestore_db, "_company_ref", return_value=self.company
        )
        self.company_patch.start()
        self.addCleanup(self.company_patch.stop)

    def test_goal_is_saved_under_verified_company_with_numeric_values(self):
        with patch.object(firestore_db, "_write_company_audit_event_to_ref"):
            goal_id = firestore_db.save_company_goal(
                "company-a",
                {
                    "name": "Reduce maize spend",
                    "metric": "total_spend",
                    "baseline": "100000",
                    "target": "95000",
                },
            )
        self.assertEqual(goal_id, "goal-123")
        self.company.collection.assert_called_once_with("goals")
        saved = self.goal_ref.set.call_args.args[0]
        self.assertEqual(saved["metric"], "total_spend")
        self.assertEqual(saved["baseline"], "100000")
        self.assertEqual(saved["target"], "95000")
        self.assertEqual(saved["status"], "active")

    def test_goal_rejects_invalid_metric_and_direction(self):
        with self.assertRaisesRegex(ValueError, "not supported"):
            firestore_db.save_company_goal(
                "company-a",
                {"name": "Bad metric", "metric": "profit", "baseline": 100, "target": 90},
            )
        with self.assertRaisesRegex(ValueError, "lower than the baseline"):
            firestore_db.save_company_goal(
                "company-a",
                {"name": "Bad target", "metric": "total_spend", "baseline": 100, "target": 110},
            )

    def test_supplier_performance_goal_is_accepted(self):
        with patch.object(firestore_db, "_write_company_audit_event_to_ref"):
            goal_id = firestore_db.save_company_goal(
                "company-a",
                {
                    "name": "Reduce short deliveries",
                    "metric": "short_delivery_rate",
                    "baseline": 15,
                    "target": 10,
                },
            )
        self.assertEqual(goal_id, "goal-123")
        saved = self.goal_ref.set.call_args.args[0]
        self.assertEqual(saved["metric"], "short_delivery_rate")

    def test_item_price_goal_persists_exact_comparison_scope(self):
        with patch.object(firestore_db, "_write_company_audit_event_to_ref"):
            goal_id = firestore_db.save_company_goal(
                "company-a",
                {
                    "name": "Reduce maize price",
                    "metric": "latest_recorded_unit_price",
                    "baseline": "12500",
                    "target": "11500",
                    "item": "Maize",
                    "unit": "bag",
                    "currency": "ngn",
                    "source_type": "purchase_order",
                },
            )
        self.assertEqual(goal_id, "goal-123")
        saved = self.goal_ref.set.call_args.args[0]
        self.assertEqual(saved["item"], "Maize")
        self.assertEqual(saved["unit"], "bag")
        self.assertEqual(saved["currency"], "NGN")
        self.assertEqual(saved["source_type"], "purchase_order")

    def test_company_goals_are_listed_from_company_scoped_collection(self):
        snapshot = MagicMock()
        snapshot.id = "goal-123"
        snapshot.to_dict.return_value = {
            "name": "Reduce spend", "metric": "total_spend",
            "baseline": "100", "target": "90", "status": "active",
        }
        self.collection.limit.return_value.stream.return_value = [snapshot]
        with patch.object(firestore_db, "write_company_audit_event"):
            goals = firestore_db.get_company_goals("company-a")
        self.company.collection.assert_called_once_with("goals")
        self.assertEqual(goals[0]["goal_id"], "goal-123")
        self.assertEqual(goals[0]["name"], "Reduce spend")



    def test_purchase_order_price_record_uses_stable_document_id_and_is_idempotent(self):
        with patch.object(firestore_db, "_write_company_audit_event_to_ref"):
            self.price_ref.get.return_value.exists = False
            record = {
                "item": "Maize", "unit": "bag", "price": "1250",
                "currency": "NGN", "observed_on": "2026-01-02",
                "source_type": "purchase_order", "source_reference": "PO-1",
                "idempotency_key": "stable-source-row-key",
            }
            first = firestore_db.save_company_price_record("company-a", record)
            self.price_ref.get.return_value.exists = True
            second = firestore_db.save_company_price_record("company-a", record)

        self.assertEqual(first, second)
        self.price_ref.set.assert_called_once()
        self.price_ref.create.assert_not_called()


    def test_purchase_order_price_records_are_written_in_bounded_batches(self):
        client = MagicMock()
        batch = MagicMock()
        client.batch.return_value = batch
        records = [
            {
                "item": "Maize", "unit": "bag", "price": "1250",
                "currency": "NGN", "observed_on": "2026-01-02",
                "source_type": "purchase_order", "source_reference": "PO-1",
                "idempotency_key": "stable-row-1",
            },
            {
                "item": "Rice", "unit": "kg", "price": "900",
                "currency": "NGN", "observed_on": "2026-01-03",
                "source_type": "purchase_order", "source_reference": "PO-2",
                "idempotency_key": "stable-row-2",
            },
        ]
        with patch.object(firestore_db, "get_firestore_client", return_value=client):
            with patch.object(firestore_db, "_write_company_audit_event_to_ref"):
                saved = firestore_db.save_company_price_records("company-a", records)

        self.assertEqual(saved, 2)
        self.assertEqual(batch.set.call_count, 2)
        batch.commit.assert_called_once_with()

    def test_purchase_order_price_batch_rejects_records_without_idempotency_key(self):
        client = MagicMock()
        with patch.object(firestore_db, "get_firestore_client", return_value=client):
            with self.assertRaisesRegex(ValueError, "idempotency_key"):
                firestore_db.save_company_price_records("company-a", [{
                    "item": "Maize", "unit": "bag", "price": "1250",
                    "currency": "NGN", "observed_on": "2026-01-02",
                }])
        client.batch.assert_not_called()
