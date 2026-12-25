import pandas as pd
from unittest import TestCase

from seepsight.supplier_intelligence import (
    build_supplier_scorecard,
    delivery_coverage_labels,
    source_order_ids,
)


class SupplierIntelligenceTests(TestCase):
    def test_supplier_scorecard_sums_totals_and_labels_latest_month_metrics(self):
        source = pd.DataFrame([
            {
                "supplier": "Supplier A", "po_month": "2026-01", "orders": 10,
                "spend": 1000, "late_orders": 2, "delivery_observed_orders": 10, "late_rate": 0.2,
                "fill_rate": 0.9, "potential_exposure": 50,
            },
            {
                "supplier": "Supplier A", "po_month": "2026-02", "orders": 20,
                "spend": 2400, "late_orders": 1, "delivery_observed_orders": 20, "late_rate": 0.05,
                "fill_rate": 0.98, "potential_exposure": 25,
            },
        ])

        result = build_supplier_scorecard(source)[0]
        assert result["total_orders"] == 30
        assert result["total_spend"] == 3400
        assert result["total_late_orders"] == 3
        assert result["total_potential_exposure"] == 75
        assert result["latest_month"] == "2026-02"
        assert result["latest_month_metrics"]["late_rate"] == 0.05
        assert result["latest_month_metrics"]["fill_rate"] == 0.98
        assert result["metric_coverage"]["late_rate"] == 2


    def test_supplier_scorecard_does_not_turn_missing_performance_into_zero(self):
        source = pd.DataFrame([
            {"supplier": "Supplier B", "po_month": "2026-01", "orders": 4, "late_orders": 0},
            {"supplier": "Supplier B", "po_month": "2026-02", "orders": 5, "late_orders": 0},
        ])

        result = build_supplier_scorecard(source)[0]
        assert result["latest_month_metrics"]["late_rate"] is None
        assert result["latest_month_metrics"]["fill_rate"] is None
        assert result["metric_coverage"]["late_rate"] == 0
        assert result["total_orders"] == 9
        assert result["total_late_orders"] is None


    def test_no_delivery_observations_do_not_become_zero_late_orders(self):
        source = pd.DataFrame([{
            "supplier": "Northstar Supplies",
            "po_month": "2026-01",
            "orders": 12,
            "late_orders": 0,
            "delivery_observed_orders": 0,
            "late_rate": float("nan"),
            "eligible_receipt_orders": 0,
            "short_units": 0,
            "orders_with_shortage": 0,
            "short_delivery_exposure": 0,
        }])
        scorecard = build_supplier_scorecard(source)[0]
        assert scorecard["total_late_orders"] is None
        assert scorecard["total_short_units"] is None
        assert scorecard["total_orders_with_shortage"] is None
        assert scorecard["total_short_delivery_exposure"] is None


    def test_observed_delivery_with_zero_late_orders_remains_a_valid_zero(self):
        source = pd.DataFrame([{
            "supplier": "Northstar Supplies",
            "po_month": "2026-01",
            "orders": 12,
            "late_orders": 0,
            "delivery_observed_orders": 12,
            "late_rate": 0.0,
        }])
        scorecard = build_supplier_scorecard(source)[0]
        assert scorecard["total_late_orders"] == 0.0


    def test_supplier_scorecard_ignores_blank_supplier_and_month_labels(self):
        source = pd.DataFrame([
            {"supplier": " ", "po_month": "2026-01", "orders": 3},
            {"supplier": "Supplier C", "po_month": None, "orders": 2},
            {"supplier": "Supplier C", "po_month": "2026-03", "orders": 7},
        ])

        results = build_supplier_scorecard(source)
        assert len(results) == 1
        assert results[0]["supplier"] == "Supplier C"
        assert results[0]["total_orders"] == 7


    def test_supplier_scorecard_rejects_missing_grouping_columns(self):
        with TestCase().assertRaisesRegex(ValueError, "(?i)supplier monthly data is missing"):
            build_supplier_scorecard(pd.DataFrame({"orders": [1]}))

    def test_partial_delivery_coverage_sums_only_observed_months(self):
        source = pd.DataFrame([
            {
                "supplier": "Supplier D", "po_month": "2026-01", "orders": 10,
                "late_orders": 2, "delivery_observed_orders": 10, "late_rate": 0.2,
            },
            {
                "supplier": "Supplier D", "po_month": "2026-02", "orders": 8,
                "late_orders": 0, "delivery_observed_orders": 0, "late_rate": None,
            },
        ])

        result = build_supplier_scorecard(source)[0]
        assert result["total_orders"] == 18
        assert result["total_delivery_observed_orders"] == 10
        assert result["total_late_orders"] == 2
        assert result["latest_month_metrics"]["late_rate"] is None
        assert result["metric_coverage"]["late_rate"] == 1


    def test_positive_late_count_without_delivery_coverage_is_not_reported_as_verified(self):
        source = pd.DataFrame([{
            "supplier": "Supplier E", "po_month": "2026-01", "orders": 5,
            "late_orders": 3,
        }])

        result = build_supplier_scorecard(source)[0]
        assert result["total_late_orders"] is None
        assert result["total_delivery_observed_orders"] is None



    def test_source_order_ids_returns_only_real_unique_identifiers(self):
        source = pd.DataFrame(
            {"po_id": ["PO-2", "PO-1", "PO-2", None, " ", "null"], "late": [True, False, True, True, True, True]}
        )

        assert source_order_ids(source) == ["PO-1", "PO-2"]
        assert source_order_ids(source, source["late"]) == ["PO-2"]


    def test_source_order_ids_does_not_invent_identifiers_when_column_is_missing(self):
        source = pd.DataFrame({"supplier": ["Supplier A"], "orders": [1]})

        assert source_order_ids(source) == []


    def test_delivery_coverage_distinguishes_no_evidence_from_good_performance(self):
        no_evidence = delivery_coverage_labels(12, 0, 0)
        assert "Not assessable" in no_evidence["coverage"]
        assert "Not assessable" in no_evidence["assessment"]

        observed_no_late = delivery_coverage_labels(12, 12, 0)
        assert "all represented orders" in observed_no_late["coverage"]
        assert "No late deliveries observed" in observed_no_late["assessment"]


    def test_delivery_coverage_reports_partial_evidence_and_recorded_lateness(self):
        result = delivery_coverage_labels(12, 5, 2)
        assert "Partial evidence (5 of 12 orders)" == result["coverage"]
        assert "2 late delivery" in result["assessment"]


    def test_delivery_coverage_does_not_claim_complete_when_counts_conflict(self):
        result = delivery_coverage_labels(5, 7, 1)
        assert "exceeds order count" in result["coverage"]
