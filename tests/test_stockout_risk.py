import unittest

import pandas as pd

from seepsight.stockout_risk import analyse_stockout_risk, format_stockout_risk


class StockoutRiskTests(unittest.TestCase):
    def test_estimates_cover_and_uses_explicit_lead_time(self):
        stock = pd.DataFrame([{
            "product_id": "P-1", "warehouse": "Lagos",
            "quantity_on_hand": 20, "snapshot_date": "2026-06-10",
            "lead_time_days": 10, "unit": "pcs",
        }])
        usage = pd.DataFrame([
            {"product_id": "P-1", "warehouse": "Lagos", "usage_date": "2026-06-01", "quantity_used": 5, "unit": "pcs"},
            {"product_id": "P-1", "warehouse": "Lagos", "usage_date": "2026-06-05", "quantity_used": 5, "unit": "pcs"},
        ])
        result = analyse_stockout_risk(stock, usage)
        row = result["table"].iloc[0]
        self.assertEqual(row["average_daily_usage"], 2.0)
        self.assertEqual(row["estimated_days_of_cover"], 10.0)
        self.assertEqual(result["metrics"]["within_lead_time_products"], 1)
        self.assertIn("not a demand forecast", row["evidence"])

    def test_no_default_lead_time_risk_threshold(self):
        stock = pd.DataFrame([{
            "product_id": "P-1", "quantity_on_hand": 2,
            "snapshot_date": "2026-06-10",
        }])
        usage = pd.DataFrame([
            {"product_id": "P-1", "usage_date": "2026-06-01", "quantity_used": 1},
            {"product_id": "P-1", "usage_date": "2026-06-02", "quantity_used": 1},
        ])
        result = analyse_stockout_risk(stock, usage)
        self.assertEqual(result["metrics"]["evaluated_products"], 1)
        self.assertEqual(result["metrics"]["within_lead_time_products"], 0)
        self.assertEqual(result["metrics"]["missing_lead_time"], 1)

    def test_missing_dates_or_identifiers_are_inconclusive(self):
        stock = pd.DataFrame([{"product_id": "P-1", "quantity_on_hand": 5}])
        usage = pd.DataFrame([{"product_id": "P-1", "quantity_used": 2}])
        result = analyse_stockout_risk(stock, usage)
        self.assertEqual(result["metrics"]["evaluated_products"], 0)
        self.assertIn("snapshot date, usage quantity and usage date", result["summary"])

    def test_incompatible_units_are_withheld(self):
        stock = pd.DataFrame([{
            "product_id": "P-1", "quantity_on_hand": 20,
            "snapshot_date": "2026-06-10", "unit": "cartons",
        }])
        usage = pd.DataFrame([{
            "product_id": "P-1", "usage_date": "2026-06-01",
            "quantity_used": 2, "unit": "pieces",
        }])
        result = analyse_stockout_risk(stock, usage)
        self.assertEqual(result["metrics"]["unit_mismatches"], 1)
        self.assertEqual(result["metrics"]["evaluated_products"], 0)

    def test_conflicting_stock_snapshots_are_withheld(self):
        stock = pd.DataFrame([
            {"product_id": "P-1", "quantity_on_hand": 20, "snapshot_date": "2026-06-10"},
            {"product_id": "P-1", "quantity_on_hand": 10, "snapshot_date": "2026-06-10"},
        ])
        usage = pd.DataFrame([
            {"product_id": "P-1", "usage_date": "2026-06-01", "quantity_used": 2},
        ])
        result = analyse_stockout_risk(stock, usage)
        self.assertEqual(result["metrics"]["ambiguous_stock_records"], 1)
        self.assertEqual(result["metrics"]["evaluated_products"], 0)


if __name__ == "__main__":
    unittest.main()
