import unittest

import pandas as pd

from seepsight.goals_intelligence import (
    derive_latest_recorded_price, derive_workspace_metrics, evaluate_goal,
)


class GoalsIntelligenceTests(unittest.TestCase):
    def test_spend_and_on_time_metrics_use_recorded_supplier_month_values(self):
        workspace = {"supplier_month": pd.DataFrame([
            {"spend": 1000, "orders": 10, "late_orders": 2, "delivery_observed_orders": 5},
            {"spend": 500, "orders": 10, "late_orders": 1, "delivery_observed_orders": 3},
        ])}
        metrics = derive_workspace_metrics(workspace)
        self.assertEqual(metrics["total_spend"]["value"], 1500)
        self.assertAlmostEqual(metrics["on_time_delivery_rate"]["value"], 62.5)

    def test_payment_discrepancy_count_uses_known_control_types(self):
        workspace = {"findings": pd.DataFrame({"finding_type": [
            "Duplicate invoice", "Duplicate invoice", "Unusual order quantity",
        ]})}
        metrics = derive_workspace_metrics(workspace)
        self.assertEqual(metrics["payment_discrepancies"]["value"], 2)

    def test_inventory_goal_requires_stock_and_reorder_level(self):
        workspace = {"supplemental_tables": {"inventory": pd.DataFrame([
            {"stock_on_hand": 2, "reorder_level": 5},
            {"stock_on_hand": 8, "reorder_level": 5},
            {"stock_on_hand": None, "reorder_level": 5},
        ])}}
        metrics = derive_workspace_metrics(workspace)
        self.assertEqual(metrics["items_at_reorder_point"]["value"], 1)

    def test_inventory_goal_uses_same_calculated_reorder_point_as_planner(self):
        workspace = {"inventory": pd.DataFrame([
            {
                "product_id": "ITEM-1", "stock_on_hand": 10,
                "average_daily_usage": 2, "lead_time_days": 5,
                "safety_stock": 3, "unit_of_measure": "bag",
            },
            {
                "product_id": "ITEM-2", "stock_on_hand": 40,
                "average_daily_usage": 2, "lead_time_days": 5,
                "safety_stock": 3, "unit_of_measure": "bag",
            },
        ])}
        metrics = derive_workspace_metrics(workspace)
        self.assertTrue(metrics["items_at_reorder_point"]["available"])
        self.assertEqual(metrics["items_at_reorder_point"]["value"], 1)
        self.assertIn("Reorder Planner rules", metrics["items_at_reorder_point"]["evidence"])

    def test_supplier_short_delivery_and_price_variance_metrics_are_available(self):
        workspace = {"supplier_month": pd.DataFrame([
            {"supplier": "A", "po_month": "2026-01", "orders": 10,
             "late_orders": 2, "delivery_observed_orders": 8,
             "orders_with_shortage": 3, "eligible_receipt_orders": 6,
             "price_variance_orders": 4},
            {"supplier": "B", "po_month": "2026-01", "orders": 20,
             "late_orders": 1, "delivery_observed_orders": 15,
             "orders_with_shortage": 2, "eligible_receipt_orders": 4,
             "price_variance_orders": 1},
        ])}
        metrics = derive_workspace_metrics(workspace)
        self.assertAlmostEqual(metrics["short_delivery_rate"]["value"], (5 / 10) * 100)
        self.assertEqual(metrics["supplier_price_variance_orders"]["value"], 5)
        self.assertTrue(metrics["short_delivery_rate"]["available"])
        self.assertTrue(metrics["supplier_price_variance_orders"]["available"])

    def test_latest_recorded_price_uses_exact_item_unit_currency_and_source(self):
        history = [
            {"item": "Maize", "unit": "bag", "currency": "NGN",
             "source_type": "purchase_order", "price": "12000",
             "observed_on": "2026-01-01"},
            {"item": "Maize", "unit": "bag", "currency": "NGN",
             "source_type": "purchase_order", "price": "12500",
             "observed_on": "2026-02-01"},
            {"item": "Maize", "unit": "tonne", "currency": "NGN",
             "source_type": "purchase_order", "price": "200000",
             "observed_on": "2026-03-01"},
            {"item": "Maize", "unit": "bag", "currency": "USD",
             "source_type": "purchase_order", "price": "15",
             "observed_on": "2026-04-01"},
            {"item": "Maize", "unit": "bag", "currency": "NGN",
             "source_type": "market_reference", "price": "13000",
             "observed_on": "2026-05-01"},
        ]
        result = derive_latest_recorded_price(
            history, "maize", "bag", "NGN", "purchase_order"
        )
        self.assertEqual(result["value"], 12500)
        self.assertEqual(result["observed_on"], "2026-02-01")

    def test_latest_recorded_price_stays_unavailable_without_exact_context(self):
        result = derive_latest_recorded_price(
            [{"item": "Maize", "unit": "tonne", "currency": "NGN",
              "source_type": "purchase_order", "price": "200000",
              "observed_on": "2026-03-01"}],
            "Maize", "bag", "NGN", "purchase_order",
        )
        self.assertFalse(result["available"])
        self.assertIsNone(result["value"])

    def test_delivery_metrics_remain_unavailable_without_observed_denominators(self):
        metrics = derive_workspace_metrics({
            "supplier_month": pd.DataFrame([{
                "orders": 100, "late_orders": 0, "orders_with_shortage": 0,
            }])
        })
        self.assertFalse(metrics["on_time_delivery_rate"]["available"])
        self.assertFalse(metrics["short_delivery_rate"]["available"])
        self.assertIsNone(metrics["on_time_delivery_rate"]["value"])
        self.assertIsNone(metrics["short_delivery_rate"]["value"])

    def test_missing_source_data_remains_unavailable(self):
        metrics = derive_workspace_metrics({})
        self.assertFalse(metrics["total_spend"]["available"])
        self.assertIsNone(metrics["total_spend"]["value"])

    def test_lower_is_better_progress_and_gap(self):
        result = evaluate_goal(
            {"metric": "total_spend", "baseline": 1000, "target": 900}, 950
        )
        self.assertEqual(result["progress_percent"], 50)
        self.assertEqual(result["gap"], 50)
        self.assertFalse(result["achieved"])

    def test_higher_is_better_and_achieved(self):
        result = evaluate_goal(
            {"metric": "on_time_delivery_rate", "baseline": 80, "target": 90}, 92
        )
        self.assertEqual(result["progress_percent"], 100)
        self.assertEqual(result["raw_progress_percent"], 120)
        self.assertTrue(result["achieved"])

    def test_invalid_target_direction_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "lower than the baseline"):
            evaluate_goal(
                {"metric": "total_spend", "baseline": 100, "target": 110}, 90
            )

    def test_goal_supplier_metrics_match_supplier_scorecard_totals(self):
        from seepsight.supplier_intelligence import build_supplier_scorecard

        supplier_month = pd.DataFrame([
            {
                "supplier": "Supplier A", "po_month": "2026-01",
                "orders": 10, "delivery_observed_orders": 8,
                "orders_with_shortage": 2, "eligible_receipt_orders": 4,
                "price_variance_orders": 3,
            },
            {
                "supplier": "Supplier A", "po_month": "2026-02",
                "orders": 20, "delivery_observed_orders": 18,
                "orders_with_shortage": 4, "eligible_receipt_orders": 10,
                "price_variance_orders": 5,
            },
            {
                "supplier": "Supplier B", "po_month": "2026-01",
                "orders": 5, "delivery_observed_orders": 5,
                "orders_with_shortage": 1, "eligible_receipt_orders": 2,
                "price_variance_orders": 2,
            },
        ])
        metrics = derive_workspace_metrics({"supplier_month": supplier_month})
        scorecards = build_supplier_scorecard(supplier_month)

        total_orders = sum(row["total_orders"] for row in scorecards)
        total_shortages = sum(row["total_orders_with_shortage"] for row in scorecards)
        total_price_variance = sum(row["total_price_variance_orders"] for row in scorecards)

        self.assertAlmostEqual(
            metrics["short_delivery_rate"]["value"],
            total_shortages / sum(row["total_eligible_receipt_orders"] for row in scorecards) * 100,
        )
        self.assertEqual(
            metrics["supplier_price_variance_orders"]["value"],
            total_price_variance,
        )


if __name__ == "__main__":
    unittest.main()
