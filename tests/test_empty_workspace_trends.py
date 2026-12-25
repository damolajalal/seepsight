"""Regression coverage for empty-but-valid procurement analysis workspaces."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from seepsight import engine


class EmptyWorkspaceTrendTests(unittest.TestCase):
    def test_empty_ledger_writes_readable_trend_csv_schemas(self):
        findings = pd.DataFrame(columns=[
            "finding_id", "entity", "finding_type", "affected_orders",
            "leakage", "orders_held",
        ])
        ledger = pd.DataFrame(columns=[
            "po_id", "supplier", "po_month", "ordered_qty",
            "received_qty", "po_total",
        ])
        result = {
            "config": dict(engine.DEFAULT_CONFIG),
            "ledger": ledger,
            "findings": findings,
            "quality": {
                "rows_in_file": 3,
                "rows_used": 0,
                "dropped": {"rows_without_order_number": 3},
                "warnings": ["No rows had a usable purchase-order number."],
                "detectors": {},
            },
            "mapping": {},
            "trace_all": pd.DataFrame(),
            "risk": None,
        }

        with tempfile.TemporaryDirectory() as folder:
            engine.build_data_pack(
                result, "Empty supplier dataset", out_dir=folder, zip_it=False
            )
            monthly = pd.read_csv(Path(folder) / "monthly_trend.csv")
            supplier_month = pd.read_csv(Path(folder) / "supplier_month.csv")
            commodity_month = pd.read_csv(Path(folder) / "commodity_month.csv")

        self.assertTrue(monthly.empty)
        self.assertEqual(
            list(monthly.columns),
            [
                "po_month", "orders", "spend", "avg_days_late",
                "late_rate", "late_orders", "delivery_observed_orders", "fill_rate",
                "avg_approval_days", "short_units", "orders_with_shortage",
                "eligible_receipt_orders", "shortfall_rate", "short_delivery_exposure", "price_variance_orders",
                "price_variance_exposure", "slow_approval_orders",
                "approval_delay_rate", "potential_exposure",
            ],
        )
        self.assertTrue(supplier_month.empty)
        self.assertEqual(
            list(supplier_month.columns),
            [
                "supplier", "po_month", "orders", "spend",
                "source_po_ids", "delivery_evidence_po_ids", "fill_rate_evidence_po_ids",
                "receipt_evidence_po_ids", "receipt_observed_orders",
                "avg_days_late", "late_rate", "late_orders", "delivery_observed_orders",
                "fill_rate", "avg_approval_days", "short_units", "orders_with_shortage",
                "eligible_receipt_orders", "shortfall_rate", "short_delivery_exposure", "price_variance_orders", "price_variance_exposure",
                "slow_approval_orders", "approval_delay_rate", "potential_exposure",
            ],
        )
        self.assertTrue(commodity_month.empty)
        self.assertEqual(
            list(commodity_month.columns),
            [
                "product", "po_month", "branch", "unit_of_measure", "orders", "spend", "ordered_qty",
                "received_qty", "avg_po_unit_price", "price_observations",
                "short_units", "orders_with_shortage",
                "late_orders", "late_rate", "fill_rate", "shortfall_rate",
                "avg_days_late", "short_delivery_exposure",
                "price_variance_orders", "price_variance_exposure",
                "slow_approval_orders", "approval_delay_rate", "potential_exposure",
            ],
        )


    def test_commodity_month_metrics_are_written_from_validated_orders(self):
        findings = pd.DataFrame(columns=[
            "finding_id", "entity", "finding_type", "affected_orders",
            "leakage", "orders_held",
        ])
        ledger = pd.DataFrame([{
            "po_id": "PO-COM-001",
            "supplier": "Supplier A",
            "product": "Rice",
            "po_month": "2026-01",
            "po_total": 1000.0,
            "ordered_qty": 10.0,
            "received_qty": 8.0,
            "invoice_qty": 6.0,
            "po_unit_price": 100.0,
            "invoice_unit_price": 110.0,
            "invoice_overprice_exposure": 100.0,
            "promised_date": pd.Timestamp("2026-01-05"),
            "received_date": pd.Timestamp("2026-01-08"),
            "days_late": 3.0,
            "approval_days": 1.0,
        }])
        result = {
            "config": dict(engine.DEFAULT_CONFIG),
            "ledger": ledger,
            "findings": findings,
            "quality": {"rows_in_file": 1, "rows_used": 1, "dropped": {}, "warnings": [], "detectors": {}},
            "mapping": {},
            "trace_all": pd.DataFrame(),
            "risk": None,
        }

        with tempfile.TemporaryDirectory() as folder:
            engine.build_data_pack(result, "Commodity test", out_dir=folder, zip_it=False)
            commodity = pd.read_csv(Path(folder) / "commodity_month.csv")
            monthly = pd.read_csv(Path(folder) / "monthly_trend.csv")
            supplier_month = pd.read_csv(Path(folder) / "supplier_month.csv")

        self.assertEqual(len(commodity), 1)
        self.assertEqual(commodity.iloc[0]["product"], "Rice")
        self.assertEqual(int(commodity.iloc[0]["orders"]), 1)
        self.assertEqual(float(commodity.iloc[0]["short_units"]), 2.0)
        self.assertEqual(int(commodity.iloc[0]["late_orders"]), 1)
        self.assertEqual(int(commodity.iloc[0]["price_variance_orders"]), 1)
        self.assertEqual(float(commodity.iloc[0]["short_delivery_exposure"]), 220.0)
        self.assertEqual(float(commodity.iloc[0]["potential_exposure"]), 220.0)

        self.assertEqual(float(monthly.iloc[0]["short_delivery_exposure"]), 220.0)
        self.assertEqual(float(supplier_month.iloc[0]["short_delivery_exposure"]), 220.0)


    def test_shortfall_exposure_requires_due_confirmed_receipt_and_falls_back_to_po_price(self):
        today = pd.Timestamp.now().normalize()
        findings = pd.DataFrame(columns=[
            "finding_id", "entity", "finding_type", "affected_orders",
            "leakage", "orders_held",
        ])
        ledger = pd.DataFrame([
            {
                "po_id": "PO-ELIGIBLE",
                "supplier": "Supplier A",
                "product": "Rice",
                "po_month": "2026-01",
                "po_total": 1000.0,
                "ordered_qty": 10.0,
                "received_qty": 8.0,
                "po_unit_price": 100.0,
                "promised_date": today - pd.Timedelta(days=10),
                "received_date": today - pd.Timedelta(days=2),
                "days_late": 2.0,
                "approval_days": 1.0,
            },
            {
                "po_id": "PO-NOT-DUE",
                "supplier": "Supplier A",
                "product": "Rice",
                "po_month": "2026-01",
                "po_total": 1000.0,
                "ordered_qty": 10.0,
                "received_qty": 0.0,
                "po_unit_price": 100.0,
                "promised_date": today + pd.Timedelta(days=10),
                "received_date": pd.NaT,
                "days_late": 0.0,
                "approval_days": 1.0,
            },
            {
                "po_id": "PO-UNCONFIRMED",
                "supplier": "Supplier A",
                "product": "Rice",
                "po_month": "2026-01",
                "po_total": 1000.0,
                "ordered_qty": 10.0,
                "received_qty": float("nan"),
                "po_unit_price": 100.0,
                "promised_date": today - pd.Timedelta(days=10),
                "received_date": pd.NaT,
                "days_late": float("nan"),
                "approval_days": 1.0,
            },
        ])
        result = {
            "config": dict(engine.DEFAULT_CONFIG),
            "ledger": ledger,
            "findings": findings,
            "quality": {"rows_in_file": 3, "rows_used": 3, "dropped": {}, "warnings": [], "detectors": {}},
            "mapping": {},
            "trace_all": pd.DataFrame(),
            "risk": None,
        }

        with tempfile.TemporaryDirectory() as folder:
            engine.build_data_pack(result, "Receipt eligibility test", out_dir=folder, zip_it=False)
            monthly = pd.read_csv(Path(folder) / "monthly_trend.csv")
            supplier_month = pd.read_csv(Path(folder) / "supplier_month.csv")
            commodity = pd.read_csv(Path(folder) / "commodity_month.csv")

        # Only the overdue, receipt-confirmed PO contributes: 2 units x PO price 100.
        self.assertEqual(float(monthly.iloc[0]["short_units"]), 2.0)
        self.assertEqual(float(monthly.iloc[0]["short_delivery_exposure"]), 200.0)
        self.assertEqual(int(monthly.iloc[0]["delivery_observed_orders"]), 2)
        self.assertEqual(int(monthly.iloc[0]["eligible_receipt_orders"]), 1)
        self.assertEqual(int(supplier_month.iloc[0]["delivery_observed_orders"]), 2)
        self.assertEqual(int(supplier_month.iloc[0]["eligible_receipt_orders"]), 1)
        self.assertEqual(float(supplier_month.iloc[0]["short_delivery_exposure"]), 200.0)
        self.assertEqual(float(commodity.iloc[0]["short_units"]), 2.0)
        self.assertEqual(float(commodity.iloc[0]["short_delivery_exposure"]), 200.0)


if __name__ == "__main__":
    unittest.main()
