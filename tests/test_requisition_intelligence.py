import unittest

import pandas as pd

from seepsight.requisition_intelligence import analyse_requisitions


class RequisitionIntelligenceTests(unittest.TestCase):
    def test_reports_statuses_cycle_time_and_unique_po_links(self):
        requisitions = pd.DataFrame([
            {"requisition_id": "REQ-1", "requisition_status": "Approved",
             "requisition_date": "2026-01-01", "approved_date": "2026-01-04"},
            {"requisition_id": "REQ-2", "requisition_status": "Pending",
             "requisition_date": "2026-01-05"},
            {"requisition_id": "REQ-3", "requisition_status": "Rejected",
             "requisition_date": "2026-01-06"},
        ])
        orders = pd.DataFrame([
            {"requisition_id": "REQ-1", "po_id": "PO-1"},
            {"requisition_id": "REQ-1", "po_id": "PO-1"},
            {"requisition_id": "REQ-1", "po_id": "PO-2"},
        ])
        result = analyse_requisitions(requisitions, orders)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["metrics"]["status_counts"],
                         {"approved": 1, "pending": 1, "rejected": 1})
        self.assertEqual(result["metrics"]["median_approval_cycle_days"], 3.0)
        req1 = result["table"].set_index("requisition_id").loc["REQ-1"]
        self.assertEqual(req1["linked_purchase_orders"], 2)
        self.assertEqual(result["metrics"]["approved_without_linked_po"], 0)

    def test_conflicting_duplicate_status_is_excluded(self):
        requisitions = pd.DataFrame([
            {"requisition_id": "REQ-1", "requisition_status": "Approved"},
            {"requisition_id": "REQ-1", "requisition_status": "Rejected"},
            {"requisition_id": "REQ-2", "requisition_status": "Pending"},
        ])
        result = analyse_requisitions(requisitions)
        self.assertEqual(result["metrics"]["ambiguous_requisition_ids"], 1)
        self.assertEqual(result["table"]["requisition_id"].tolist(), ["REQ-2"])

    def test_conflicting_line_dates_are_not_resolved_by_arbitrary_row_order(self):
        requisitions = pd.DataFrame([
            {"requisition_id": "REQ-1", "requisition_status": "Approved",
             "requisition_date": "2026-01-01", "approved_date": "2026-01-03"},
            {"requisition_id": "REQ-1", "requisition_status": "Approved",
             "requisition_date": "2026-01-02", "approved_date": "2026-01-04"},
        ])
        result = analyse_requisitions(requisitions)
        row = result["table"].iloc[0]
        self.assertTrue(pd.isna(row["approval_cycle_days"]))
        self.assertIn("conflicting requisition_date", row["evidence_status"])
        self.assertIn("conflicting approved_date", row["evidence_status"])

    def test_negative_approval_cycle_is_withheld(self):
        requisitions = pd.DataFrame([{
            "requisition_id": "REQ-1", "requisition_status": "Approved",
            "requisition_date": "2026-02-10", "approved_date": "2026-02-09",
        }])
        result = analyse_requisitions(requisitions)
        row = result["table"].iloc[0]
        self.assertTrue(pd.isna(row["approval_cycle_days"]))
        self.assertIn("precedes", row["evidence_status"])

    def test_unknown_status_is_not_assumed_pending_or_rejected(self):
        requisitions = pd.DataFrame([{
            "requisition_id": "REQ-1", "requisition_status": None,
        }])
        result = analyse_requisitions(requisitions)
        self.assertEqual(result["table"].iloc[0]["status"], "unknown")
        self.assertIn("not recorded", result["table"].iloc[0]["evidence_status"])

    def test_missing_requisition_data_returns_insufficient_evidence(self):
        result = analyse_requisitions(pd.DataFrame())
        self.assertEqual(result["status"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
