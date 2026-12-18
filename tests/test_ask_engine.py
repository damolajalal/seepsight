"""Regression tests for workspace-grounded Ask Seepsight answers."""
import unittest

import pandas as pd

from seepsight.ask_engine import answer_question


class AskEngineTests(unittest.TestCase):
    def setUp(self):
        self.workspace = {
            "cur": "NGN",
            "name": "Example Co",
            "findings": pd.DataFrame([
                {"finding_id": "F1", "finding_type": "Invoice price above PO price",
                 "supplier": "Northstar Supplies", "po_id": "PO-1", "severity": "High",
                 "identified_exposure": 120000.0, "order_value_held_up": 0.0,
                 "entity": "Northstar Supplies", "affected_orders": 1},
                {"finding_id": "F2", "finding_type": "Short delivery",
                 "supplier": "Cedarline Traders", "po_id": "PO-2", "severity": "High",
                 "identified_exposure": 70000.0, "order_value_held_up": 0.0,
                 "entity": "Cedarline Traders", "affected_orders": 1},
                {"finding_id": "F3", "finding_type": "Late delivery",
                 "supplier": "Cedarline Traders", "po_id": "PO-3", "severity": "Low",
                 "identified_exposure": 0.0, "order_value_held_up": 0.0,
                 "entity": "Cedarline Traders", "affected_orders": 1},
            ]),
            "evidence": pd.DataFrame([
                {"finding_id": "F1", "invoice_unit_price": 120.0, "po_unit_price": 100.0},
                {"finding_id": "F2", "ordered_qty": 10.0, "received_qty": 8.0},
                {"finding_id": "F3", "days_late": 1.0},
            ]),
            "exposure": pd.DataFrame([
                {"supplier": "Northstar Supplies", "total": 120000.0},
                {"supplier": "Cedarline Traders", "total": 70000.0},
            ]),
            "monthly": pd.DataFrame([{"spend": 3135000.0}]),
            "log": {"detectors": {"Short delivery": "ready", "Slow approvals": "ready",
                                  "Invoice price above PO price": "ready"}},
        }

    def test_supplier_exposure_answer_uses_saved_company_values(self):
        result = answer_question(self.workspace, "Which supplier has the highest potential exposure?")
        self.assertIn("Northstar Supplies", result["answer"])
        self.assertIn("NGN 120,000.00", result["answer"])
        self.assertIsNotNone(result["table"])

    def test_supplier_specific_question_uses_grouped_finding_supplier_names(self):
        self.workspace["findings"] = pd.DataFrame([
            {
                "finding_id": "F-GROUP-1",
                "finding_type": "Short delivery",
                "entity": "Multiple suppliers",
                "supplier_names": ["Northstar Supplies", "Cedarline Traders"],
                "severity": "High",
                "affected_orders": 2,
                "identified_exposure": 190000.0,
            }
        ])
        self.workspace["evidence"] = pd.DataFrame([
            {"finding_id": "F-GROUP-1", "supplier": "Northstar Supplies", "exposure": 120000.0},
            {"finding_id": "F-GROUP-1", "supplier": "Cedarline Traders", "exposure": 70000.0},
        ])

        result = answer_question(
            self.workspace, "Which supplier has the highest potential exposure: Cedarline Traders?"
        )

        self.assertIn("Cedarline Traders", result["answer"])
        self.assertIn("NGN 70,000.00", result["answer"])
        self.assertIn("1 finding group", result["answer"])

    def test_issue_type_exposure_question_ranks_finding_types(self):
        result = answer_question(
            self.workspace, "Which issue type contributes the most exposure?"
        )
        self.assertIn("Invoice price above PO price", result["answer"])
        self.assertIn("NGN 120,000.00", result["answer"])
        self.assertIsNotNone(result["table"])
        self.assertEqual(result["table"].iloc[0]["Issue type"], "Invoice price above PO price")

    def test_invoice_question_lists_invoice_findings(self):
        result = answer_question(self.workspace, "Show me invoice price discrepancies")
        self.assertIn("1 invoice-price finding", result["answer"])
        self.assertIn("20.0000%", result["answer"])

    def test_duplicate_invoice_question_does_not_return_invoice_price_findings(self):
        self.workspace["findings"] = pd.DataFrame([
            {"finding_id": "D1", "finding_type": "Duplicate invoice", "supplier": "Northstar Supplies",
             "invoice_number": "INV-9", "severity": "High", "identified_exposure": 0.0}
        ])
        self.workspace["evidence"] = pd.DataFrame([
            {"finding_id": "D1", "invoice_number": "INV-9", "duplicate_invoice_count": 2}
        ])

        result = answer_question(self.workspace, "How many duplicate invoices were found?")

        self.assertIn("1 duplicate invoice finding", result["answer"])
        self.assertIn("INV-9", result["answer"])

    def test_payment_reconciliation_question_uses_matching_finding_type(self):
        self.workspace["findings"] = pd.DataFrame([
            {"finding_id": "P1", "finding_type": "Payments exceed invoice amount",
             "supplier": "Northstar Supplies", "po_id": "PO-9", "severity": "High",
             "identified_exposure": 45000.0}
        ])
        self.workspace["evidence"] = pd.DataFrame([
            {"finding_id": "P1", "invoice_id": "INV-9", "payment_amount": 145000.0,
             "invoice_amount": 100000.0}
        ])

        result = answer_question(self.workspace, "Show payments that exceed invoice amounts")

        self.assertIn("1 payment over invoice finding", result["answer"])
        self.assertIn("INV-9", result["answer"])

    def test_monthly_spend_trend_uses_saved_monthly_values(self):
        self.workspace["monthly"] = pd.DataFrame([
            {"po_month": "2026-08", "spend": 1000000},
            {"po_month": "2026-09", "spend": 1250000},
            {"po_month": "2026-10", "spend": 1500000},
        ])
        result = answer_question(self.workspace, "How has purchasing spend changed over time?")
        self.assertIn("increased", result["answer"])
        self.assertIn("NGN 500,000.00", result["answer"])
        self.assertIn("50.0%", result["answer"])
        self.assertEqual(len(result["table"]), 3)

    def test_one_month_does_not_claim_a_trend(self):
        result = answer_question(self.workspace, "How has purchasing spend changed over time?")
        self.assertIn("One month is not enough", result["answer"])

    def test_incomplete_detector_coverage_is_never_called_clean(self):
        self.workspace["log"]["detectors"]["Slow approvals"] = "skipped - missing approval dates"
        result = answer_question(self.workspace, "Were approvals slow?")
        self.assertIn("Coverage note", result["answer"])
        self.assertIn("incomplete", result["answer"].lower())

    def test_recommendations_are_based_on_present_finding_types(self):
        result = answer_question(self.workspace, "What should we investigate first?")
        self.assertIn("Invoice price above PO price", result["answer"])
        self.assertIn("Short delivery", result["answer"])
        self.assertIn("Late delivery", result["answer"])


    def test_action_plan_ranks_severity_before_potential_exposure(self):
        self.workspace["findings"] = pd.DataFrame([
            {
                "finding_type": "Invoice price above PO price",
                "severity": "High",
                "identified_exposure": 1000.0,
                "affected_orders": 1,
            },
            {
                "finding_type": "Late delivery",
                "severity": "Low",
                "identified_exposure": 9000000.0,
                "affected_orders": 12,
            },
        ])

        result = answer_question(self.workspace, "What should we investigate first?")

        self.assertIsNotNone(result["table"])
        self.assertEqual(result["table"].iloc[0]["Issue type"], "Invoice price above PO price")
        self.assertEqual(result["table"].iloc[0]["Severity"], "High")
        self.assertEqual(result["table"].iloc[1]["Issue type"], "Late delivery")
        self.assertEqual(result["table"].iloc[1]["Severity"], "Low")
        self.assertIn("severity", result["answer"].lower())


    def test_supplier_performance_question_includes_grouped_findings_without_overallocating_exposure(self):
        self.workspace["findings"] = pd.DataFrame([
            {
                "finding_id": "F-GROUP-1",
                "finding_type": "Short delivery",
                "entity": "Multiple suppliers",
                "supplier_names": ["Northstar Supplies", "Cedarline Traders"],
                "severity": "High",
                "identified_exposure": 190000.0,
            }
        ])
        self.workspace["evidence"] = pd.DataFrame([
            {"finding_id": "F-GROUP-1", "supplier": "Cedarline Traders",
             "exposure": 70000.0},
        ])

        result = answer_question(
            self.workspace, "What issues are associated with Cedarline Traders?"
        )

        self.assertIn("Cedarline Traders appears in 1 finding group", result["answer"])
        self.assertIn("NGN 70,000.00", result["answer"])
        self.assertNotIn("NGN 190,000.00", result["answer"])
        self.assertIsNotNone(result["table"])

    def test_grouped_supplier_finding_does_not_claim_unallocated_group_exposure(self):
        self.workspace["findings"] = pd.DataFrame([
            {
                "finding_id": "F-GROUP-2",
                "finding_type": "Short delivery",
                "entity": "Multiple suppliers",
                "supplier_names": ["Cedarline Traders", "Northstar Supplies"],
                "severity": "High",
                "identified_exposure": 190000.0,
            }
        ])
        self.workspace["evidence"] = pd.DataFrame([
            {"finding_id": "F-GROUP-2", "supplier": "Cedarline Traders"},
        ])

        result = answer_question(
            self.workspace, "What issues are associated with Cedarline Traders?"
        )

        self.assertIn("1 finding group", result["answer"])
        self.assertIn("Supplier-specific exposure is not separately available", result["answer"])
        self.assertNotIn("NGN 190,000.00", result["answer"])

    def test_category_count_questions_do_not_return_workspace_wide_count(self):
        cases = [
            ("How many invoice price discrepancies were found?", "1 invoice-price finding"),
            ("How many late deliveries were found?", "1 late-delivery finding"),
            ("How many short deliveries were found?", "1 short-delivery finding"),
        ]
        for question, expected in cases:
            with self.subTest(question=question):
                result = answer_question(self.workspace, question)
                self.assertIn(expected, result["answer"])
                self.assertNotIn("I found 3 procurement finding(s)", result["answer"])

    def test_unqualified_findings_count_remains_workspace_wide(self):
        result = answer_question(self.workspace, "How many findings were found?")
        self.assertIn("I found 3 procurement finding(s)", result["answer"])


    def test_best_supplier_question_uses_performance_not_highest_exposure(self):
        self.workspace["supplier_performance"] = pd.DataFrame([
            {"supplier": "Northstar Supplies", "orders": 12, "delivered_orders": 10,
             "avg_lead_days": 8.0, "delivery_date_coverage": 0.9,
             "defect_rate": 0.04, "defect_data_coverage": 0.9,
             "compliance_rate": 0.85, "compliance_data_coverage": 1.0,
             "overall_score": float("nan"), "ranking_status": "Insufficient comparable metrics"},
            {"supplier": "Cedarline Traders", "orders": 15, "delivered_orders": 12,
             "avg_lead_days": 9.0, "delivery_date_coverage": 0.9,
             "defect_rate": 0.02, "defect_data_coverage": 0.9,
             "compliance_rate": 0.98, "compliance_data_coverage": 1.0,
             "overall_score": float("nan"), "ranking_status": "Insufficient comparable metrics"},
        ])

        result = answer_question(self.workspace, "Which supplier is the best performing supplier?")

        self.assertIn("can't name one overall best-performing supplier", result["answer"])
        self.assertIn("Cedarline Traders", result["answer"])
        self.assertIn("highest recorded compliance", result["answer"])
        self.assertNotIn("NGN 120,000.00", result["answer"])
        self.assertIsNotNone(result["table"])

    def test_best_supplier_question_uses_score_when_all_core_metrics_are_available(self):
        self.workspace["supplier_performance"] = pd.DataFrame([
            {"supplier": "Northstar Supplies", "overall_score": 80.0},
            {"supplier": "Cedarline Traders", "overall_score": 91.5},
        ])

        result = answer_question(self.workspace, "Who is the best performing supplier?")

        self.assertIn("Cedarline Traders", result["answer"])
        self.assertIn("91.5/100", result["answer"])
        self.assertIn("equally weights", result["answer"])


    def test_best_supplier_question_can_use_scorecard_when_there_are_no_findings(self):
        self.workspace["findings"] = pd.DataFrame()
        self.workspace["supplier_performance"] = pd.DataFrame([
            {"supplier": "Northstar Supplies", "overall_score": 82.0},
            {"supplier": "Cedarline Traders", "overall_score": 91.0},
        ])

        result = answer_question(self.workspace, "Which supplier is the best performing supplier?")

        self.assertIn("Cedarline Traders", result["answer"])
        self.assertIn("91.0/100", result["answer"])


if __name__ == "__main__":
    unittest.main()
