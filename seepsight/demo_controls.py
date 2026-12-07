"""Supplemental, synthetic procurement control checks for the Seepsight demo.

These checks use the existing, independently tested control detector functions.
They are demo-only review signals and are not mixed into the production findings
or represented as live customer transactions.
"""
import pandas as pd

from seepsight import control_detectors


def _frame(tables, name):
    value = tables.get(name) if isinstance(tables, dict) else None
    return value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()


def run(tables):
    """Run all supplemental control detectors against the bundled demo tables."""
    orders = _frame(tables, "orders")
    invoices = _frame(tables, "invoices")
    payments = _frame(tables, "payments")
    inventory = _frame(tables, "inventory")
    returns = _frame(tables, "returns")
    receipts = _frame(tables, "receipts")
    requisitions = _frame(tables, "requisitions")
    budgets = _frame(tables, "budgets")
    suppliers = _frame(tables, "suppliers")

    if not orders.empty and not suppliers.empty and {"supplier_id", "supplier_status"}.issubset(suppliers.columns):
        status = suppliers[["supplier_id", "supplier_status"]].drop_duplicates("supplier_id")
        orders = orders.drop(columns=["supplier_status"], errors="ignore").merge(
            status, on="supplier_id", how="left", validate="many_to_one"
        )

    checks = {
        "Duplicate invoices": lambda: control_detectors.detect_duplicate_invoices(invoices.drop(columns=["invoice_id"], errors="ignore")),
        "Duplicate purchase orders": lambda: control_detectors.detect_duplicate_purchase_orders(orders),
        "Contract price violations": lambda: control_detectors.detect_contract_price_violations(orders),
        "Purchases from unapproved suppliers": lambda: control_detectors.detect_unapproved_supplier_purchases(orders),
        "Inventory reorder risks": lambda: control_detectors.detect_inventory_reorder_risks(inventory),
        "Duplicate payment references": lambda: control_detectors.detect_duplicate_payments(payments),
        "Payments above invoice totals": lambda: control_detectors.detect_invoice_payment_overages(payments, invoices),
        "Payments without matching invoices": lambda: control_detectors.detect_payments_without_matching_invoice(payments, invoices),
        "Purchases against expired contracts": lambda: control_detectors.detect_purchases_against_expired_contracts(orders),
        "Repeated supplier returns": lambda: control_detectors.detect_repeated_supplier_returns(returns),
        "Rejected or poor-quality receipts": lambda: control_detectors.detect_rejected_or_poor_quality_receipts(receipts),
        "Purchases against rejected requisitions": lambda: control_detectors.detect_purchases_against_rejected_requisitions(orders, requisitions),
        "Invoice quantity above accepted receipts": lambda: control_detectors.detect_invoice_quantity_overbilling(invoices, receipts),
        "Purchase commitments above budget": lambda: control_detectors.detect_purchase_commitments_over_budget(orders, budgets),
    }
    results = {}
    for label, detector in checks.items():
        try:
            result = detector()
            results[label] = result if isinstance(result, pd.DataFrame) else pd.DataFrame()
        except (KeyError, TypeError, ValueError, OverflowError):
            # A malformed optional demo table must not take down the main workspace.
            results[label] = pd.DataFrame()
    return results
