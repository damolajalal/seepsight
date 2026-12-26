"""Tests for evidence-grounded temporal procurement analytics."""
import unittest

import pandas as pd

from seepsight.temporal_analytics import aggregate_time_granularity, answer_question


class TemporalAnalyticsTests(unittest.TestCase):
    def test_time_granularity_separates_monthly_and_yearly_axes(self):
        source = pd.DataFrame([
            {"po_month": "2022-01", "spend": 100, "orders": 2},
            {"po_month": "2022-02", "spend": 200, "orders": 3},
            {"po_month": "2023-01", "spend": 300, "orders": 4},
        ])
        monthly = aggregate_time_granularity(source, "Monthly")
        yearly = aggregate_time_granularity(source, "Yearly")
        self.assertEqual(monthly["po_month"].tolist(), ["2022-01", "2022-02", "2023-01"])
        self.assertEqual(yearly["po_month"].tolist(), ["2022", "2023"])
        self.assertEqual(yearly["spend"].tolist(), [300.0, 300.0])
        self.assertEqual(yearly["orders"].tolist(), [5.0, 4.0])

    def test_monthly_and_yearly_labels_remain_separate_and_chronological_with_bad_dates(self):
        source = pd.DataFrame([
            {"po_month": "2026-12", "spend": 120},
            {"po_month": "not-a-date", "spend": 999},
            {"po_month": "2025-11", "spend": 50},
            {"po_month": "2026-02", "spend": 20},
        ])
        monthly = aggregate_time_granularity(source, "Monthly")
        yearly = aggregate_time_granularity(source, "Yearly")
        self.assertEqual(monthly["po_month"].tolist(), ["2025-11", "2026-02", "2026-12"])
        self.assertEqual(yearly["po_month"].tolist(), ["2025", "2026"])
        self.assertEqual(yearly["spend"].tolist(), [50.0, 140.0])

    def test_unsupported_time_granularity_is_rejected(self):
        with self.assertRaises(ValueError):
            aggregate_time_granularity(pd.DataFrame([{"po_month": "2026-01", "spend": 10}]), "Quarterly")

    def test_yearly_time_granularity_preserves_supplier_and_weighted_average(self):
        source = pd.DataFrame([
            {"supplier": "A", "po_month": "2022-01", "orders": 2, "avg_days_late": 5.0,
             "ordered_qty": 10, "avg_po_unit_price": 100.0, "spend": 1000},
            {"supplier": "A", "po_month": "2022-02", "orders": 8, "avg_days_late": 10.0,
             "ordered_qty": 30, "avg_po_unit_price": 200.0, "spend": 6000},
            {"supplier": "B", "po_month": "2022-02", "orders": 1, "avg_days_late": 3.0,
             "ordered_qty": 5, "avg_po_unit_price": 50.0, "spend": 250},
        ])
        yearly = aggregate_time_granularity(source, "Yearly")
        supplier_a = yearly[yearly["supplier"] == "A"].iloc[0]
        self.assertEqual(supplier_a["po_month"], "2022")
        self.assertEqual(supplier_a["orders"], 10.0)
        self.assertAlmostEqual(supplier_a["avg_days_late"], 9.0)
        self.assertAlmostEqual(supplier_a["avg_po_unit_price"], 175.0)
        self.assertEqual(set(yearly["supplier"]), {"A", "B"})

    def test_supplier_shortfall_identifies_worst_month(self):
        workspace = {
            "supplier_month": pd.DataFrame([
                {"supplier": "SUP-026", "po_month": "2026-01", "orders": 10, "fill_rate": 0.98, "late_rate": 0.10},
                {"supplier": "SUP-026", "po_month": "2026-02", "orders": 12, "fill_rate": 0.80, "late_rate": 0.15},
                {"supplier": "SUP-026", "po_month": "2026-03", "orders": 8, "fill_rate": 0.70, "late_rate": 0.05},
            ])
        }
        result = answer_question(workspace, "When does SUP-026 fail to supply most?")
        self.assertIn("2026-03", result["answer"])
        self.assertIn("SUP-026", result["answer"])
        self.assertIsNotNone(result["table"])

    def test_plain_supplier_failure_question_uses_short_delivery_metrics(self):
        workspace = {
            "supplier_month": pd.DataFrame([
                {"supplier": "Supplier A", "po_month": "2026-01", "orders": 10, "shortfall_rate": 0.40, "late_rate": 0.10},
                {"supplier": "Supplier B", "po_month": "2026-01", "orders": 10, "shortfall_rate": 0.10, "late_rate": 0.30},
            ])
        }
        result = answer_question(workspace, "Which supplier fails most often?")
        self.assertIn("Supplier A", result["answer"])
        self.assertIn("shortfall rate", result["answer"])

    def test_supplier_failure_ranking_aggregates_historical_months(self):
        workspace = {
            "supplier_month": pd.DataFrame([
                {"supplier": "Supplier A", "po_month": "2026-01", "orders": 10, "fill_rate": 0.70},
                {"supplier": "Supplier A", "po_month": "2026-02", "orders": 10, "fill_rate": 0.75},
                {"supplier": "Supplier B", "po_month": "2026-01", "orders": 10, "fill_rate": 0.95},
                {"supplier": "Supplier B", "po_month": "2026-02", "orders": 10, "fill_rate": 0.90},
            ])
        }
        result = answer_question(workspace, "Which suppliers fail to supply most?")
        self.assertIn("Supplier A", result["answer"])
        self.assertIsNotNone(result["table"])

    def test_short_delivery_questions_distinguish_order_count_units_and_exposure(self):
        rows = pd.DataFrame([
            {"supplier": "Supplier A", "po_month": "2026-01", "orders": 10,
             "short_units": 120, "orders_with_shortage": 6, "shortfall_rate": 0.60,
             "short_delivery_exposure": 24000},
            {"supplier": "Supplier B", "po_month": "2026-01", "orders": 10,
             "short_units": 50, "orders_with_shortage": 3, "shortfall_rate": 0.30,
             "short_delivery_exposure": 10000},
        ])
        count = answer_question({"supplier_month": rows}, "Which supplier has most short deliveries?")
        units = answer_question({"supplier_month": rows}, "How many units were short for Supplier A?")
        exposure = answer_question({"supplier_month": rows}, "Which supplier has the highest short delivery exposure?")
        self.assertIn("Supplier A", count["answer"])
        self.assertIn("6", count["answer"])
        self.assertIn("120.00", units["answer"])
        self.assertIn("NGN 24,000.00", exposure["answer"])

    def test_supplier_issue_counts_cover_late_invoice_and_approval_problems(self):
        rows = pd.DataFrame([
            {"supplier": "Supplier A", "po_month": "2026-01", "orders": 10,
             "late_orders": 7, "price_variance_orders": 4, "slow_approval_orders": 5},
            {"supplier": "Supplier B", "po_month": "2026-01", "orders": 10,
             "late_orders": 2, "price_variance_orders": 1, "slow_approval_orders": 1},
        ])
        late = answer_question({"supplier_month": rows}, "Which supplier has most late deliveries?")
        price = answer_question({"supplier_month": rows}, "Which supplier has most invoice price discrepancies?")
        approvals = answer_question({"supplier_month": rows}, "Which supplier has most slow approvals?")
        self.assertIn("Supplier A", late["answer"])
        self.assertIn("7", late["answer"])
        self.assertIn("Supplier A", price["answer"])
        self.assertIn("4", price["answer"])
        self.assertIn("Supplier A", approvals["answer"])
        self.assertIn("5", approvals["answer"])

    def test_supplier_deterioration_compares_early_and_recent_windows(self):
        rows = []
        for month in range(1, 7):
            rows.append({
                "supplier": "Supplier A", "po_month": f"2026-{month:02d}",
                "orders": 10, "late_rate": 0.05 if month <= 3 else 0.30,
            })
            rows.append({
                "supplier": "Supplier B", "po_month": f"2026-{month:02d}",
                "orders": 10, "late_rate": 0.10,
            })
        result = answer_question(
            {"supplier_month": pd.DataFrame(rows)},
            "Which supplier's delivery performance is deteriorating?"
        )
        self.assertIn("Supplier A", result["answer"])
        self.assertIn("percentage points", result["answer"])
        self.assertIn("2026-04 to 2026-06", result["answer"])

    def test_cross_signal_supplier_deterioration_reports_quality_and_compliance(self):
        rows = []
        for month in range(1, 7):
            rows.append({
                "supplier": "Supplier A", "po_month": f"2026-{month:02d}", "orders": 10,
                "late_rate": 0.05 if month <= 3 else 0.10,
                "defect_rate": 0.02 if month <= 3 else 0.12,
                "non_compliance_rate": 0.01 if month <= 3 else 0.08,
            })
            rows.append({
                "supplier": "Supplier B", "po_month": f"2026-{month:02d}", "orders": 10,
                "late_rate": 0.08, "defect_rate": 0.03, "non_compliance_rate": 0.02,
            })
        result = answer_question(
            {"supplier_month": pd.DataFrame(rows)},
            "Which suppliers are deteriorating?"
        )
        self.assertIn("Supplier A", result["answer"])
        self.assertIn("Defect rate", result["table"]["Performance measure"].values)
        self.assertIn("Compliance-failure rate", result["table"]["Performance measure"].values)
        self.assertIn("Worsened", result["table"]["Direction"].values)
        self.assertNotIn("risk score", result["answer"].lower())

    def test_supplier_deterioration_requires_six_months_per_measure(self):
        rows = [
            {"supplier": "Supplier A", "po_month": f"2026-{month:02d}",
             "orders": 10, "late_rate": 0.10}
            for month in range(1, 5)
        ]
        result = answer_question(
            {"supplier_month": pd.DataFrame(rows)},
            "Which suppliers are deteriorating?"
        )
        self.assertIn("at least six dated monthly observations", result["answer"])

    def test_missing_supplier_month_history_is_not_replaced_by_company_totals(self):
        result = answer_question(
            {"monthly": pd.DataFrame([{"po_month": "2026-01", "orders": 10, "late_rate": 0.5}])},
            "When do suppliers fail to deliver most?"
        )
        self.assertIn("Supplier-month history is not available", result["answer"])

    def test_missing_supplier_metrics_are_not_treated_as_zero_risk(self):
        result = answer_question(
            {"supplier_month": pd.DataFrame([
                {"supplier": "Supplier A", "po_month": "2026-01", "orders": 10,
                 "fill_rate": float("nan"), "late_rate": float("nan")}
            ])},
            "When does Supplier A fail to supply most?"
        )
        self.assertIn("Missing metrics are not treated as zero", result["answer"])

    def test_supplier_concentration_uses_supplier_level_spend_and_reports_shares(self):
        workspace = {"supplier_month": pd.DataFrame([
            {"supplier": "Supplier A", "po_month": "2026-01", "spend": 700},
            {"supplier": "Supplier B", "po_month": "2026-01", "spend": 200},
            {"supplier": "Supplier C", "po_month": "2026-01", "spend": 100},
        ])}
        result = answer_question(workspace, "How concentrated is our supplier spend?")
        self.assertIn("70.0%", result["answer"])
        self.assertIn("100.0%", result["answer"])
        self.assertIn("5,400", result["answer"])
        self.assertEqual(result["table"].iloc[0]["Supplier"], "Supplier A")

    def test_supplier_concentration_does_not_infer_spend_from_order_counts(self):
        workspace = {"supplier_month": pd.DataFrame([
            {"supplier": "Supplier A", "po_month": "2026-01", "orders": 100},
            {"supplier": "Supplier B", "po_month": "2026-01", "orders": 1},
        ])}
        result = answer_question(workspace, "Are we dependent on one supplier?")
        self.assertIn("Supplier-level spend history is required", result["answer"])
        self.assertIsNone(result["table"])

    def test_commodity_risk_uses_late_and_unfilled_quantity_signals(self):
        workspace = {
            "commodity_month": pd.DataFrame([
                {"product": "Rice", "po_month": "2026-01", "orders": 20, "late_rate": 0.20,
                 "fill_rate": 0.90, "short_units": 50, "potential_exposure": 10000},
                {"product": "Maize", "po_month": "2026-01", "orders": 12, "late_rate": 0.05,
                 "fill_rate": 0.60, "short_units": 90, "potential_exposure": 25000},
            ])
        }
        result = answer_question(workspace, "Which commodity is most risky?", currency="NGN")
        self.assertIn("Maize", result["answer"])
        self.assertIn("90.00", result["answer"])
        self.assertIn("NGN 25,000.00", result["answer"])
        self.assertIsNotNone(result["table"])

    def test_seasonal_pattern_requires_multiple_years(self):
        rows = []
        for year in (2024, 2025):
            for month in range(1, 13):
                rows.append({
                    "po_month": f"{year}-{month:02d}",
                    "orders": 20,
                    "late_rate": 0.25 if month == 4 else 0.05,
                    "fill_rate": 0.95,
                })
        supplier_rows = [
            {"supplier": "Supplier A", "po_month": f"{year}-{month:02d}",
             "orders": 20, "late_rate": 0.30 if month == 7 else 0.02, "fill_rate": 0.95}
            for year in (2024, 2025) for month in range(1, 13)
        ]
        result = answer_question(
            {"monthly": pd.DataFrame(rows), "supplier_month": pd.DataFrame(supplier_rows)},
            "Is there a seasonal pattern in supplier delivery failures?"
        )
        self.assertIn("July", result["answer"])
        self.assertIn("Supplier A", result["answer"])
        self.assertIn("recurring", result["answer"].lower())

    def test_supplier_seasonality_uses_supplier_month_history_not_company_totals(self):
        monthly = pd.DataFrame([
            {"po_month": f"{year}-{month:02d}", "orders": 100,
             "late_rate": 0.30 if month == 4 else 0.01}
            for year in (2024, 2025) for month in range(1, 13)
        ])
        supplier_month = pd.DataFrame([
            {"supplier": "Supplier A", "po_month": f"{year}-{month:02d}",
             "orders": 10, "late_rate": 0.35 if month == 7 else 0.01}
            for year in (2024, 2025) for month in range(1, 13)
        ])
        result = answer_question(
            {"monthly": monthly, "supplier_month": supplier_month},
            "Is there a seasonal pattern in Supplier A late deliveries?"
        )
        self.assertIn("July", result["answer"])
        self.assertIn("Supplier A", result["answer"])

    def test_unknown_named_supplier_does_not_fall_back_to_company_seasonality(self):
        monthly = pd.DataFrame([
            {"po_month": f"{year}-{month:02d}", "orders": 100, "late_rate": 0.50}
            for year in (2025, 2026) for month in range(1, 13)
        ])
        supplier_month = pd.DataFrame([
            {"supplier": "Supplier B", "po_month": f"{year}-{month:02d}",
             "orders": 10, "late_rate": 0.40}
            for year in (2025, 2026) for month in range(1, 13)
        ])
        result = answer_question(
            {"monthly": monthly, "supplier_month": supplier_month},
            "Is there a seasonal pattern in Supplier A late deliveries?"
        )
        self.assertIn("No supplier-month history was found for Supplier A", result["answer"])

    def test_missing_supplier_seasonal_history_does_not_use_company_months(self):
        result = answer_question(
            {"monthly": pd.DataFrame([
                {"po_month": "2025-04", "orders": 100, "late_rate": 0.50},
                {"po_month": "2026-04", "orders": 100, "late_rate": 0.50},
            ])},
            "Is there a seasonal pattern in Supplier A late deliveries?"
        )
        self.assertIn("Supplier-month history is not available", result["answer"])

    def test_company_period_question_uses_company_monthly_totals(self):
        monthly = pd.DataFrame([
            {"po_month": "2026-04", "orders": 100, "late_rate": 0.30},
            {"po_month": "2026-07", "orders": 100, "late_rate": 0.10},
        ])
        supplier_month = pd.DataFrame([
            {"supplier": "Supplier A", "po_month": "2026-04", "orders": 10, "late_rate": 0.05},
            {"supplier": "Supplier A", "po_month": "2026-07", "orders": 10, "late_rate": 0.80},
        ])
        result = answer_question(
            {"monthly": monthly, "supplier_month": supplier_month},
            "Which month has the most late deliveries?"
        )
        self.assertIn("2026-04", result["answer"])

    def test_commodity_seasonality_is_calculated_by_product_and_calendar_month(self):
        rows = []
        for year in (2024, 2025):
            for month in range(1, 13):
                rows.append({
                    "product": "Rice", "po_month": f"{year}-{month:02d}",
                    "orders": 20, "late_rate": 0.30 if month == 4 else 0.02,
                    "fill_rate": 0.90 if month == 4 else 0.98,
                })
                rows.append({
                    "product": "Maize", "po_month": f"{year}-{month:02d}",
                    "orders": 20, "late_rate": 0.05, "fill_rate": 0.97,
                })
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "Which commodity has a recurring seasonal delivery risk?"
        )
        self.assertIn("Rice", result["answer"])
        self.assertIn("April", result["answer"])
        self.assertIn("recurring pattern", result["answer"])

    def test_one_year_peak_is_not_misrepresented_as_seasonality(self):
        result = answer_question(
            {"monthly": pd.DataFrame([
                {"po_month": f"2026-{month:02d}", "orders": 10,
                 "late_rate": 0.30 if month == 7 else 0.02, "fill_rate": 0.98}
                for month in range(1, 13)
            ])},
            "Which season has the most late deliveries?"
        )
        self.assertIn("July", result["answer"])
        self.assertIn("not enough evidence", result["answer"])

    def test_missing_commodity_history_is_reported_honestly(self):
        result = answer_question({}, "Which commodity is most risky?")
        self.assertIn("Commodity-level history is not available", result["answer"])


    def test_seasonality_requires_two_observations_of_the_peak_calendar_month(self):
        rows = []
        # The dataset spans two years, but July has a peak in only one year.
        for year in (2024, 2025):
            for month in range(1, 13):
                rows.append({
                    "po_month": f"{year}-{month:02d}",
                    "orders": 10,
                    "late_rate": 0.50 if (year, month) == (2025, 7) else 0.02,
                })
        result = answer_question(
            {"monthly": pd.DataFrame(rows)},
            "Is there a seasonal pattern in late deliveries?"
        )
        self.assertIn("July", result["answer"])
        self.assertIn("only 1 year", result["answer"])
        self.assertIn("not enough evidence", result["answer"])

    def test_supplier_seasonal_rate_is_order_weighted_across_years(self):
        rows = []
        for year in (2024, 2025):
            for month in range(1, 13):
                orders = 100 if month == 7 and year == 2024 else 10
                late_rate = 0.10 if month == 7 and year == 2024 else (
                    0.50 if month == 7 and year == 2025 else 0.02
                )
                rows.append({
                    "supplier": "Supplier A",                    "po_month": f"{year}-{month:02d}",
                    "orders": orders,
                    "late_rate": late_rate,
                })
        result = answer_question(
            {"supplier_month": pd.DataFrame(rows)},
            "Is there a seasonal pattern in Supplier A late deliveries?"
        )
        self.assertIn("July", result["answer"])
        self.assertIn("Supplier A", result["answer"])
        self.assertIn("recurring", result["answer"].lower())

    def test_supplier_seasonality_excludes_a_year_with_tied_monthly_peaks(self):
        rows = [
            {"supplier": "Supplier A", "po_month": f"{year}-{month:02d}", "orders": 10,
             "late_rate": 0.50 if (year, month) == (2025, 7) else 0.02}
            for year in (2024, 2025) for month in range(1, 13)
        ]
        result = answer_question(
            {"supplier_month": pd.DataFrame(rows)},
            "Is there a seasonal pattern in Supplier A late deliveries?"
        )
        self.assertIn("July", result["answer"])
        self.assertIn("only 1 year", result["answer"])
        self.assertIn("not evidence of a recurring", result["answer"])

    def test_commodity_seasonality_keeps_same_product_categories_separate(self):
        rows = []
        for year in (2024, 2025):
            for month in range(1, 13):
                rows.append({
                    "product": "Rice", "category": "Grains",
                    "po_month": f"{year}-{month:02d}", "orders": 10,
                    "late_rate": 0.50 if month == 4 else 0.02, "fill_rate": 0.98,
                })
                rows.append({
                    "product": "Rice", "category": "Processed",
                    "po_month": f"{year}-{month:02d}", "orders": 10,
                    "late_rate": 0.40 if month == 9 else 0.01, "fill_rate": 0.99,
                })
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "Which commodity has a recurring seasonal delivery risk?"
        )
        table = result["table"]
        self.assertEqual(set(table["Category"]), {"Grains", "Processed"})
        metric_col = "Combined Delivery-Risk Signal (Higher Of Late Rate Or Unfilled Quantity Rate)"
        top_months = {
            category: int(group.sort_values(metric_col, ascending=False).iloc[0]["Calendar month"])
            for category, group in table.groupby("Category")
        }
        self.assertEqual(top_months, {"Grains": 4, "Processed": 9})
        self.assertIn("April", result["answer"])

    def test_commodity_seasonality_excludes_a_year_with_tied_monthly_peaks(self):
        rows = [
            {"product": "Rice", "po_month": f"{year}-{month:02d}", "orders": 10,
             "late_rate": 0.50 if (year, month) == (2025, 7) else 0.02,
             "fill_rate": 0.98}
            for year in (2024, 2025) for month in range(1, 13)
        ]
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "Which commodity has a recurring seasonal delivery risk?"
        )
        self.assertIn("Rice", result["answer"])
        self.assertIn("July", result["answer"])
        self.assertIn("only 1 year", result["answer"])
        self.assertIn("not evidence of a recurring", result["answer"])


    def test_named_commodity_cheapest_month_uses_quantity_weighted_purchase_prices(self):
        rows = []
        for year in (2024, 2025):
            for month in range(1, 13):
                rows.append({
                    "product": "Maize", "po_month": f"{year}-{month:02d}",
                    "unit_of_measure": "kg", "orders": 10, "ordered_qty": 100,
                    "avg_po_unit_price": 100 if month == 8 else 200,
                    "price_observations": 10,
                })
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "When is maize cheapest?", currency="NGN"
        )
        self.assertIn("August", result["answer"])
        self.assertIn("recurring", result["answer"].lower())
        self.assertIn("NGN 100.00", result["answer"])
        self.assertEqual(result["table"].iloc[0]["Unit of measure"], "kg")

    def test_buying_time_intelligence_does_not_call_one_year_low_a_recurring_window(self):
        rows = [
            {"product": "Rice", "po_month": f"2025-{month:02d}",
             "unit_of_measure": "tonne", "currency": "NGN",
             "orders": 5, "ordered_qty": 20,
             "avg_po_unit_price": 250 if month == 8 else 400}
            for month in range(1, 13)
        ]
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "When is the best time to buy rice?", currency="NGN"
        )
        self.assertIn("August", result["answer"])
        self.assertIn("only 1 year", result["answer"])
        self.assertIn("not evidence of a recurring seasonal buying window", result["answer"])
        self.assertEqual(result["table"].iloc[0]["Currency"], "NGN")
        self.assertEqual(result["table"].iloc[0]["Unit of measure"], "tonne")

    def test_commodity_seasonal_high_price_uses_purchase_price_not_invoice_variance(self):
        rows = []
        for year in (2024, 2025):
            for month in range(1, 13):
                rows.append({
                    "product": "Rice", "po_month": f"{year}-{month:02d}",
                    "unit_of_measure": "tonne", "orders": 5, "ordered_qty": 20,
                    "avg_po_unit_price": 500 if month == 7 else 300,
                    "price_observations": 5,
                })
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "Which commodity has the highest seasonal purchase price?", currency="NGN"
        )
        self.assertIn("July", result["answer"])
        self.assertIn("NGN 500.00", result["answer"])
        self.assertIn("tonne", result["answer"])

    def test_commodity_price_question_reports_missing_purchase_price_history(self):
        result = answer_question(
            {"commodity_month": pd.DataFrame([
                {"product": "Maize", "po_month": "2025-08", "orders": 10,
                 "ordered_qty": 100, "spend": 20000}
            ])},
            "When is maize cheapest?"
        )
        self.assertIn("purchase-price history is incomplete", result["answer"])

    def test_commodity_price_question_does_not_treat_mixed_units_as_comparable(self):
        result = answer_question(
            {"commodity_month": pd.DataFrame([
                {"product": "Maize", "po_month": "2025-08", "orders": 10,
                 "ordered_qty": 100, "avg_po_unit_price": 200, "unit_of_measure": "Mixed units"}
            ])},
            "When is maize cheapest?"
        )
        self.assertIn("mixed units of measure", result["answer"])



    def test_commodity_purchase_price_trend_compares_like_for_like_months(self):
        rows = pd.DataFrame([
            {"product": "Maize", "po_month": "2025-01", "unit_of_measure": "kg",
             "ordered_qty": 10, "avg_po_unit_price": 100, "orders": 2},
            {"product": "Maize", "po_month": "2025-02", "unit_of_measure": "kg",
             "ordered_qty": 20, "avg_po_unit_price": 120, "orders": 3},
        ])
        result = answer_question(
            {"commodity_month": rows},
            "Show maize purchase price trend over time",
            currency="NGN",
        )
        self.assertIn("increased", result["answer"])
        self.assertIn("NGN 100.00", result["answer"])
        self.assertIn("NGN 120.00", result["answer"])
        self.assertIn("+20.0%", result["answer"])
        self.assertEqual(result["table"].iloc[0]["Unit of measure"], "kg")

    def test_price_volatility_requires_three_distinct_observed_months(self):
        rows = pd.DataFrame([
            {"product": "Rice", "category": "Grains", "po_month": "2025-01",
             "unit_of_measure": "tonne", "currency": "NGN", "ordered_qty": 10,
             "avg_po_unit_price": 100},
            {"product": "Rice", "category": "Grains", "po_month": "2025-03",
             "unit_of_measure": "tonne", "currency": "NGN", "ordered_qty": 10,
             "avg_po_unit_price": 130},
        ])
        result = answer_question(
            {"commodity_month": rows}, "Show rice price volatility", currency="NGN"
        )
        self.assertIn("at least three distinct observed months", result["answer"])
        self.assertEqual(result["table"].iloc[0]["Volatility assessment"],
                         "Insufficient: need at least 3 observed months")
        self.assertTrue(pd.isna(result["table"].iloc[0]["Monthly price-change volatility (%)"]))

    def test_price_volatility_is_separate_by_category_unit_and_currency(self):
        rows = []
        for product, category, unit, currency, prices in (
            ("Rice", "Grains", "tonne", "NGN", [100, 120, 90]),
            ("Rice", "Grains", "tonne", "USD", [1, 1.2, 0.9]),
            ("Rice", "Seeds", "kg", "NGN", [5, 6, 4]),
        ):
            for month, price in zip(("2025-01", "2025-02", "2025-04"), prices):
                rows.append({
                    "product": product, "category": category, "unit_of_measure": unit,
                    "currency": currency, "po_month": month, "ordered_qty": 10,
                    "avg_po_unit_price": price,
                })
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "Show rice price volatility and trend", currency="NGN"
        )
        table = result["table"]
        self.assertEqual(len(table), 3)
        self.assertEqual(set(table["Currency"]), {"NGN", "USD"})
        self.assertEqual(set(table["Category"]), {"Grains", "Seeds"})
        self.assertTrue(table["Volatility assessment"].eq("Assessable").all())
        self.assertTrue(table["Monthly price-change volatility (%)"].notna().all())

    def test_commodity_price_trend_requires_two_dated_observations(self):
        result = answer_question(
            {"commodity_month": pd.DataFrame([{
                "product": "Rice", "po_month": "2025-01", "unit_of_measure": "tonne",
                "ordered_qty": 10, "avg_po_unit_price": 500, "orders": 1,
            }])},
            "Show rice purchase price trend",
            currency="NGN",
        )
        self.assertIn("At least two dated purchase-price observations", result["answer"])

    def test_regional_commodity_price_comparison_uses_latest_common_month(self):
        rows = pd.DataFrame([
            {"product": "Maize", "po_month": "2025-01", "region": "North", "currency": "NGN", "unit_of_measure": "kg", "ordered_qty": 100, "avg_po_unit_price": 200},
            {"product": "Maize", "po_month": "2025-01", "region": "South", "currency": "NGN", "unit_of_measure": "kg", "ordered_qty": 50, "avg_po_unit_price": 150},
            {"product": "Maize", "po_month": "2025-02", "region": "North", "currency": "NGN", "unit_of_measure": "kg", "ordered_qty": 100, "avg_po_unit_price": 180},
            {"product": "Maize", "po_month": "2025-02", "region": "South", "currency": "NGN", "unit_of_measure": "kg", "ordered_qty": 100, "avg_po_unit_price": 170},
            {"product": "Maize", "po_month": "2025-03", "region": "North", "currency": "NGN", "unit_of_measure": "kg", "ordered_qty": 100, "avg_po_unit_price": 160},
        ])
        result = answer_question({"commodity_month": rows}, "Which region has cheapest maize?", currency="NGN")
        self.assertIn("South", result["answer"])
        self.assertIn("2025-02", result["answer"])
        self.assertEqual(set(result["table"]["Region"]), {"North", "South"})
        self.assertEqual(result["table"]["Comparison month"].unique().tolist(), ["2025-02"])

    def test_regional_commodity_comparison_requires_location_data(self):
        rows = pd.DataFrame([
            {"product": "Rice", "po_month": "2025-01", "unit_of_measure": "kg", "ordered_qty": 10, "avg_po_unit_price": 100},
        ])
        result = answer_question({"commodity_month": rows}, "Compare rice prices by region")
        self.assertIn("does not contain a recognised", result["answer"])

    def test_regional_commodity_comparison_never_mixes_currencies_or_units(self):
        rows = pd.DataFrame([
            {"product": "Rice", "po_month": "2025-01", "region": "North", "currency": "NGN", "unit_of_measure": "kg", "ordered_qty": 10, "avg_po_unit_price": 100},
            {"product": "Rice", "po_month": "2025-01", "region": "South", "currency": "USD", "unit_of_measure": "kg", "ordered_qty": 10, "avg_po_unit_price": 2},
            {"product": "Rice", "po_month": "2025-01", "region": "East", "currency": "NGN", "unit_of_measure": "tonne", "ordered_qty": 10, "avg_po_unit_price": 100000},
        ])
        result = answer_question({"commodity_month": rows}, "Compare rice prices regionally")
        self.assertIn("not at least two regions", result["answer"])

if __name__ == "__main__":
    unittest.main()


class MarketBenchmarkAnalyticsTests(unittest.TestCase):
    def _workspace(self, market_rows):
        return {
            "cur": "NGN",
            "commodity_month": pd.DataFrame([
                {"product": "Maize", "po_month": "2026-11", "avg_po_unit_price": 120000,
                 "ordered_qty": 10, "unit_of_measure": "tonne", "currency": "NGN", "branch": "Kano"},
            ]),
            "supplemental_tables": {"market_prices": pd.DataFrame(market_rows)},
        }

    def test_market_benchmark_compares_only_same_month_unit_currency_and_region(self):
        market_rows = [
            {"product": "Maize", "market_price_date": "2026-11-10", "market_price": 100000,
             "unit_of_measure": "tonne", "currency": "NGN", "market_region": "Kano",
             "market_source": "State Market Bulletin", "market_source_url": "https://example.org/maize-nov"},
            {"product": "Maize", "market_price_date": "2026-11-12", "market_price": 999,
             "unit_of_measure": "kg", "currency": "NGN", "market_region": "Kano",
             "market_source": "Other source"},
            {"product": "Maize", "market_price_date": "2026-11-12", "market_price": 80000,
             "unit_of_measure": "tonne", "currency": "USD", "market_region": "Kano",
             "market_source": "FX source"},
            {"product": "Maize", "market_price_date": "2026-11-12", "market_price": 110000,
             "unit_of_measure": "tonne", "currency": "NGN", "market_region": "Lagos",
             "market_source": "Lagos bulletin"},
        ]
        result = answer_question(self._workspace(market_rows), "Compare maize market price benchmark")
        self.assertIn("above the supplied external market reference", result["answer"])
        self.assertEqual(len(result["table"]), 1)
        self.assertEqual(result["table"].iloc[0]["External market reference price"], 100000)
        self.assertEqual(result["table"].iloc[0]["Market sources"], "State Market Bulletin")
        self.assertEqual(result["table"].iloc[0]["Market source references"], "https://example.org/maize-nov")
        self.assertEqual(result["table"].iloc[0]["Latest market observation"], "2026-11-10")

    def test_market_benchmark_uses_latest_common_month_per_product(self):
        workspace = self._workspace([
            {"product": "Maize", "market_price_date": "2026-11-10", "market_price": 100000,
             "unit_of_measure": "tonne", "currency": "NGN", "market_region": "Kano",
             "market_source": "Market bulletin"},
            {"product": "Rice", "market_price_date": "2026-10-10", "market_price": 80000,
             "unit_of_measure": "tonne", "currency": "NGN", "market_region": "Kano",
             "market_source": "Market bulletin"},
        ])
        workspace["commodity_month"] = pd.DataFrame([
            {"product": "Maize", "po_month": "2026-11", "avg_po_unit_price": 120000,
             "ordered_qty": 10, "unit_of_measure": "tonne", "currency": "NGN", "branch": "Kano"},
            {"product": "Rice", "po_month": "2026-10", "avg_po_unit_price": 90000,
             "ordered_qty": 10, "unit_of_measure": "tonne", "currency": "NGN", "branch": "Kano"},
        ])
        result = answer_question(workspace, "Compare market price benchmark")
        months = dict(zip(result["table"]["Product"], result["table"]["Comparison month"]))
        self.assertEqual(months, {"maize": "2026-11", "rice": "2026-10"})

    def test_market_benchmark_refuses_unmatched_currency_or_region(self):
        market_rows = [{
            "product": "Maize", "market_price_date": "2026-11-10", "market_price": 100000,
            "unit_of_measure": "tonne", "currency": "USD", "market_region": "Kano",
            "market_source": "Market bulletin",
        }]
        result = answer_question(self._workspace(market_rows), "Compare maize market price benchmark")
        self.assertIn("No comparable company and external market observations", result["answer"])
        self.assertIsNone(result["table"])

    def test_market_benchmark_does_not_match_missing_region_as_wildcard(self):
        market_rows = [{
            "product": "Maize", "market_price_date": "2026-11-10",
            "market_price": 100000, "unit_of_measure": "tonne",
            "currency": "NGN", "market_region": "Kano",
            "market_source": "Market bulletin",
        }]
        workspace = self._workspace(market_rows)
        workspace["commodity_month"].loc[0, "branch"] = None
        result = answer_question(workspace, "Compare maize market price benchmark")
        self.assertIn("No comparable company and external market observations", result["answer"])
        self.assertIsNone(result["table"])

    def test_market_benchmark_does_not_match_missing_quality_as_wildcard(self):
        market_rows = [{
            "product": "Maize", "market_price_date": "2026-11-10",
            "market_price": 100000, "unit_of_measure": "tonne",
            "currency": "NGN", "market_region": "Kano",
            "market_source": "Market bulletin", "quality_grade": "Grade A",
        }]
        workspace = self._workspace(market_rows)
        workspace["commodity_month"]["quality_grade"] = None
        result = answer_question(workspace, "Compare maize market price benchmark")
        self.assertIn("No comparable company and external market observations", result["answer"])
        self.assertIsNone(result["table"])

    def test_market_benchmark_requires_quality_match_when_market_has_quality_grades(self):
        market_rows = [{
            "product": "Maize", "market_price_date": "2026-11-10", "market_price": 100000,
            "unit_of_measure": "tonne", "currency": "NGN", "market_source": "Market bulletin",
            "quality_grade": "Grade A",
        }]
        result = answer_question(self._workspace(market_rows), "Compare maize market price benchmark")
        self.assertIn("quality grades", result["answer"])
        self.assertIsNone(result["table"])

    def test_market_benchmark_is_not_invented_without_market_dataset(self):
        result = answer_question(
            {"commodity_month": pd.DataFrame([
                {"product": "Maize", "po_month": "2026-11", "avg_po_unit_price": 120000,
                 "ordered_qty": 10, "unit_of_measure": "tonne", "currency": "NGN"}
            ])},
            "Compare maize market price benchmark",
        )
        self.assertIn("External market-price comparison is not available", result["answer"])

class CommodityCurrencyIsolationTests(unittest.TestCase):
    def test_price_trend_keeps_currencies_separate_for_same_product_and_unit(self):
        rows = pd.DataFrame([
            {"product": "Maize", "po_month": "2025-01", "unit_of_measure": "kg",
             "currency": "NGN", "ordered_qty": 10, "avg_po_unit_price": 100},
            {"product": "Maize", "po_month": "2025-02", "unit_of_measure": "kg",
             "currency": "NGN", "ordered_qty": 10, "avg_po_unit_price": 200},
            {"product": "Maize", "po_month": "2025-01", "unit_of_measure": "kg",
             "currency": "USD", "ordered_qty": 10, "avg_po_unit_price": 1},
            {"product": "Maize", "po_month": "2025-02", "unit_of_measure": "kg",
             "currency": "USD", "ordered_qty": 10, "avg_po_unit_price": 1.2},
        ])
        result = answer_question(
            {"commodity_month": rows},
            "Show maize purchase price trend over time",
            currency="NGN",
        )
        self.assertEqual(set(result["table"]["Currency"]), {"NGN", "USD"})
        self.assertEqual(len(result["table"]), 2)
        self.assertIn("NGN", result["answer"])

    def test_seasonal_price_history_keeps_currencies_separate(self):
        rows = []
        for year in (2024, 2025):
            for month in range(1, 13):
                rows.append({
                    "product": "Maize", "po_month": f"{year}-{month:02d}",
                    "unit_of_measure": "kg", "currency": "NGN",
                    "ordered_qty": 10, "avg_po_unit_price": 100 if month == 8 else 200,
                })
                rows.append({
                    "product": "Maize", "po_month": f"{year}-{month:02d}",
                    "unit_of_measure": "kg", "currency": "USD",
                    "ordered_qty": 10, "avg_po_unit_price": 0.5 if month == 9 else 1.0,
                })
        result = answer_question(
            {"commodity_month": pd.DataFrame(rows)},
            "When is maize cheapest?",
            currency="NGN",
        )
        self.assertEqual(set(result["table"]["Currency"]), {"NGN", "USD"})
        self.assertLessEqual(len(result["table"]), 15)
        ngn = result["table"][result["table"]["Currency"] == "NGN"].sort_values("Average purchase price").iloc[0]
        usd = result["table"][result["table"]["Currency"] == "USD"].sort_values("Average purchase price").iloc[0]
        self.assertEqual(int(ngn["Calendar month"]), 8)
        self.assertEqual(int(usd["Calendar month"]), 9)
