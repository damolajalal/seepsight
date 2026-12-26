import unittest

import pandas as pd

from seepsight.demand_forecasting import forecast_demand, format_demand_forecast


class DemandForecastingTests(unittest.TestCase):
    def test_projects_from_three_consecutive_months(self):
        usage = pd.DataFrame([
            {"product_id": "P-1", "usage_date": "2026-01-05", "quantity_used": 30, "unit": "pcs"},
            {"product_id": "P-1", "usage_date": "2026-02-05", "quantity_used": 60, "unit": "pcs"},
            {"product_id": "P-1", "usage_date": "2026-03-05", "quantity_used": 90, "unit": "pcs"},
        ])
        result = forecast_demand(usage, periods=2)
        self.assertEqual(result["metrics"]["products_forecast"], 1)
        self.assertEqual(len(result["table"]), 2)
        self.assertEqual(result["table"].iloc[0]["forecast_period"], "2026-04")
        self.assertEqual(result["table"].iloc[0]["forecast_quantity"], 60)
        self.assertIn("not commitments", format_demand_forecast(result))

    def test_gaps_in_monthly_history_are_not_filled(self):
        usage = pd.DataFrame([
            {"product_id": "P-1", "usage_date": "2026-01-05", "quantity_used": 30},
            {"product_id": "P-1", "usage_date": "2026-03-05", "quantity_used": 90},
            {"product_id": "P-1", "usage_date": "2026-04-05", "quantity_used": 90},
        ])
        result = forecast_demand(usage)
        self.assertEqual(result["metrics"]["products_forecast"], 0)
        self.assertEqual(result["metrics"]["insufficient_history"], 1)

    def test_conflicting_units_are_withheld(self):
        usage = pd.DataFrame([
            {"product_id": "P-1", "usage_date": "2026-01-05", "quantity_used": 30, "unit": "pcs"},
            {"product_id": "P-1", "usage_date": "2026-02-05", "quantity_used": 60, "unit": "cartons"},
            {"product_id": "P-1", "usage_date": "2026-03-05", "quantity_used": 90, "unit": "pcs"},
        ])
        result = forecast_demand(usage)
        self.assertEqual(result["metrics"]["ambiguous_products"], 1)
        self.assertEqual(result["metrics"]["products_forecast"], 0)

    def test_invalid_quantities_are_excluded(self):
        usage = pd.DataFrame([
            {"product_id": "P-1", "usage_date": "2026-01-05", "quantity_used": 30},
            {"product_id": "P-1", "usage_date": "2026-02-05", "quantity_used": -2},
            {"product_id": "P-1", "usage_date": "2026-03-05", "quantity_used": 90},
            {"product_id": "P-1", "usage_date": "2026-04-05", "quantity_used": 90},
            {"product_id": "P-1", "usage_date": "2026-05-05", "quantity_used": 90},
        ])
        result = forecast_demand(usage)
        self.assertEqual(result["metrics"]["invalid_usage"], 1)
        self.assertEqual(result["metrics"]["products_forecast"], 1)

    def test_rejects_unbounded_or_invalid_horizon(self):
        usage = pd.DataFrame([{"product_id": "P-1", "usage_date": "2026-01-01", "quantity_used": 1}])
        result = forecast_demand(usage, periods=12)
        self.assertIn("1 to 6 months", result["summary"])


if __name__ == "__main__":
    unittest.main()
