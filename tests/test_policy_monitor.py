import unittest

import pandas as pd

from seepsight.policy_monitor import monitor_policies, format_policy_monitor


class PolicyMonitorTests(unittest.TestCase):
    def test_evaluates_only_explicit_configured_rules(self):
        policies = pd.DataFrame([
            {"policy_id": "POL-1", "policy_name": "Approved supplier only",
             "field": "supplier_status", "operator": "in",
             "value": "approved|preferred"},
        ])
        records = pd.DataFrame([
            {"po_id": "PO-1", "supplier_status": "approved"},
            {"po_id": "PO-2", "supplier_status": "suspended"},
        ])
        result = monitor_policies(policies, records)
        self.assertEqual(result["metrics"]["evaluated"], 2)
        self.assertEqual(result["metrics"]["violations"], 1)
        self.assertEqual(result["table"].iloc[0]["po_id"], "PO-2")
        self.assertEqual(result["table"].iloc[0]["result"], "Review required")
        self.assertIn("not findings of misconduct", format_policy_monitor(result))

    def test_missing_policy_field_is_insufficient_not_a_violation(self):
        policies = pd.DataFrame([
            {"policy_id": "POL-2", "field": "approval_status",
             "operator": "eq", "value": "approved"},
        ])
        records = pd.DataFrame([{"po_id": "PO-1"}])
        result = monitor_policies(policies, records)
        self.assertEqual(result["metrics"]["violations"], 0)
        self.assertEqual(result["metrics"]["insufficient_evidence"], 1)

    def test_effective_dates_exclude_out_of_period_records(self):
        policies = pd.DataFrame([
            {"policy_id": "POL-3", "field": "amount", "operator": "lte",
             "value": "1000", "effective_from": "2026-01-01",
             "effective_to": "2026-12-31"},
        ])
        records = pd.DataFrame([
            {"po_id": "PO-1", "po_date": "2025-12-31", "amount": 1500},
            {"po_id": "PO-2", "po_date": "2026-06-01", "amount": 1200},
        ])
        result = monitor_policies(policies, records)
        self.assertEqual(result["metrics"]["evaluated"], 1)
        self.assertEqual(result["metrics"]["violations"], 1)
        self.assertEqual(result["table"].iloc[0]["po_id"], "PO-2")

    def test_inactive_and_unsupported_rules_are_not_applied(self):
        policies = pd.DataFrame([
            {"policy_id": "POL-4", "field": "amount", "operator": "lte",
             "value": "1000", "active": "false"},
            {"policy_id": "POL-5", "field": "amount", "operator": "regex",
             "value": ".*"},
        ])
        records = pd.DataFrame([{"po_id": "PO-1", "amount": 2000}])
        result = monitor_policies(policies, records)
        self.assertEqual(result["metrics"]["violations"], 0)
        self.assertEqual(result["metrics"]["inactive_or_out_of_scope"], 1)
        self.assertEqual(result["metrics"]["insufficient_evidence"], 1)

    def test_missing_policy_register_returns_no_compliance_claim(self):
        result = monitor_policies(pd.DataFrame(), pd.DataFrame([
            {"po_id": "PO-1", "amount": 100},
        ]))
        self.assertEqual(result["metrics"]["configured_rules"], 0)
        self.assertIn("No configured procurement policy", result["summary"])


if __name__ == "__main__":
    unittest.main()
