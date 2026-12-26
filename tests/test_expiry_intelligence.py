import unittest

import pandas as pd

from seepsight.expiry_intelligence import analyse_expiry, format_expiry_analysis


class ExpiryIntelligenceTests(unittest.TestCase):
    def test_identifies_expired_today_and_future_lots(self):
        inventory = pd.DataFrame([
            {"product_id": "P-1", "batch_id": "B-1", "quantity_on_hand": 10, "expiry_date": "2026-06-29"},
            {"product_id": "P-2", "batch_id": "B-2", "quantity_on_hand": 5, "expiry_date": "2026-06-30"},
            {"product_id": "P-3", "batch_id": "B-3", "quantity_on_hand": 20, "expiry_date": "2026-07-30"},
        ])
        result = analyse_expiry(inventory, as_of="2026-06-30")
        metrics = result["metrics"]
        self.assertEqual(metrics["expired_lots"], 1)
        self.assertEqual(metrics["expired_quantity"], 10)
        self.assertEqual(metrics["expires_today"], 1)
        self.assertEqual(metrics["future_expiry_lots"], 1)
        self.assertIn("not automatically written off", format_expiry_analysis(result))

    def test_manufacture_or_po_date_is_not_used_as_expiry(self):
        inventory = pd.DataFrame([
            {"batch_id": "B-1", "quantity_on_hand": 10, "manufacture_date": "2026-01-01"},
        ])
        result = analyse_expiry(inventory, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["evaluated_lots"], 0)
        self.assertIn("manufacture dates and po dates are not expiry dates", result["summary"].casefold())

    def test_missing_expiry_and_invalid_quantity_are_separate(self):
        inventory = pd.DataFrame([
            {"batch_id": "B-1", "quantity": 10, "expiry_date": None},
            {"batch_id": "B-2", "quantity": -1, "expiry_date": "2026-07-30"},
        ])
        result = analyse_expiry(inventory, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["missing_expiry_date"], 1)
        self.assertEqual(result["metrics"]["invalid_quantity"], 1)

    def test_conflicting_lot_rows_are_withheld(self):
        inventory = pd.DataFrame([
            {"product_id": "P-1", "warehouse": "Lagos", "batch_id": "B-1",
             "quantity_on_hand": 10, "expiry_date": "2026-07-30"},
            {"product_id": "P-1", "warehouse": "Lagos", "batch_id": "B-1",
             "quantity_on_hand": 8, "expiry_date": "2026-07-30"},
        ])
        result = analyse_expiry(inventory, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["ambiguous_lots"], 1)
        self.assertEqual(result["metrics"]["evaluated_lots"], 0)


if __name__ == "__main__":
    unittest.main()
