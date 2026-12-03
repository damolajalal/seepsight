"""Regression tests for commodity and issue-specific temporal data-pack exports."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from seepsight import engine


class TemporalPackTests(unittest.TestCase):
    def test_data_pack_exports_monthly_commodity_and_all_issue_metrics(self):
        ledger = pd.DataFrame([
            {
                "po_id": "PO-1", "supplier": "Supplier A", "product": "Rice",
                "po_month": "2026-01", "po_date": pd.Timestamp("2025-12-01"),
                "promised_date": pd.Timestamp("2026-01-05"),
                "received_date": pd.Timestamp("2026-01-15"),
                "ordered_qty": 100.0, "received_qty": 80.0, "invoice_qty": 100.0,
                "po_unit_price": 8.0, "invoice_unit_price": 10.0,
                "invoice_overprice_exposure": 200.0, "days_late": 10.0,
                "approval_days": 8.0, "po_total": 800.0,
            },
            {
                "po_id": "PO-2", "supplier": "Supplier B", "product": "Maize",
                "po_month": "2026-01", "po_date": pd.Timestamp("2025-12-02"),
                "promised_date": pd.Timestamp("2026-01-05"),
                "received_date": pd.Timestamp("2026-01-05"),
                "ordered_qty": 100.0, "received_qty": 100.0, "invoice_qty": 100.0,
                "po_unit_price": 8.0, "invoice_unit_price": 8.0,
                "invoice_overprice_exposure": 0.0, "days_late": 0.0,
                "approval_days": 2.0, "po_total": 800.0,
            },
        ])
        findings = pd.DataFrame([{
            "finding_id": "F-1", "finding_type": "Short delivery",
            "entity": "Supplier A", "severity": "High", "affected_orders": 1,
            "leakage": 200.0, "orders_held": 0.0, "first_seen": pd.Timestamp("2026-01-15"),
            "last_seen": pd.Timestamp("2026-01-15"), "po_id": "PO-1",
            "evidence": "Ordered 100, received 80",
        }])
        result = {
            "config": {
                "currency": "NGN", "late_days": 0, "approval_limit_days": 5,
                "price_tolerance": 0, "min_pattern": 1, "decline_days": 2,
                "decline_window": 3,
            },
            "ledger": ledger,
            "findings": findings,
            "trace_all": pd.DataFrame(),
            "risk": None,
            "quality": {
                "rows_in_file": 2, "rows_used": 2, "dropped": {},
                "warnings": [], "detectors": {},
            },
            "mapping": {},
        }
        with tempfile.TemporaryDirectory() as folder:
            engine.build_data_pack(result, "Temporal Test Co", out_dir=folder, zip_it=False)
            commodity = pd.read_csv(Path(folder) / "commodity_month.csv")
            monthly = pd.read_csv(Path(folder) / "monthly_trend.csv")
            supplier_month = pd.read_csv(Path(folder) / "supplier_month.csv")

        rice = commodity[commodity["product"] == "Rice"].iloc[0]
        self.assertEqual(float(rice["short_units"]), 20.0)
        self.assertEqual(int(rice["orders_with_shortage"]), 1)
        self.assertEqual(int(rice["price_variance_orders"]), 1)
        self.assertEqual(int(rice["slow_approval_orders"]), 1)
        for frame in (monthly, supplier_month):
            self.assertIn("shortfall_rate", frame.columns)
            self.assertIn("price_variance_exposure", frame.columns)
            self.assertIn("approval_delay_rate", frame.columns)
            self.assertIn("potential_exposure", frame.columns)


if __name__ == "__main__":
    unittest.main()
