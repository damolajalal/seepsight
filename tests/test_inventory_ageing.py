import unittest

import pandas as pd

from seepsight.inventory_ageing import analyse_inventory_ageing, format_inventory_ageing


class InventoryAgeingTests(unittest.TestCase):
    def test_measures_stock_age_from_receipt_date(self):
        inventory = pd.DataFrame([
            {"product_id": "P-1", "warehouse": "Lagos", "batch_id": "B-1",
             "quantity_on_hand": 20, "received_date": "2026-05-01"},
            {"product_id": "P-2", "warehouse": "Abuja", "batch_id": "B-2",
             "quantity_on_hand": 10, "received_date": "2026-06-01"},
        ])
        result = analyse_inventory_ageing(inventory, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["measured_records"], 2)
        self.assertEqual(result["metrics"]["median_age_days"], 44.5)
        self.assertEqual(result["metrics"]["oldest_age_days"], 60)
        self.assertIn("No ageing-risk band", format_inventory_ageing(result))

    def test_snapshot_date_is_not_used_as_receipt_date(self):
        inventory = pd.DataFrame([
            {"product_id": "P-1", "stock_on_hand": 20, "as_of_date": "2026-06-01"},
        ])
        result = analyse_inventory_ageing(inventory, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["measured_records"], 0)
        self.assertIn("snapshot dates and po dates are not substitutes", result["summary"].casefold())

    def test_missing_future_and_invalid_evidence_are_separate(self):
        inventory = pd.DataFrame([
            {"batch_id": "B-1", "quantity": 10, "received_date": None},
            {"batch_id": "B-2", "quantity": 10, "received_date": "2026-07-01"},
            {"batch_id": "B-3", "quantity": -2, "received_date": "2026-05-01"},
        ])
        result = analyse_inventory_ageing(inventory, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["missing_receipt_date"], 1)
        self.assertEqual(result["metrics"]["future_receipt_dates"], 1)
        self.assertEqual(result["metrics"]["invalid_quantity"], 1)

    def test_conflicting_batch_rows_are_withheld(self):
        inventory = pd.DataFrame([
            {"product_id": "P-1", "warehouse": "Lagos", "batch_id": "B-1",
             "quantity_on_hand": 20, "received_date": "2026-05-01"},
            {"product_id": "P-1", "warehouse": "Lagos", "batch_id": "B-1",
             "quantity_on_hand": 15, "received_date": "2026-05-01"},
        ])
        result = analyse_inventory_ageing(inventory, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["ambiguous_batches"], 1)
        self.assertEqual(result["metrics"]["measured_records"], 0)


if __name__ == "__main__":
    unittest.main()
