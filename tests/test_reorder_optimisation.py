import unittest
import pandas as pd
from seepsight.reorder_optimisation import optimise_reorder, format_reorder_optimisation


class ReorderOptimisationTests(unittest.TestCase):
    def setUp(self):
        self.stock = pd.DataFrame([{
            "product_id": "P1", "quantity_on_hand": 20, "stock_date": "2026-06-30",
            "lead_time_days": 5, "unit": "pcs", "reorder_point": 25, "target_stock_level": 60,
        }])
        self.usage = pd.DataFrame([
            {"product_id": "P1", "usage_date": "2026-06-26", "quantity_used": 10, "unit": "pcs"},
            {"product_id": "P1", "usage_date": "2026-06-30", "quantity_used": 10, "unit": "pcs"},
        ])

    def test_only_explicit_thresholds_generate_order_quantity(self):
        result = optimise_reorder(self.stock, self.usage)
        row = result["table"].iloc[0]
        self.assertEqual(row["reorder_status"], "Reorder review")
        self.assertEqual(row["suggested_order_quantity"], 40)
        self.assertEqual(row["lead_time_demand"], 20)

    def test_no_default_reorder_point_or_target(self):
        stock = self.stock.drop(columns=["reorder_point", "target_stock_level"])
        result = optimise_reorder(stock, self.usage)
        row = result["table"].iloc[0]
        self.assertEqual(row["reorder_status"], "Insufficient policy evidence")
        self.assertTrue(pd.isna(row["suggested_order_quantity"]))

    def test_unit_mismatch_is_withheld(self):
        usage = self.usage.copy()
        usage.loc[0, "unit"] = "cartons"
        result = optimise_reorder(self.stock, usage)
        self.assertEqual(result["metrics"]["unit_conflicts"], 1)
        self.assertTrue(result["table"].empty)

    def test_missing_lead_time_is_not_inferred(self):
        stock = self.stock.drop(columns=["lead_time_days"])
        result = optimise_reorder(stock, self.usage)
        self.assertIn("explicit replenishment lead times", result["summary"])

    def test_invalid_negative_stock_is_excluded(self):
        stock = self.stock.copy()
        stock.loc[0, "quantity_on_hand"] = -1
        result = optimise_reorder(stock, self.usage)
        self.assertTrue(result["table"].empty)

    def test_summary_states_estimate_limitations(self):
        result = optimise_reorder(self.stock, self.usage)
        self.assertIn("not an automatically recommended order quantity", format_reorder_optimisation(result))


if __name__ == "__main__":
    unittest.main()
