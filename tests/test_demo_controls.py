"""Regression tests for the bundled Seepsight demo procurement controls."""
import os
import unittest

from seepsight import demo_controls, workspace


class DemoControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo_folder = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "data", "demo", "company_a",
        )
        cls.tables = workspace._read_supplemental_tables(cls.demo_folder)

    def test_all_registered_demo_source_tables_are_bundled(self):
        self.assertIn("invoice_amount", self.tables["invoices"].columns)
        expected = {
            "orders", "receipts", "invoices", "approvals", "suppliers",
            "products", "inventory", "payments", "requisitions", "contracts",
            "quotations", "returns", "branches", "price_amendments",
            "budgets", "market_prices",
        }
        self.assertEqual(set(self.tables), expected)

    def test_all_fourteen_supplemental_controls_execute(self):
        results = demo_controls.run(self.tables)
        self.assertEqual(len(results), 14)
        self.assertTrue(all(hasattr(frame, "empty") for frame in results.values()))

    def test_seeded_review_scenarios_are_detected(self):
        results = demo_controls.run(self.tables)
        expected_signals = [
            "Duplicate invoices",
            "Duplicate purchase orders",
            "Contract price violations",
            "Purchases from unapproved suppliers",
            "Inventory reorder risks",
            "Duplicate payment references",
            "Payments above invoice totals",
            "Payments without matching invoices",
            "Purchases against expired contracts",
            "Repeated supplier returns",
            "Rejected or poor-quality receipts",
            "Purchases against rejected requisitions",
            "Invoice quantity above accepted receipts",
            "Purchase commitments above budget",
        ]
        missing = [name for name in expected_signals if results[name].empty]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
