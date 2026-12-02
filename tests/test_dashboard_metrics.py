"""Tests for executive procurement dashboard metrics."""

import unittest

import pandas as pd

from seepsight.dashboard_metrics import compute_executive_metrics


class ExecutiveDashboardMetricsTests(unittest.TestCase):
    def test_counts_unique_affected_purchase_orders_not_evidence_rows(self):
        monthly = pd.DataFrame([
            {"po_month": "2026-01", "orders": 12, "spend": 1000},
            {"po_month": "2026-02", "orders": 8, "spend": 500},
        ])
        findings = pd.DataFrame([
            {"finding_id": "F1", "identified_exposure": 100},
            {"finding_id": "F2", "identified_exposure": 50},
        ])
        evidence = pd.DataFrame([
            {"finding_id": "F1", "po_id": "PO-1"},
            {"finding_id": "F1", "po_id": "PO-2"},
            {"finding_id": "F2", "po_id": "PO-1"},
            {"finding_id": "F2", "po_id": "PO-3"},
        ])

        metrics = compute_executive_metrics(monthly, findings, evidence)

        self.assertEqual(metrics["transactions_reviewed"], 20)
        self.assertEqual(metrics["transactions_with_issues"], 3)
        self.assertEqual(metrics["issue_groups"], 2)
        self.assertEqual(metrics["issue_rate"], 15)
        self.assertEqual(metrics["spend_reviewed"], 1500)
        self.assertEqual(metrics["potential_exposure"], 150)

    def test_missing_order_evidence_is_not_reported_as_zero_affected(self):
        metrics = compute_executive_metrics(
            pd.DataFrame([{"orders": 10, "spend": 100}]),
            pd.DataFrame([{"finding_id": "F1"}]),
            pd.DataFrame(),
        )
        self.assertEqual(metrics["transactions_reviewed"], 10)
        self.assertIsNone(metrics["transactions_with_issues"])
        self.assertIsNone(metrics["issue_rate"])

    def test_empty_findings_produce_zero_issue_groups(self):
        metrics = compute_executive_metrics(
            pd.DataFrame([{"orders": 5, "spend": 200}]),
            pd.DataFrame(),
            pd.DataFrame(columns=["po_id"]),
        )
        self.assertEqual(metrics["issue_groups"], 0)
        self.assertEqual(metrics["transactions_with_issues"], 0)
        self.assertEqual(metrics["issue_rate"], 0)


if __name__ == "__main__":
    unittest.main()
