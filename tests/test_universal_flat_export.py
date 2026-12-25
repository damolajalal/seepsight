"""Regression tests for universal single-table procurement onboarding."""

import unittest

import pandas as pd

from seepsight import engine


class UniversalFlatExportTests(unittest.TestCase):
    def test_wide_export_maps_supplier_identity_and_direct_order_total(self):
        frame = pd.DataFrame([{
            "Purchase Order Number": "PO-0007",
            "Supplier Name": "Northwind Supplies",
            "Supplier Code": "SUP-09",
            "Order Date": "2026-02-01",
            "Quantity Ordered": "12",
            "Total Order Value": "NGN 24,000",
            "Delivery Date": "2026-02-04",
            "Quantity Delivered": "10",
            "Invoice Number": "INV-77",
            "Invoice Amount": "NGN 24,000",
            "Payment Reference": "PAY-44",
            "Amount Paid": "NGN 12,000",
        }])
        # Reproduce a wide single-table export: auxiliary fields must not
        # prevent semantic mapping of the procurement columns.
        for index in range(50):
            frame[f"Unmapped auxiliary field {index:02d}"] = f"extra-{index}"

        mapping, _, _ = engine.suggest_mapping(frame, fields=engine.FLAT_FIELDS)
        self.assertEqual(mapping["supplier"]["column"], "Supplier Name")
        self.assertEqual(mapping["supplier_id"]["column"], "Supplier Code")
        self.assertEqual(mapping["po_total_amount"]["column"], "Total Order Value")
        self.assertIn("received_qty", mapping)
        self.assertIn("payment_amount", mapping)

        result = engine.onboard(df=frame, verbose=False, with_ml=False)
        self.assertNotIn("stopped", result)
        self.assertEqual(result["ledger"].loc[0, "po_id"], "PO-0007")
        self.assertEqual(float(result["ledger"].loc[0, "po_total"]), 24000.0)
        self.assertEqual(float(result["ledger"].loc[0, "received_qty"]), 10.0)

    def test_supplier_id_is_retained_as_label_when_no_supplier_name_exists(self):
        frame = pd.DataFrame([{
            "PO Number": "PO-005",
            "Supplier ID": "SUP-005",
            "PO Date": "2026-01-01",
            "Quantity Ordered": "2",
            "PO Unit Price": "500",
        }])
        result = engine.onboard(df=frame, verbose=False, with_ml=False)
        self.assertNotIn("stopped", result)
        self.assertEqual(result["ledger"].loc[0, "supplier"], "SUP-005")
        self.assertIn(
            "supplier display-name column was supplied",
            " ".join(result["quality"]["warnings"]),
        )

    def test_direct_total_is_used_when_unit_price_is_not_supplied(self):
        frame = pd.DataFrame([{
            "PO Number": "PO-001",
            "Vendor Name": "Example Vendor",
            "PO Date": "2026-01-01",
            "Ordered Quantity": "5",
            "Total": "12500",
        }])

        result = engine.onboard(df=frame, verbose=False, with_ml=False)
        self.assertNotIn("stopped", result)
        self.assertEqual(float(result["ledger"].loc[0, "po_total"]), 12500.0)
        self.assertTrue(pd.isna(result["ledger"].loc[0, "po_unit_price"]))

    def test_generic_quantity_and_unit_price_map_to_purchase_order_fields(self):
        frame = pd.DataFrame([{
            "PO Number": "PO-004",
            "Vendor Name": "Example Vendor",
            "PO Date": "2026-01-01",
            "Quantity": "5",
            "Unit Price": "2500",
        }])
        mapping, _, _ = engine.suggest_mapping(frame, fields=engine.FLAT_FIELDS)
        self.assertEqual(mapping["ordered_qty"]["column"], "Quantity")
        self.assertEqual(mapping["po_unit_price"]["column"], "Unit Price")

    def test_single_wide_export_runs_invoice_payment_overage_control(self):
        frame = pd.DataFrame([{
            "PO Number": "PO-006",
            "Supplier Name": "Maple Trading Ltd",
            "Supplier ID": "SUP-006",
            "PO Date": "2026-03-01",
            "Quantity Ordered": "2",
            "PO Unit Price": "100",
            "Invoice ID": "INV-006",
            "Invoice Amount": "100",
            "Invoice Quantity": "2",
            "Invoice Unit Price": "50",
            "Payment Reference": "PAY-006",
            "Payment Amount": "150",
            "Payment Status": "Paid",
            "Currency": "NGN",
        }])
        result = engine.onboard(df=frame, verbose=False, with_ml=False)
        self.assertNotIn("stopped", result)
        overages = result["findings"][
            result["findings"]["finding_type"] == "Payments exceed invoice amount"
        ]
        self.assertEqual(
            len(overages), 1,
            f"inline reconciliation did not produce overage; tables={ {name: table.to_dict('records') for name, table in result.get('normalized_tables', {}).items()} }; findings={result['findings'].to_dict('records')}; warnings={result['quality'].get('warnings')}",
        )
        self.assertEqual(overages.iloc[0]["entity"], "Maple Trading Ltd")
        self.assertAlmostEqual(float(overages.iloc[0]["leakage"]), 50.0)
        self.assertIn("payments", result["normalized_tables"])

    def test_unit_price_fallback_still_calculates_order_total(self):
        frame = pd.DataFrame([{
            "PO Number": "PO-002",
            "Vendor Name": "Example Vendor",
            "PO Date": "2026-01-01",
            "Quantity": "5",
            "Unit Price": "2500",
        }])

        result = engine.onboard(df=frame, verbose=False, with_ml=False)
        self.assertNotIn("stopped", result)
        self.assertEqual(float(result["ledger"].loc[0, "po_total"]), 12500.0)

    def test_single_and_multi_table_order_totals_are_equivalent(self):
        orders = pd.DataFrame([{
            "PO Number": "PO-003",
            "Vendor Name": "Example Vendor",
            "PO Date": "2026-01-01",
            "Quantity": "4",
            "Total Order Amount": "10000",
        }])
        flat = engine.onboard(df=orders, verbose=False, with_ml=False)
        multi = engine.onboard_tables({"orders": orders}, verbose=False, with_ml=False)
        self.assertEqual(
            float(flat["ledger"].loc[0, "po_total"]),
            float(multi["ledger"].loc[0, "po_total"]),
        )


if __name__ == "__main__":
    unittest.main()
