import unittest

import pandas as pd

from seepsight.procurement_cycle_time import (
    analyse_procurement_cycles,
    format_procurement_cycles,
)


class ProcurementCycleTimeTests(unittest.TestCase):
    def test_reports_each_stage_separately(self):
        tables = {
            "requisitions": pd.DataFrame([
                {"requisition_id": "R-1", "requisition_date": "2026-01-01", "approved_date": "2026-01-03"},
                {"requisition_id": "R-2", "requisition_date": "2026-01-01", "approved_date": "2026-01-05"},
            ]),
            "approvals": pd.DataFrame([
                {"po_id": "PO-1", "approval_level": "Procurement", "approval_requested_at": "2026-01-01", "approval_completed_at": "2026-01-02"},
                {"po_id": "PO-1", "approval_level": "Finance", "approval_requested_at": "2026-01-02", "approval_completed_at": "2026-01-04"},
            ]),
            "orders": pd.DataFrame([
                {"po_id": "PO-1", "po_date": "2026-01-01", "receipt_date": "2026-01-06"},
            ]),
        }
        result = analyse_procurement_cycles(tables)
        stages = result["metrics"]["stages"]
        self.assertEqual(stages["requisition_to_approval"]["valid_durations"], 2)
        self.assertEqual(stages["approval_processing"]["valid_durations"], 2)
        self.assertEqual(stages["purchase_order_to_receipt"]["median_days"], 5.0)
        self.assertIn("not combined into a single end-to-end average", format_procurement_cycles(result))

    def test_negative_and_missing_dates_are_separate(self):
        tables = {
            "requisitions": pd.DataFrame([
                {"requisition_id": "R-1", "requisition_date": "2026-01-05", "approved_date": "2026-01-03"},
                {"requisition_id": "R-2", "requisition_date": None, "approved_date": "2026-01-03"},
            ]),
        }
        result = analyse_procurement_cycles(tables)
        metrics = result["metrics"]["stages"]["requisition_to_approval"]
        self.assertEqual(metrics["negative_chronology"], 1)
        self.assertEqual(metrics["missing_dates"], 1)
        self.assertEqual(metrics["valid_durations"], 0)

    def test_conflicting_duplicate_identifiers_are_withheld(self):
        tables = {
            "orders": pd.DataFrame([
                {"po_id": "PO-1", "po_date": "2026-01-01", "receipt_date": "2026-01-02"},
                {"po_id": "PO-1", "po_date": "2026-01-01", "receipt_date": "2026-01-04"},
            ]),
        }
        result = analyse_procurement_cycles(tables)
        metrics = result["metrics"]["stages"]["purchase_order_to_receipt"]
        self.assertEqual(metrics["ambiguous_ids"], 1)
        self.assertEqual(metrics["valid_durations"], 0)

    def test_no_configured_sla_is_not_reported_as_a_breach(self):
        result = analyse_procurement_cycles({})
        self.assertIn("no SLA breach is inferred", result["summary"])
        self.assertEqual(result["metrics"]["valid_durations"], 0)


if __name__ == "__main__":
    unittest.main()
