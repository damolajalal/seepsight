"""Regression tests for defect-quality findings."""

import unittest

import pandas as pd

from seepsight.engine import detect, DEFAULT_CONFIG


class DefectiveGoodsDetectorTests(unittest.TestCase):
    def test_valid_defect_counts_are_grouped_and_review_value_is_not_loss(self):
        ledger = pd.DataFrame([
            {"po_id": "PO-1", "supplier": "A", "ordered_qty": 100, "defective_units": 5, "po_unit_price": 20},
            {"po_id": "PO-2", "supplier": "B", "ordered_qty": 50, "defective_units": 2, "po_unit_price": 30},
        ])
        findings = detect(ledger, {**DEFAULT_CONFIG, "as_of_date": "2026-12-24"})
        defect = findings[findings["finding_type"] == "Defective goods"]
        self.assertEqual(len(defect), 1)
        self.assertEqual(defect.iloc[0]["affected_orders"], 2)
        self.assertEqual(defect.iloc[0]["value_for_review"], 160)
        self.assertEqual(defect.iloc[0]["leakage"], 0)

    def test_impossible_defect_count_above_ordered_quantity_is_not_a_finding(self):
        ledger = pd.DataFrame([
            {"po_id": "PO-1", "supplier": "A", "ordered_qty": 10, "defective_units": 11, "po_unit_price": 20},
        ])
        findings = detect(ledger, {**DEFAULT_CONFIG, "as_of_date": "2026-12-24"})
        self.assertFalse((findings["finding_type"] == "Defective goods").any())

    def test_zero_and_negative_defect_counts_are_not_findings(self):
        ledger = pd.DataFrame([
            {"po_id": "PO-1", "supplier": "A", "ordered_qty": 10, "defective_units": 0, "po_unit_price": 20},
            {"po_id": "PO-2", "supplier": "B", "ordered_qty": 10, "defective_units": -1, "po_unit_price": 20},
        ])
        findings = detect(ledger, {**DEFAULT_CONFIG, "as_of_date": "2026-12-24"})
        self.assertFalse((findings["finding_type"] == "Defective goods").any())


if __name__ == "__main__":
    unittest.main()
