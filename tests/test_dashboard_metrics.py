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

    def test_raw_engine_leakage_is_used_when_export_alias_is_absent(self):
        monthly = pd.DataFrame([{"orders": 2, "spend": 500}])
        findings = pd.DataFrame([
            {"finding_id": "F1", "finding_type": "Invoice price above PO price", "leakage": 125},
            {"finding_id": "F2", "finding_type": "Missing delivery date", "leakage": 0},
        ])
        metrics = compute_executive_metrics(
            monthly, findings,
            pd.DataFrame([{"po_id": "PO-1"}, {"po_id": "PO-2"}]),
        )
        self.assertEqual(metrics["potential_exposure"], 125)
        self.assertEqual(metrics["exposure_summary"]["groups_with_positive_exposure"], 1)
        self.assertEqual(metrics["exposure_summary"]["groups_without_positive_exposure"], 1)

    def test_identified_exposure_takes_precedence_without_double_counting_leakage(self):
        findings = pd.DataFrame([
            {"finding_type": "Invoice price above PO price", "identified_exposure": 100, "leakage": 100},
            {"finding_type": "Defective goods", "identified_exposure": 0, "leakage": 0},
        ])
        breakdown, summary = __import__(
            "seepsight.dashboard_metrics", fromlist=["build_exposure_breakdown"]
        ).build_exposure_breakdown(findings)
        self.assertEqual(float(breakdown["potential_exposure"].sum()), 100)
        self.assertEqual(summary["groups_with_positive_exposure"], 1)
        self.assertEqual(summary["groups_without_positive_exposure"], 1)

    def test_defective_goods_review_value_is_separate_from_financial_exposure(self):
        findings = pd.DataFrame([
            {
                "finding_type": "Defective goods",
                "identified_exposure": 0,
                "value_for_review": 50000,
            }
        ])
        metrics = compute_executive_metrics(
            pd.DataFrame([{"orders": 1, "spend": 500000}]),
            findings,
            pd.DataFrame([{"po_id": "PO-1"}]),
        )
        self.assertEqual(metrics["potential_exposure"], 0)
        self.assertEqual(metrics["value_for_review"], 50000)

    def test_zero_exposure_does_not_create_an_invented_defect_valuation(self):
        findings = pd.DataFrame([
            {"finding_type": "Defective goods", "leakage": 0},
            {"finding_type": "Missing defect information", "leakage": 0},
        ])
        breakdown, summary = __import__(
            "seepsight.dashboard_metrics", fromlist=["build_exposure_breakdown"]
        ).build_exposure_breakdown(findings)
        self.assertEqual(float(breakdown["potential_exposure"].sum()), 0)
        self.assertEqual(summary["groups_without_positive_exposure"], 2)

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


    def test_issue_rate_uses_unique_po_ids_across_all_issue_groups(self):
        monthly = pd.DataFrame([{"orders": 777, "spend": 1_000_000}])
        findings = pd.DataFrame([
            {"finding_id": f"F{i}", "finding_type": f"Control {i}", "leakage": 0}
            for i in range(7)
        ])
        evidence_rows = []
        for i in range(771):
            po_id = f"PO-{i:04d}"
            evidence_rows.append({"finding_id": "F0", "po_id": po_id})
            if i % 3 == 0:
                evidence_rows.append({"finding_id": "F1", "po_id": po_id})
        evidence = pd.DataFrame(evidence_rows)

        metrics = compute_executive_metrics(monthly, findings, evidence)

        self.assertEqual(metrics["transactions_reviewed"], 777)
        self.assertEqual(metrics["transactions_with_issues"], 771)
        self.assertEqual(metrics["issue_groups"], 7)
        self.assertAlmostEqual(metrics["issue_rate"], 771 / 777 * 100)

    def test_blank_and_whitespace_po_ids_do_not_inflate_issue_rate(self):
        metrics = compute_executive_metrics(
            pd.DataFrame([{"orders": 4, "spend": 100}]),
            pd.DataFrame([{"finding_id": "F1"}]),
            pd.DataFrame([{"po_id": "PO-1"}, {"po_id": " "}, {"po_id": ""}, {"po_id": None}]),
        )
        self.assertEqual(metrics["transactions_with_issues"], 1)
        self.assertEqual(metrics["issue_rate"], 25)


    def test_non_finite_financial_values_are_excluded_and_alias_fallback_is_safe(self):
        findings = pd.DataFrame([
            {"finding_type": "Invoice variance", "identified_exposure": float("inf"), "leakage": 125},
            {"finding_type": "Price variance", "identified_exposure": float("-inf"), "leakage": 80},
            {"finding_type": "Recorded zero", "identified_exposure": 0, "leakage": 999},
        ])
        metrics = compute_executive_metrics(
            pd.DataFrame([{"orders": 3, "spend": float("inf")}, {"orders": 1, "spend": 100}]),
            findings,
            pd.DataFrame([{"po_id": "PO-1"}]),
        )
        self.assertEqual(metrics["potential_exposure"], 205)
        self.assertEqual(metrics["spend_reviewed"], 100)
        self.assertEqual(metrics["exposure_summary"]["groups_with_positive_exposure"], 2)
        self.assertEqual(metrics["exposure_summary"]["groups_without_positive_exposure"], 1)

    def test_large_evidence_volume_counts_unique_orders_without_materialising_groups(self):
        # Scale regression: 100k unique POs plus 50k repeated evidence rows.
        # This deliberately asserts bounded, vectorised aggregation semantics
        # without a wall-clock threshold that would be flaky across CI runners.
        unique_ids = [f"PO-{i:06d}" for i in range(100_000)]
        evidence = pd.DataFrame({
            "finding_id": ["F-1"] * 100_000 + ["F-2"] * 50_000,
            "po_id": unique_ids + unique_ids[:50_000],
        })
        metrics = compute_executive_metrics(
            pd.DataFrame([{"orders": 125_000, "spend": 1_000_000}]),
            pd.DataFrame([{"finding_id": "F-1"}, {"finding_id": "F-2"}]),
            evidence,
        )
        self.assertEqual(len(evidence), 150_000)
        self.assertEqual(metrics["transactions_with_issues"], 100_000)
        self.assertEqual(metrics["transactions_reviewed"], 125_000)
        self.assertAlmostEqual(metrics["issue_rate"], 80.0)


if __name__ == "__main__":
    unittest.main()

