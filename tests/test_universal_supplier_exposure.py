import tempfile
import unittest
from pathlib import Path

import pandas as pd

from seepsight import engine


class UniversalSupplierExposureTests(unittest.TestCase):
    def test_mapping_confidence_never_exceeds_one_hundred_percent(self):
        frame = pd.DataFrame([{
            "Order Number": "PO-001",
            "Supplier Name": "Northstar Supplies",
            "Order Date": "2026-01-01",
            "Quantity": 10,
            "Unit Price": 100,
            "Invoice Quantity": 10,
            "Invoice Unit Price": 100,
        }])
        candidates = engine.mapping_candidates(frame)
        self.assertTrue(candidates)
        for options in candidates.values():
            for option in options:
                self.assertGreaterEqual(option["confidence"], 0.0)
                self.assertLessEqual(option["confidence"], 1.0)
                self.assertLessEqual(option["name_score"], 1.0)
                self.assertLessEqual(option["content_fit"], 1.0)
        mapping, _, _ = engine.suggest_mapping(frame)
        for match in mapping.values():
            self.assertLessEqual(match["confidence"], 1.0)

    def test_supplier_id_is_not_confused_with_supplier_display_name(self):
        frame = pd.DataFrame([{
            "Supplier ID": "SUP-001",
            "Supplier Name": "Northstar Supplies Ltd",
        }])

        mapping, _, _ = engine.suggest_mapping(
            frame, fields=["supplier", "supplier_id"]
        )

        self.assertEqual(mapping["supplier"]["column"], "Supplier Name")
        self.assertEqual(mapping["supplier_id"]["column"], "Supplier ID")

    def test_wide_orders_keep_inline_invoice_and_receipt_fields_with_supplier_master(self):
        orders = pd.DataFrame([{
            "Order Number": "PO-001",
            "Supplier ID": "SUP-001",
            "Order Date": "2026-01-10",
            "Quantity Ordered": 10,
            "PO Unit Price": 100,
            "Quantity Received": 8,
            "Invoice Quantity": 10,
            "Invoice Unit Price": 120,
            "Promised Date": "2026-01-12",
            "Received Date": "2026-01-14",
        }])
        suppliers = pd.DataFrame([{
            "Supplier ID": "SUP-001",
            "Supplier Name": "Northstar Supplies Ltd",
            "Supplier Status": "Approved",
        }])

        result = engine.onboard_tables(
            {"orders": orders, "suppliers": suppliers},
            verbose=False,
            with_ml=False,
        )

        mapping = result["mapping"]
        self.assertEqual(mapping["supplier_id"]["column"], "Supplier ID")
        self.assertEqual(mapping["invoice_qty"]["column"], "Invoice Quantity")
        self.assertEqual(mapping["invoice_unit_price"]["column"], "Invoice Unit Price")
        self.assertIn("received_qty", mapping, f"received quantity mapping missing; keys={list(mapping)}; mapping={mapping}; order_fields={engine.TABLE_FIELDS['orders']}")
        self.assertEqual(mapping["received_qty"]["column"], "Quantity Received")

        ledger = result["ledger"]
        self.assertEqual(ledger.loc[0, "supplier"], "Northstar Supplies Ltd")
        self.assertEqual(float(ledger.loc[0, "invoice_qty"]), 10.0)
        self.assertEqual(float(ledger.loc[0, "received_qty"]), 8.0)

        findings = result["findings"]
        price_findings = findings[findings["finding_type"] == "Invoice price above PO price"]
        self.assertEqual(len(price_findings), 1)
        self.assertAlmostEqual(float(price_findings.iloc[0]["leakage"]), 200.0)

        linkage = result["dataset_quality"]["orders"]["supplier_master_linkage"]
        self.assertEqual(linkage["supplier_names_filled"], 1)
        self.assertEqual(linkage["status"], "linked")

    def test_defective_goods_records_purchase_value_separately_from_exposure(self):
        ledger = pd.DataFrame([{
            "po_id": "PO-DEF-1", "supplier": "Northstar Supplies Ltd",
            "po_date": pd.Timestamp("2026-01-10"), "po_status": "Delivered",
            "ordered_qty": 100, "defective_units": 10, "po_unit_price": 5000,
            "po_total": 500000,
        }])
        findings = engine.detect(ledger)
        defect = findings[findings["finding_type"] == "Defective goods"].iloc[0]
        self.assertEqual(float(defect["leakage"]), 0.0)
        self.assertEqual(float(defect["value_for_review"]), 50000.0)
        evidence = engine.build_evidence(ledger, findings, {**engine.DEFAULT_CONFIG})
        defect_evidence = evidence[evidence["finding_id"] == defect["finding_id"]]
        self.assertEqual(float(defect_evidence["exposure"].sum()), 0.0)
        self.assertEqual(float(defect_evidence["value_for_review"].sum()), 50000.0)
        self.assertIn("not confirmed loss", defect_evidence.iloc[0]["exposure_basis"])

    def test_defective_goods_value_is_not_estimated_for_invalid_quantity_or_missing_price(self):
        ledger = pd.DataFrame([
            {"po_id": "PO-DEF-2", "supplier": "A", "po_status": "Delivered",
             "ordered_qty": 10, "defective_units": 12, "po_unit_price": 500},
            {"po_id": "PO-DEF-3", "supplier": "B", "po_status": "Delivered",
             "ordered_qty": 10, "defective_units": 2, "po_unit_price": float("nan")},
        ])
        findings = engine.detect(ledger)
        defects = findings[findings["finding_type"] == "Defective goods"]
        self.assertEqual(len(defects), 1)
        self.assertEqual(float(defects.iloc[0]["value_for_review"]), 0.0)

    def test_supplier_master_can_supply_missing_order_supplier_name(self):
        orders = pd.DataFrame([{
            "po_id": "PO-002",
            "supplier_id": "SUP-002",
            "po_date": "2026-02-01",
            "ordered_qty": 4,
            "po_unit_price": 250,
        }])
        suppliers = pd.DataFrame([{
            "supplier_id": "SUP-002",
            "supplier": "Cedar Industrial Ltd",
        }])

        result = engine.onboard_tables(
            {"orders": orders, "suppliers": suppliers},
            verbose=False,
            with_ml=False,
        )

        self.assertFalse(result.get("stopped"))
        self.assertEqual(result["ledger"].loc[0, "supplier"], "Cedar Industrial Ltd")
        self.assertEqual(result["dataset_quality"]["orders"]["supplier_master_linkage"]["supplier_names_filled"], 1)

    def test_payment_overage_is_reported_as_calculated_exposure_and_attributed_to_supplier(self):
        orders = pd.DataFrame([{
            "po_id": "PO-003",
            "supplier_id": "SUP-003",
            "supplier": "Maple Trading Ltd",
            "po_date": "2026-03-01",
            "ordered_qty": 2,
            "po_unit_price": 100,
        }])
        suppliers = pd.DataFrame([{
            "supplier_id": "SUP-003",
            "supplier": "Maple Trading Ltd",
            "supplier_status": "Approved",
        }])
        invoices = pd.DataFrame([{
            "invoice_id": "INV-003",
            "supplier_id": "SUP-003",
            "invoice_amount": 100,
            "currency": "NGN",
        }])
        payments = pd.DataFrame([{
            "payment_id": "PAY-003",
            "invoice_id": "INV-003",
            "supplier_id": "SUP-003",
            "payment_amount": 150,
            "payment_status": "Paid",
            "currency": "NGN",
        }])

        result = engine.onboard_tables(
            {
                "orders": orders,
                "suppliers": suppliers,
                "invoices": invoices,
                "payments": payments,
            },
            verbose=False,
            with_ml=False,
        )

        overages = result["findings"][
            result["findings"]["finding_type"] == "Payments exceed invoice amount"
        ]
        self.assertEqual(len(overages), 1)
        self.assertEqual(overages.iloc[0]["entity"], "Maple Trading Ltd")
        self.assertAlmostEqual(float(overages.iloc[0]["leakage"]), 50.0)

        with tempfile.TemporaryDirectory() as folder:
            engine.build_data_pack(
                result, "Test Company", out_dir=folder, zip_it=False
            )
            exposure = pd.read_csv(Path(folder) / "exposure_by_supplier.csv")
        row = exposure[exposure["supplier"] == "Maple Trading Ltd"].iloc[0]
        self.assertAlmostEqual(float(row["Payments exceed invoice amount"]), 50.0)
        self.assertAlmostEqual(float(row["total"]), 50.0)


if __name__ == "__main__":
    unittest.main()
