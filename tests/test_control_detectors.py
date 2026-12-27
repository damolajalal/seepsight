import pandas as pd

from seepsight.control_detectors import (
    detect_duplicate_invoices,
    detect_duplicate_purchase_orders,
    detect_contract_price_violations,
    detect_purchases_against_expired_contracts,
    detect_repeated_supplier_returns,
    detect_unapproved_supplier_purchases,
    compare_supplier_quotations,
)


def test_duplicate_invoice_requires_matching_supplier_and_material_details():
    data = pd.DataFrame([
        {"invoice_number": "INV-1", "supplier": "Acme", "invoice_date": "2026-01-02", "invoice_total": 1200, "currency": "NGN"},
        {"invoice_number": " inv-1 ", "supplier": " ACME ", "invoice_date": "2026-01-02", "invoice_total": 1200, "currency": "NGN"},
        {"invoice_number": "INV-1", "supplier": "Other supplier", "invoice_date": "2026-01-02", "invoice_total": 1200, "currency": "NGN"},
        {"invoice_number": "INV-1", "supplier": "Acme", "invoice_date": "2026-01-03", "invoice_total": 1300, "currency": "NGN"},
    ])
    findings = detect_duplicate_invoices(data)
    assert len(findings) == 1
    assert findings.iloc[0]["document_id"] == "inv-1"
    assert findings.iloc[0]["record_count"] == 2
    assert findings.iloc[0]["source_rows"] == [0, 1]


def test_duplicate_po_does_not_flag_distinct_legitimate_lines():
    data = pd.DataFrame([
        {"po_id": "PO-1", "supplier": "Acme", "product": "Rice", "ordered_qty": 10, "po_unit_price": 500},
        {"po_id": "PO-1", "supplier": "Acme", "product": "Beans", "ordered_qty": 5, "po_unit_price": 700},
        {"po_id": "PO-2", "supplier": "Acme", "product": "Rice", "ordered_qty": 10, "po_unit_price": 500},
        {"po_id": "PO-2", "supplier": "Acme", "product": "Rice", "ordered_qty": 10, "po_unit_price": 500},
    ])
    findings = detect_duplicate_purchase_orders(data)
    assert len(findings) == 1
    assert findings.iloc[0]["document_id"] == "po-2"
    assert findings.iloc[0]["record_count"] == 2


def test_duplicate_controls_skip_when_required_evidence_is_missing():
    assert detect_duplicate_invoices(pd.DataFrame([{"supplier": "Acme"}])).empty
    assert detect_duplicate_purchase_orders(pd.DataFrame([{"po_id": "PO-1"}])).empty


def test_duplicate_invoice_does_not_flag_missing_document_identifiers():
    data = pd.DataFrame([
        {"invoice_number": None, "supplier": "Acme", "invoice_total": 100},
        {"invoice_number": None, "supplier": "Acme", "invoice_total": 100},
    ])
    assert detect_duplicate_invoices(data).empty


def test_contract_price_violation_requires_valid_comparable_prices():
    data = pd.DataFrame([
        {"po_id": "PO-1", "supplier": "Acme", "po_unit_price": 120, "contract_unit_price": 100},
        {"po_id": "PO-2", "supplier": "Acme", "po_unit_price": 95, "contract_unit_price": 100},
        {"po_id": "PO-3", "supplier": "Acme", "po_unit_price": None, "contract_unit_price": 100},
    ])
    findings = detect_contract_price_violations(data)
    assert len(findings) == 1
    assert findings.iloc[0]["po_id"] == "PO-1"
    assert findings.iloc[0]["difference_per_unit"] == 20


def test_contract_price_violation_quantifies_only_when_positive_quantity_is_known():
    data = pd.DataFrame([
        {
            "po_id": "PO-QTY-1", "supplier": "Acme", "po_unit_price": 120,
            "contract_unit_price": 100, "ordered_qty": 50, "currency": "NGN",
            "unit_of_measure": "kg",
        },
        {
            "po_id": "PO-QTY-2", "supplier": "Acme", "po_unit_price": 120,
            "contract_unit_price": 100, "ordered_qty": 0, "currency": "NGN",
            "unit_of_measure": "kg",
        },
        {
            "po_id": "PO-QTY-3", "supplier": "Acme", "po_unit_price": 120,
            "contract_unit_price": 100, "ordered_qty": None, "currency": "NGN",
            "unit_of_measure": "kg",
        },
        {
            "po_id": "PO-QTY-4", "supplier": "Acme", "po_unit_price": 120,
            "contract_unit_price": 100, "ordered_qty": 50, "currency": None,
            "unit_of_measure": "kg",
        },
    ])
    findings = detect_contract_price_violations(data)
    assert len(findings) == 4
    quantified = findings.set_index("po_id")
    assert quantified.loc["PO-QTY-1", "potential_overcharge"] == 1000
    assert quantified.loc["PO-QTY-1", "currency"] == "NGN"
    assert pd.isna(quantified.loc["PO-QTY-2", "potential_overcharge"])
    assert pd.isna(quantified.loc["PO-QTY-3", "potential_overcharge"])
    assert pd.isna(quantified.loc["PO-QTY-4", "potential_overcharge"])


def test_contract_price_violation_respects_contract_dates():
    data = pd.DataFrame([
        {"po_id": "PO-1", "po_date": "2026-02-01", "contract_start_date": "2026-01-01",
         "contract_end_date": "2026-01-31", "po_unit_price": 120, "contract_unit_price": 100},
        {"po_id": "PO-2", "po_date": "2026-01-15", "contract_start_date": "2026-01-01",
         "contract_end_date": "2026-01-31", "po_unit_price": 120, "contract_unit_price": 100},
    ])
    findings = detect_contract_price_violations(data)
    assert len(findings) == 1
    assert findings.iloc[0]["po_id"] == "PO-2"


def test_unapproved_supplier_control_flags_only_explicit_nonapproved_status():
    data = pd.DataFrame([
        {"po_id": "PO-1", "supplier": "Acme", "supplier_status": "Suspended"},
        {"po_id": "PO-2", "supplier": "Beta", "supplier_status": "Approved"},
        {"po_id": "PO-3", "supplier": "Gamma", "supplier_status": "Pending review"},
        {"po_id": "PO-4", "supplier": "Delta", "supplier_status": None},
    ])
    findings = detect_unapproved_supplier_purchases(data)
    assert len(findings) == 1
    assert findings.iloc[0]["po_id"] == "PO-1"


def test_unapproved_supplier_control_skips_without_supplier_master_status():
    assert detect_unapproved_supplier_purchases(
        pd.DataFrame([{"po_id": "PO-1", "supplier": "Acme"}])
    ).empty


def test_inventory_reorder_control_flags_stock_at_or_below_threshold():
    data = pd.DataFrame([
        {"product_id": "ITEM-1", "stock_on_hand": 5, "reorder_level": 10, "as_of_date": "2026-12-01"},
        {"product_id": "ITEM-2", "stock_on_hand": 10, "reorder_level": 10, "as_of_date": "2026-12-01"},
        {"product_id": "ITEM-3", "stock_on_hand": 20, "reorder_level": 10, "as_of_date": "2026-12-01"},
        {"product_id": "ITEM-4", "stock_on_hand": None, "reorder_level": 10, "as_of_date": "2026-12-01"},
    ])
    findings = detect_inventory_reorder_risks(data)
    assert len(findings) == 2
    assert set(findings["product_id"]) == {"ITEM-1", "ITEM-2"}


def test_inventory_reorder_control_skips_when_threshold_missing():
    assert detect_inventory_reorder_risks(
        pd.DataFrame([{"product_id": "ITEM-1", "stock_on_hand": 1}])
    ).empty

def test_inventory_reorder_control_requires_a_valid_snapshot_date():
    data = pd.DataFrame([
        {"product_id": "DATED", "stock_on_hand": 2, "reorder_level": 5, "as_of_date": "2026-12-01"},
        {"product_id": "MISSING", "stock_on_hand": 1, "reorder_level": 5, "as_of_date": None},
        {"product_id": "INVALID", "stock_on_hand": 1, "reorder_level": 5, "as_of_date": "not-a-date"},
    ])
    findings = detect_inventory_reorder_risks(data)
    assert findings["product_id"].tolist() == ["DATED"]
    assert str(findings.iloc[0]["as_of_date"]) == "2026-12-01"


import pandas as pd
from seepsight.control_detectors import (
    detect_duplicate_payments, detect_invoice_payment_overages,
    detect_payments_without_matching_invoice,
)


def test_duplicate_payment_reference_uses_supplier_currency_and_amount_context():
    data = pd.DataFrame([
        {"payment_reference": "BANK-1", "supplier_id": "S1", "currency": "NGN", "payment_amount": 100},
        {"payment_reference": "BANK-1", "supplier_id": "S1", "currency": "NGN", "payment_amount": 100},
        {"payment_reference": "BANK-1", "supplier_id": "S2", "currency": "NGN", "payment_amount": 100},
    ])
    findings = detect_duplicate_payments(data)
    assert len(findings) == 1
    assert findings.iloc[0]["record_count"] == 2


def test_payment_overage_sums_partial_payments_and_ignores_reversed():
    payments = pd.DataFrame([
        {"invoice_id": "INV-1", "supplier_id": "S1", "currency": "NGN", "payment_amount": 70, "payment_status": "Paid"},
        {"invoice_id": "INV-1", "supplier_id": "S1", "currency": "NGN", "payment_amount": 50, "payment_status": "Paid"},
        {"invoice_id": "INV-1", "supplier_id": "S1", "currency": "NGN", "payment_amount": 100, "payment_status": "Reversed"},
    ])
    invoices = pd.DataFrame([
        {"invoice_id": "INV-1", "supplier_id": "S1", "currency": "NGN", "invoice_amount": 100},
    ])
    findings = detect_invoice_payment_overages(payments, invoices)
    assert len(findings) == 1
    assert findings.iloc[0]["paid_amount"] == 120
    assert findings.iloc[0]["overpayment_amount"] == 20


def test_payment_overage_skips_ambiguous_duplicate_invoice_keys():
    payments = pd.DataFrame([{"invoice_id": "INV-1", "payment_amount": 150}])
    invoices = pd.DataFrame([
        {"invoice_id": "INV-1", "invoice_amount": 100},
        {"invoice_id": "INV-1", "invoice_amount": 120},
    ])
    assert detect_invoice_payment_overages(payments, invoices).empty


def test_payments_without_matching_invoice_flags_missing_and_unmatched_ids():
    payments = pd.DataFrame([
        {"payment_id": "P1", "invoice_id": "INV-1", "payment_amount": 100, "payment_status": "Paid"},
        {"payment_id": "P2", "invoice_id": "INV-X", "payment_amount": 50, "payment_status": "Paid"},
        {"payment_id": "P3", "invoice_id": None, "payment_amount": 20, "payment_status": "Paid"},
        {"payment_id": "P4", "invoice_id": "INV-X", "payment_amount": 20, "payment_status": "Reversed"},
    ])
    invoices = pd.DataFrame([{"invoice_id": "INV-1", "invoice_amount": 100}])
    findings = detect_payments_without_matching_invoice(payments, invoices)
    assert set(findings["payment_id"]) == {"P2", "P3"}


def test_payments_without_matching_invoice_skips_without_invoice_key():
    assert detect_payments_without_matching_invoice(
        pd.DataFrame([{"payment_id": "P1", "payment_amount": 10}]),
        pd.DataFrame()
    ).empty



def test_expired_contract_control_flags_only_orders_after_expiry():
    data = pd.DataFrame([
        {"po_id": "PO-1", "contract_id": "C-1", "supplier": "Acme",
         "po_date": "2026-06-02", "contract_end_date": "2026-06-01"},
        {"po_id": "PO-2", "contract_id": "C-2", "supplier": "Beta",
         "po_date": "2026-06-01", "contract_end_date": "2026-06-01"},
        {"po_id": "PO-3", "contract_id": "C-3", "supplier": "Gamma",
         "po_date": "2026-06-03", "contract_end_date": None},
        {"po_id": "PO-4", "contract_id": None, "supplier": "Delta",
         "po_date": "2026-06-03", "contract_end_date": "2026-06-01"},
    ])
    findings = detect_purchases_against_expired_contracts(data)
    assert len(findings) == 1
    assert findings.iloc[0]["po_id"] == "PO-1"
    assert findings.iloc[0]["contract_id"] == "C-1"


def test_expired_contract_control_skips_missing_required_fields():
    data = pd.DataFrame([{"po_id": "PO-1", "contract_id": "C-1", "po_date": "2026-06-03"}])
    assert detect_purchases_against_expired_contracts(data).empty



def test_repeated_supplier_returns_counts_distinct_return_ids_only():
    data = pd.DataFrame([
        {"return_id": "RET-1", "supplier_id": "SUP-1", "return_qty": 2, "return_reason": "Damaged"},
        {"return_id": "RET-1", "supplier_id": "SUP-1", "return_qty": 2, "return_reason": "Damaged"},
        {"return_id": "RET-2", "supplier_id": "SUP-1", "return_qty": 3, "return_reason": "Short quantity"},
        {"return_id": "RET-3", "supplier_id": "SUP-2", "return_qty": 1, "return_reason": "Other"},
    ])
    findings = detect_repeated_supplier_returns(data)
    assert len(findings) == 1
    assert findings.iloc[0]["supplier_id"] == "SUP-1"
    assert findings.iloc[0]["return_count"] == 2
    assert findings.iloc[0]["return_qty"] == 5
    assert set(findings.iloc[0]["reasons"]) == {"Damaged", "Short quantity"}


def test_repeated_supplier_returns_skips_missing_supplier_or_return_ids():
    data = pd.DataFrame([
        {"return_id": "RET-1", "supplier_id": None},
        {"return_id": None, "supplier_id": "SUP-1"},
    ])
    assert detect_repeated_supplier_returns(data).empty

from seepsight.control_detectors import detect_rejected_or_poor_quality_receipts


def test_rejected_receipt_detector_requires_explicit_quality_status():
    data = pd.DataFrame([
        {"receipt_id": "R1", "po_id": "PO-1", "quality_status": "Rejected",
         "rejected_qty": 4, "accepted_qty": 6},
        {"receipt_id": "R2", "po_id": "PO-2", "quality_status": "Accepted",
         "rejected_qty": 0, "accepted_qty": 10},
        {"receipt_id": "R3", "po_id": "PO-3", "quality_status": None,
         "rejected_qty": 5, "accepted_qty": 5},
    ])
    findings = detect_rejected_or_poor_quality_receipts(data)
    assert len(findings) == 1
    assert findings.iloc[0]["receipt_id"] == "R1"
    assert findings.iloc[0]["rejected_qty"] == 4


def test_rejected_receipt_detector_skips_when_quality_status_is_missing():
    assert detect_rejected_or_poor_quality_receipts(
        pd.DataFrame([{"receipt_id": "R1", "rejected_qty": 5}])
    ).empty


from seepsight.control_detectors import detect_invoice_quantity_overbilling


def test_invoice_quantity_overbilling_compares_invoice_with_accepted_receipts():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "invoice_qty": 110},
        {"po_id": "PO-2", "product_id": "BEANS", "invoice_qty": 50},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "accepted_qty": 100, "quality_status": "Accepted"},
        {"po_id": "PO-2", "product_id": "BEANS", "accepted_qty": 50, "quality_status": "Accepted"},
    ])
    findings = detect_invoice_quantity_overbilling(invoices, receipts)
    assert len(findings) == 1
    assert findings.iloc[0]["po_id"] == "po-1"
    assert findings.iloc[0]["overbilled_qty"] == 10


def test_invoice_quantity_overbilling_never_crosses_currency_or_unit_context():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "invoice_qty": 110,
         "supplier_id": "SUP-1", "currency": "NGN", "unit_of_measure": "bag"},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "accepted_qty": 100,
         "supplier_id": "SUP-1", "currency": "USD", "unit_of_measure": "bag"},
    ])
    assert detect_invoice_quantity_overbilling(invoices, receipts).empty

    receipts.loc[0, "currency"] = "NGN"
    receipts.loc[0, "unit_of_measure"] = "kg"
    assert detect_invoice_quantity_overbilling(invoices, receipts).empty


def test_invoice_quantity_overbilling_skips_when_context_exists_on_only_one_side():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "invoice_qty": 110, "currency": "NGN"},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "accepted_qty": 100},
    ])
    assert detect_invoice_quantity_overbilling(invoices, receipts).empty


def test_invoice_quantity_overbilling_excludes_rejected_receipts_and_skips_missing_evidence():
    invoices = pd.DataFrame([{"po_id": "PO-1", "invoice_qty": 20}])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "accepted_qty": 0, "quality_status": "Rejected"},
    ])
    assert detect_invoice_quantity_overbilling(invoices, receipts).empty
    assert detect_invoice_quantity_overbilling(
        invoices, pd.DataFrame([{"po_id": "PO-1"}])
    ).empty


def test_invoice_quantity_overbilling_uses_po_level_when_product_keys_are_incomplete():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "product_id": None, "invoice_qty": 15},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "product_id": None, "received_qty": 12},
    ])
    findings = detect_invoice_quantity_overbilling(invoices, receipts)
    assert len(findings) == 1
    assert findings.iloc[0]["overbilled_qty"] == 3


from seepsight.control_detectors import detect_purchase_commitments_over_budget


def test_budget_commitment_detector_flags_approved_period_overrun():
    orders = pd.DataFrame([
        {"po_id": "P1", "po_date": "2026-01-10", "po_total_amount": 700, "currency": "NGN", "department": "Food"},
        {"po_id": "P2", "po_date": "2026-01-20", "po_total_amount": 450, "currency": "NGN", "department": "Food"},
        {"po_id": "P3", "po_date": "2026-02-01", "po_total_amount": 900, "currency": "NGN", "department": "Food"},
    ])
    budgets = pd.DataFrame([{"budget_id": "B1", "period_start": "2026-01-01", "period_end": "2026-01-31", "budget_amount": 1000, "budget_status": "Approved", "currency": "NGN", "department": "Food"}])
    result = detect_purchase_commitments_over_budget(orders, budgets)
    assert len(result) == 1 and result.iloc[0]["committed_amount"] == 1150
    assert result.iloc[0]["overrun_amount"] == 150


def test_budget_commitment_detector_ignores_draft_wrong_currency_and_period():
    orders = pd.DataFrame([{"po_id": "P1", "po_date": "2026-01-10", "po_total_amount": 1200, "currency": "NGN"}])
    budgets = pd.DataFrame([
        {"budget_id": "B1", "period_start": "2026-01-01", "period_end": "2026-01-31", "budget_amount": 1000, "budget_status": "Draft", "currency": "NGN"},
        {"budget_id": "B2", "period_start": "2026-01-01", "period_end": "2026-01-31", "budget_amount": 1000, "budget_status": "Approved", "currency": "USD"},
        {"budget_id": "B3", "period_start": "2026-02-01", "period_end": "2026-02-28", "budget_amount": 1000, "budget_status": "Approved", "currency": "NGN"},
    ])
    assert detect_purchase_commitments_over_budget(orders, budgets).empty


def test_budget_commitment_detector_estimates_and_excludes_cancelled_orders():
    orders = pd.DataFrame([
        {"po_id": "P1", "po_date": "2026-01-10", "ordered_qty": 3, "po_unit_price": 500, "currency": "NGN", "po_status": "Open"},
        {"po_id": "P2", "po_date": "2026-01-11", "ordered_qty": 10, "po_unit_price": 500, "currency": "NGN", "po_status": "Cancelled"},
    ])
    budgets = pd.DataFrame([{"budget_id": "B1", "period_start": "2026-01-01", "period_end": "2026-01-31", "budget_amount": 1000, "budget_status": "Approved", "currency": "NGN"}])
    result = detect_purchase_commitments_over_budget(orders, budgets)
    assert len(result) == 1 and result.iloc[0]["committed_amount"] == 1500
    assert result.iloc[0]["commitment_basis"].startswith("estimated")



def test_payment_reconciliation_normalizes_invoice_id_case_and_whitespace():
    payments = pd.DataFrame([
        {"invoice_id": " inv-1 ", "payment_amount": 70, "supplier_id": "S1", "currency": "NGN"},
        {"invoice_id": "INV-1", "payment_amount": 50, "supplier_id": "S1", "currency": "NGN"},
    ])
    invoices = pd.DataFrame([
        {"invoice_id": "Inv-1", "invoice_amount": 100, "supplier_id": "S1", "currency": "NGN"},
    ])
    overages = detect_invoice_payment_overages(payments, invoices)
    assert len(overages) == 1
    assert overages.iloc[0]["paid_amount"] == 120
    assert overages.iloc[0]["overpayment_amount"] == 20


def test_payment_without_matching_invoice_normalizes_invoice_id_case_and_whitespace():
    payments = pd.DataFrame([
        {"payment_id": "P1", "invoice_id": " inv-1 ", "payment_amount": 100},
        {"payment_id": "P2", "invoice_id": "INV-X", "payment_amount": 50},
    ])
    invoices = pd.DataFrame([{"invoice_id": "Inv-1", "invoice_amount": 100}])
    findings = detect_payments_without_matching_invoice(payments, invoices)
    assert findings["payment_id"].tolist() == ["P2"]


def test_payment_overage_keeps_supplier_context_when_invoice_numbers_repeat():
    payments = pd.DataFrame([
        {"invoice_id": "INV-1", "supplier_id": "S1", "currency": "NGN", "payment_amount": 130},
        {"invoice_id": "INV-1", "supplier_id": "S2", "currency": "NGN", "payment_amount": 80},
    ])
    invoices = pd.DataFrame([
        {"invoice_id": "INV-1", "supplier_id": "S1", "currency": "NGN", "invoice_amount": 100},
        {"invoice_id": "INV-1", "supplier_id": "S2", "currency": "NGN", "invoice_amount": 100},
    ])
    findings = detect_invoice_payment_overages(payments, invoices)
    assert len(findings) == 1
    assert findings.iloc[0]["supplier_id"] == "S1"
    assert findings.iloc[0]["paid_amount"] == 130


def test_duplicate_payment_reference_flags_reused_reference_with_different_amounts():
    data = pd.DataFrame([
        {"payment_reference": "BANK-9", "supplier_id": "S1", "currency": "NGN", "payment_amount": 100, "payment_status": "Paid"},
        {"payment_reference": " bank-9 ", "supplier_id": "S1", "currency": "NGN", "payment_amount": 150, "payment_status": "Paid"},
        {"payment_reference": "BANK-9", "supplier_id": "S1", "currency": "NGN", "payment_amount": 150, "payment_status": "Reversed"},
    ])
    findings = detect_duplicate_payments(data)
    assert len(findings) == 1
    assert findings.iloc[0]["record_count"] == 2
    assert "differing amounts" in findings.iloc[0]["evidence"]


def test_payment_without_invoice_respects_supplier_and_currency_context():
    payments = pd.DataFrame([
        {"payment_id": "P1", "invoice_id": "INV-1", "supplier_id": "SUP-2", "currency": "NGN", "payment_amount": 100},
        {"payment_id": "P2", "invoice_id": "INV-1", "supplier_id": "SUP-1", "currency": "USD", "payment_amount": 100},
    ])
    invoices = pd.DataFrame([
        {"invoice_id": "INV-1", "supplier_id": "SUP-1", "currency": "NGN", "invoice_amount": 100},
    ])
    findings = detect_payments_without_matching_invoice(payments, invoices)
    assert set(findings["payment_id"]) == {"P1", "P2"}


def test_payment_matching_skips_when_supplier_or_currency_context_is_not_comparable():
    payments = pd.DataFrame([
        {"payment_id": "P1", "invoice_id": "INV-1", "supplier_id": "SUP-1", "payment_amount": 100},
    ])
    invoices = pd.DataFrame([{"invoice_id": "INV-1", "invoice_amount": 100}])
    assert detect_payments_without_matching_invoice(payments, invoices).empty
    assert detect_invoice_payment_overages(payments, invoices).empty


def test_contract_price_control_skips_when_po_date_missing_for_dated_contract():
    data = pd.DataFrame([
        {"po_id": "PO-1", "po_date": None, "contract_start_date": "2026-01-01",
         "contract_end_date": "2026-12-31", "po_unit_price": 120, "contract_unit_price": 100},
    ])
    assert detect_contract_price_violations(data).empty


def test_budget_commitment_detector_skips_overlapping_compatible_budget_scopes():
    orders = pd.DataFrame([
        {"po_id": "P1", "po_date": "2026-01-10", "po_total_amount": 700, "currency": "NGN"},
        {"po_id": "P2", "po_date": "2026-01-20", "po_total_amount": 450, "currency": "NGN"},
    ])
    budgets = pd.DataFrame([
        {"budget_id": "B1", "period_start": "2026-01-01", "period_end": "2026-01-31",
         "budget_amount": 1000, "budget_status": "Approved", "currency": "NGN"},
        {"budget_id": "B2", "period_start": "2026-01-15", "period_end": "2026-02-15",
         "budget_amount": 500, "budget_status": "Approved", "currency": "NGN"},
    ])
    assert detect_purchase_commitments_over_budget(orders, budgets).empty


def test_budget_commitment_detector_allows_overlapping_periods_with_distinct_departments():
    orders = pd.DataFrame([
        {"po_id": "P1", "po_date": "2026-01-10", "po_total_amount": 1200, "currency": "NGN", "department": "Food"},
        {"po_id": "P2", "po_date": "2026-01-10", "po_total_amount": 300, "currency": "NGN", "department": "Transport"},
    ])
    budgets = pd.DataFrame([
        {"budget_id": "B1", "period_start": "2026-01-01", "period_end": "2026-01-31",
         "budget_amount": 1000, "budget_status": "Approved", "currency": "NGN", "department": "Food"},
        {"budget_id": "B2", "period_start": "2026-01-01", "period_end": "2026-01-31",
         "budget_amount": 500, "budget_status": "Approved", "currency": "NGN", "department": "Transport"},
    ])
    result = detect_purchase_commitments_over_budget(orders, budgets)
    assert len(result) == 1
    assert result.iloc[0]["budget_id"] == "B1"
    assert result.iloc[0]["committed_amount"] == 1200


def test_duplicate_invoice_does_not_confuse_distinct_invoice_lines_with_duplicate_documents():
    data = pd.DataFrame([
        {"invoice_id": "INV-LINES", "supplier": "Acme", "invoice_date": "2026-02-01",
         "invoice_amount": 1500, "currency": "NGN", "product": "Rice",
         "invoice_qty": 10, "invoice_unit_price": 100},
        {"invoice_id": "INV-LINES", "supplier": "Acme", "invoice_date": "2026-02-01",
         "invoice_amount": 1500, "currency": "NGN", "product": "Beans",
         "invoice_qty": 5, "invoice_unit_price": 100},
    ])
    assert detect_duplicate_invoices(data).empty


def test_duplicate_invoice_falls_back_to_invoice_number_when_invoice_id_is_blank():
    data = pd.DataFrame([
        {"invoice_id": None, "invoice_number": "INV-FALLBACK", "supplier": "Acme",
         "invoice_date": "2026-02-01", "invoice_amount": 500, "currency": "NGN",
         "product": "Rice", "invoice_qty": 5, "invoice_unit_price": 100},
        {"invoice_id": None, "invoice_number": " inv-fallback ", "supplier": " ACME ",
         "invoice_date": "2026-02-01", "invoice_amount": 500, "currency": "NGN",
         "product": "Rice", "invoice_qty": 5, "invoice_unit_price": 100},
    ])
    findings = detect_duplicate_invoices(data)
    assert len(findings) == 1
    assert findings.iloc[0]["document_id"] == "inv-fallback"



def test_payment_overage_counts_only_confirmed_payment_statuses():
    payments = pd.DataFrame([
        {"invoice_id": "INV-SETTLE", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 70, "payment_status": "Paid"},
        {"invoice_id": "INV-SETTLE", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 50, "payment_status": "Settled"},
        {"invoice_id": "INV-SETTLE", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 900, "payment_status": "Pending"},
        {"invoice_id": "INV-SETTLE", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 800, "payment_status": "Processing"},
        {"invoice_id": "INV-SETTLE", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 700, "payment_status": ""},
    ])
    invoices = pd.DataFrame([
        {"invoice_id": "INV-SETTLE", "supplier_id": "S1", "currency": "NGN",
         "invoice_amount": 100},
    ])
    findings = detect_invoice_payment_overages(payments, invoices)
    assert len(findings) == 1
    assert findings.iloc[0]["paid_amount"] == 120
    assert findings.iloc[0]["overpayment_amount"] == 20


def test_unmatched_payment_control_ignores_pending_and_processing_transactions():
    payments = pd.DataFrame([
        {"payment_id": "P-PAID", "invoice_id": "INV-MISSING",
         "payment_amount": 100, "payment_status": "Paid"},
        {"payment_id": "P-PENDING", "invoice_id": "INV-MISSING",
         "payment_amount": 100, "payment_status": "Pending"},
        {"payment_id": "P-PROCESSING", "invoice_id": "INV-MISSING",
         "payment_amount": 100, "payment_status": "Processing"},
    ])
    invoices = pd.DataFrame([{"invoice_id": "INV-OTHER", "invoice_amount": 100}])
    findings = detect_payments_without_matching_invoice(payments, invoices)
    assert set(findings["payment_id"]) == {"P-PAID"}


def test_duplicate_payment_reference_falls_back_to_payment_id_per_row():
    payments = pd.DataFrame([
        {"payment_reference": None, "payment_id": "BANK-FALLBACK",
         "supplier_id": "S1", "currency": "NGN", "payment_amount": 50},
        {"payment_reference": "", "payment_id": " bank-fallback ",
         "supplier_id": "S1", "currency": "NGN", "payment_amount": 50},
    ])
    findings = detect_duplicate_payments(payments)
    assert len(findings) == 1
    assert findings.iloc[0]["payment_reference"] == "bank-fallback"
    assert findings.iloc[0]["record_count"] == 2



def test_payment_reconciliation_uses_supplier_names_when_supplier_ids_are_absent():
    payments = pd.DataFrame([
        {"invoice_id": "INV-SHARED", "supplier": "North Supplies",
         "currency": "NGN", "payment_amount": 130, "payment_status": "Paid"},
        {"invoice_id": "INV-SHARED", "supplier": "South Supplies",
         "currency": "NGN", "payment_amount": 200, "payment_status": "Paid"},
    ])
    invoices = pd.DataFrame([
        {"invoice_id": "INV-SHARED", "supplier": "North Supplies",
         "currency": "NGN", "invoice_amount": 100},
        {"invoice_id": "INV-SHARED", "supplier": "South Supplies",
         "currency": "NGN", "invoice_amount": 250},
    ])
    overages = detect_invoice_payment_overages(payments, invoices)
    assert len(overages) == 1
    assert overages.iloc[0]["supplier_id"] == "North Supplies"
    assert overages.iloc[0]["overpayment_amount"] == 30
    assert detect_payments_without_matching_invoice(payments, invoices).empty


def test_payment_without_invoice_matches_supplier_name_and_currency():
    payments = pd.DataFrame([
        {"payment_id": "P1", "invoice_id": "INV-SHARED", "supplier": "Wrong Supplier",
         "currency": "NGN", "payment_amount": 100, "payment_status": "Paid"},
    ])
    invoices = pd.DataFrame([
        {"invoice_id": "INV-SHARED", "supplier": "Right Supplier",
         "currency": "NGN", "invoice_amount": 100},
    ])
    findings = detect_payments_without_matching_invoice(payments, invoices)
    assert set(findings["payment_id"]) == {"P1"}


def test_invoice_receipt_quantity_reconciliation_separates_currency_and_supplier():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "supplier_id": "S1",
         "currency": "NGN", "invoice_qty": 110},
        {"po_id": "PO-1", "product_id": "RICE", "supplier_id": "S2",
         "currency": "USD", "invoice_qty": 80},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "supplier_id": "S1",
         "currency": "NGN", "accepted_qty": 100},
        {"po_id": "PO-1", "product_id": "RICE", "supplier_id": "S2",
         "currency": "USD", "accepted_qty": 80},
    ])
    findings = detect_invoice_quantity_overbilling(invoices, receipts)
    assert len(findings) == 1
    assert findings.iloc[0]["supplier"] == "S1"
    assert findings.iloc[0]["currency"] == "NGN"
    assert findings.iloc[0]["overbilled_qty"] == 10


def test_invoice_receipt_quantity_reconciliation_skips_one_sided_currency_or_uom():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "invoice_qty": 110, "currency": "NGN"},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "accepted_qty": 100},
    ])
    assert detect_invoice_quantity_overbilling(invoices, receipts).empty

    invoices = pd.DataFrame([
        {"po_id": "PO-1", "invoice_qty": 110, "unit_of_measure": "carton"},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "accepted_qty": 100, "unit_of_measure": "piece"},
    ])
    assert detect_invoice_quantity_overbilling(invoices, receipts).empty


def test_invoice_receipt_quantity_reconciliation_does_not_fallback_for_partial_product_keys():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "invoice_qty": 110},
        {"po_id": "PO-1", "product_id": None, "invoice_qty": 50},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "accepted_qty": 100},
        {"po_id": "PO-1", "product_id": None, "accepted_qty": 50},
    ])
    findings = detect_invoice_quantity_overbilling(invoices, receipts)
    assert len(findings) == 1
    assert findings.iloc[0]["product_id"] == "rice"
    assert findings.iloc[0]["overbilled_qty"] == 10


def test_invoice_receipt_quantity_reconciliation_skips_one_sided_product_keys():
    invoices = pd.DataFrame([
        {"po_id": "PO-1", "product_id": "RICE", "invoice_qty": 110},
    ])
    receipts = pd.DataFrame([
        {"po_id": "PO-1", "accepted_qty": 100},
    ])
    assert detect_invoice_quantity_overbilling(invoices, receipts).empty


def test_supplier_quotes_compare_only_like_for_like_currency_and_units():
    quotes = pd.DataFrame([
        {"requisition_id": "REQ-1", "product_id": "RICE", "supplier": "Alpha", "quote_unit_price": 100, "currency": "NGN", "unit_of_measure": "bag"},
        {"requisition_id": "REQ-1", "product_id": "RICE", "supplier": "Beta", "quote_unit_price": 120, "currency": "NGN", "unit_of_measure": "bag"},
        {"requisition_id": "REQ-1", "product_id": "RICE", "supplier": "Gamma", "quote_unit_price": 90, "currency": "USD", "unit_of_measure": "bag"},
        {"requisition_id": "REQ-1", "product_id": "RICE", "supplier": "Delta", "quote_unit_price": 80, "currency": "NGN", "unit_of_measure": "carton"},
    ])
    result = compare_supplier_quotations(quotes)
    assert len(result) == 1
    assert result.iloc[0]["supplier_count"] == 2
    assert result.iloc[0]["lowest_supplier"] == "Alpha"
    assert result.iloc[0]["highest_supplier"] == "Beta"
    assert result.iloc[0]["spread_amount"] == 20
    assert result.iloc[0]["spread_pct"] == 20


def test_supplier_quote_comparison_uses_latest_quote_per_supplier():
    quotes = pd.DataFrame([
        {"requisition_id": "REQ-2", "product_id": "OIL", "supplier": "Alpha", "quote_unit_price": 100, "currency": "NGN", "quote_date": "2026-01-01"},
        {"requisition_id": "REQ-2", "product_id": "OIL", "supplier": "Alpha", "quote_unit_price": 110, "currency": "NGN", "quote_date": "2026-01-03"},
        {"requisition_id": "REQ-2", "product_id": "OIL", "supplier": "Beta", "quote_unit_price": 130, "currency": "NGN", "quote_date": "2026-01-02"},
    ])
    result = compare_supplier_quotations(quotes)
    assert len(result) == 1
    assert result.iloc[0]["lowest_quote"] == 110
    assert result.iloc[0]["highest_quote"] == 130


def test_supplier_quote_comparison_skips_duplicate_supplier_quotes_without_dates():
    quotes = pd.DataFrame([
        {"requisition_id": "REQ-3", "product_id": "SUGAR", "supplier": "Alpha", "quote_unit_price": 100, "currency": "NGN"},
        {"requisition_id": "REQ-3", "product_id": "SUGAR", "supplier": "Alpha", "quote_unit_price": 105, "currency": "NGN"},
        {"requisition_id": "REQ-3", "product_id": "SUGAR", "supplier": "Beta", "quote_unit_price": 120, "currency": "NGN"},
    ])
    assert compare_supplier_quotations(quotes).empty


from seepsight.control_detectors import detect_payments_without_matching_purchase_order


def test_payments_without_matching_purchase_order_respects_supplier_currency_and_status():
    payments = pd.DataFrame([
        {"payment_id": "PAY-1", "po_id": "PO-1", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 100, "payment_status": "Paid"},
        {"payment_id": "PAY-2", "po_id": "PO-X", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 50, "payment_status": "Paid"},
        {"payment_id": "PAY-3", "po_id": "PO-1", "supplier_id": "S2", "currency": "NGN",
         "payment_amount": 25, "payment_status": "Paid"},
        {"payment_id": "PAY-4", "po_id": "PO-X", "supplier_id": "S1", "currency": "NGN",
         "payment_amount": 90, "payment_status": "Reversed"},
    ])
    orders = pd.DataFrame([
        {"po_id": "PO-1", "supplier_id": "S1", "currency": "NGN"},
    ])
    findings = detect_payments_without_matching_purchase_order(payments, orders)
    assert set(findings["payment_id"]) == {"PAY-2", "PAY-3"}


def test_payment_to_purchase_order_reconciliation_withholds_incomparable_context():
    payments = pd.DataFrame([
        {"payment_id": "PAY-1", "po_id": "PO-1", "supplier_id": "S1",
         "currency": "NGN", "payment_amount": 100},
    ])
    orders = pd.DataFrame([
        {"po_id": "PO-1", "supplier_id": "S1"},
    ])
    assert detect_payments_without_matching_purchase_order(payments, orders).empty


def test_payment_to_purchase_order_reconciliation_requires_po_register():
    payments = pd.DataFrame([
        {"payment_id": "PAY-1", "po_id": "PO-X", "payment_amount": 100},
    ])
    assert detect_payments_without_matching_purchase_order(
        payments, pd.DataFrame()
    ).empty
