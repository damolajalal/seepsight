import unittest

import pandas as pd

from seepsight.approval_limit_monitor import (
    monitor_approval_limits,
    format_approval_limit_monitor,
)


class ApprovalLimitMonitorTests(unittest.TestCase):
    def test_compares_approval_steps_with_matching_currency_limit(self):
        approvals = pd.DataFrame([
            {"po_id": "PO-1", "approval_level": "Procurement", "approver": "User A"},
            {"po_id": "PO-2", "approval_level": "Finance", "approver": "User B"},
        ])
        orders = pd.DataFrame([
            {"po_id": "PO-1", "amount": 1200, "currency": "USD"},
            {"po_id": "PO-2", "amount": 800, "currency": "USD"},
        ])
        limits = pd.DataFrame([
            {"approval_level": "Procurement", "max_amount": 1000, "currency": "USD"},
            {"approval_level": "Finance", "max_amount": 5000, "currency": "USD"},
        ])
        result = monitor_approval_limits(approvals, orders, limits)
        self.assertEqual(result["metrics"]["evaluated"], 2)
        self.assertEqual(result["metrics"]["over_limit"], 1)
        self.assertEqual(result["table"].iloc[0]["po_id"], "PO-1")
        self.assertIn("not proof of an unauthorised purchase", format_approval_limit_monitor(result))

    def test_currency_mismatch_is_not_compared(self):
        approvals = pd.DataFrame([{"po_id": "PO-1", "approval_level": "Procurement"}])
        orders = pd.DataFrame([{"po_id": "PO-1", "amount": 1200, "currency": "NGN"}])
        limits = pd.DataFrame([{"approval_level": "Procurement", "max_amount": 1000, "currency": "USD"}])
        result = monitor_approval_limits(approvals, orders, limits)
        self.assertEqual(result["metrics"]["evaluated"], 0)
        self.assertEqual(result["metrics"]["over_limit"], 0)
        self.assertEqual(result["metrics"]["insufficient_evidence"], 1)

    def test_ambiguous_authority_mapping_is_withheld(self):
        approvals = pd.DataFrame([{"po_id": "PO-1", "approval_level": "Finance"}])
        orders = pd.DataFrame([{"po_id": "PO-1", "amount": 1200, "currency": "USD"}])
        limits = pd.DataFrame([
            {"approval_level": "Finance", "max_amount": 1000, "currency": "USD"},
            {"approval_level": "Finance", "max_amount": 2000, "currency": "USD"},
        ])
        result = monitor_approval_limits(approvals, orders, limits)
        self.assertEqual(result["metrics"]["ambiguous_authority"], 1)
        self.assertEqual(result["metrics"]["evaluated"], 0)

    def test_conflicting_po_amount_rows_are_not_arbitrarily_selected(self):
        approvals = pd.DataFrame([{"po_id": "PO-1", "approval_level": "Finance"}])
        orders = pd.DataFrame([
            {"po_id": "PO-1", "amount": 1200, "currency": "USD"},
            {"po_id": "PO-1", "amount": 1400, "currency": "USD"},
        ])
        limits = pd.DataFrame([{"approval_level": "Finance", "max_amount": 1000, "currency": "USD"}])
        result = monitor_approval_limits(approvals, orders, limits)
        self.assertEqual(result["metrics"]["evaluated"], 0)
        self.assertEqual(result["metrics"]["insufficient_evidence"], 1)

    def test_missing_matrix_never_infers_limits(self):
        result = monitor_approval_limits(pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
        self.assertIn("No configured approval authority matrix", result["summary"])
        self.assertEqual(result["metrics"]["over_limit"], 0)


    def test_negative_or_non_finite_amounts_and_limits_are_not_evaluated(self):
        approvals = pd.DataFrame([
            {"po_id": "PO-NEG", "approval_level": "Finance"},
            {"po_id": "PO-INF", "approval_level": "Finance"},
        ])
        orders = pd.DataFrame([
            {"po_id": "PO-NEG", "amount": -100, "currency": "USD"},
            {"po_id": "PO-INF", "amount": float("inf"), "currency": "USD"},
        ])
        limits = pd.DataFrame([
            {"approval_level": "Finance", "max_amount": -1, "currency": "USD"},
        ])
        result = monitor_approval_limits(approvals, orders, limits)
        self.assertEqual(result["metrics"]["evaluated"], 0)
        self.assertEqual(result["metrics"]["over_limit"], 0)
        self.assertEqual(result["metrics"]["insufficient_evidence"], 2)

    def test_non_finite_authority_limit_is_not_used(self):
        approvals = pd.DataFrame([{"po_id": "PO-1", "approval_level": "Finance"}])
        orders = pd.DataFrame([{"po_id": "PO-1", "amount": 1200, "currency": "USD"}])
        limits = pd.DataFrame([
            {"approval_level": "Finance", "max_amount": float("inf"), "currency": "USD"},
        ])
        result = monitor_approval_limits(approvals, orders, limits)
        self.assertEqual(result["metrics"]["evaluated"], 0)
        self.assertEqual(result["metrics"]["over_limit"], 0)
        self.assertEqual(result["metrics"]["insufficient_evidence"], 1)


if __name__ == "__main__":
    unittest.main()


    def test_exact_duplicate_authority_rows_are_deduplicated(self):
        approvals = pd.DataFrame([{"po_id": "PO-1", "approval_level": "Finance"}])
        orders = pd.DataFrame([{"po_id": "PO-1", "amount": 1200, "currency": "USD"}])
        limits = pd.DataFrame([
            {"approval_level": "Finance", "max_amount": 1000, "currency": "USD"},
            {"approval_level": "Finance", "max_amount": 1000, "currency": "USD"},
        ])
        result = monitor_approval_limits(approvals, orders, limits)
        self.assertEqual(result["metrics"]["evaluated"], 1)
        self.assertEqual(result["metrics"]["over_limit"], 1)
