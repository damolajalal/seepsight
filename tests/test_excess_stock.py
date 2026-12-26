import unittest

import pandas as pd

from seepsight.excess_stock import analyse_excess_stock, format_excess_stock


class ExcessStockTests(unittest.TestCase):
    def test_flags_only_stock_above_explicit_maximum(self):
        stock = pd.DataFrame([
            {"product_id": "P-1", "warehouse": "Lagos", "quantity_on_hand": 18,
             "maximum_stock_level": 10, "unit": "pcs", "maximum_stock_unit": "pcs"},
            {"product_id": "P-2", "warehouse": "Abuja", "quantity_on_hand": 8,
             "maximum_stock_level": 10, "unit": "pcs", "maximum_stock_unit": "pcs"},
        ])
        result = analyse_excess_stock(stock)
        self.assertEqual(result["metrics"]["evaluated_records"], 2)
        self.assertEqual(result["metrics"]["excess_records"], 1)
        self.assertEqual(result["metrics"]["excess_quantity"], 8)
        self.assertIn("not proof of waste", format_excess_stock(result))

    def test_does_not_invent_a_maximum_stock_threshold(self):
        stock = pd.DataFrame([{"quantity_on_hand": 500}])
        result = analyse_excess_stock(stock)
        self.assertEqual(result["metrics"]["evaluated_records"], 0)
        self.assertIn("No default threshold is assumed", result["summary"])

    def test_incompatible_units_are_withheld(self):
        stock = pd.DataFrame([{
            "product_id": "P-1", "quantity_on_hand": 20,
            "maximum_stock_level": 10, "unit": "cartons",
            "maximum_stock_unit": "pieces",
        }])
        result = analyse_excess_stock(stock)
        self.assertEqual(result["metrics"]["unit_mismatches"], 1)
        self.assertEqual(result["metrics"]["excess_records"], 0)

    def test_conflicting_product_location_rows_are_withheld(self):
        stock = pd.DataFrame([
            {"product_id": "P-1", "warehouse": "Lagos", "quantity_on_hand": 20, "maximum_stock_level": 10},
            {"product_id": "P-1", "warehouse": "Lagos", "quantity_on_hand": 12, "maximum_stock_level": 10},
        ])
        result = analyse_excess_stock(stock)
        self.assertEqual(result["metrics"]["ambiguous_records"], 2)
        self.assertEqual(result["metrics"]["evaluated_records"], 0)

    def test_invalid_negative_stock_or_limit_is_not_compared(self):
        stock = pd.DataFrame([
            {"product_id": "P-1", "quantity_on_hand": -1, "maximum_stock_level": 10},
            {"product_id": "P-2", "quantity_on_hand": 20, "maximum_stock_level": -2},
        ])
        result = analyse_excess_stock(stock)
        self.assertEqual(result["metrics"]["invalid_values"], 2)
        self.assertEqual(result["metrics"]["excess_records"], 0)


if __name__ == "__main__":
    unittest.main()
