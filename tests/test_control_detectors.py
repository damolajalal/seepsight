import pandas as pd

from seepsight.control_detectors import (
    detect_duplicate_invoices,
    detect_duplicate_purchase_orders,
    detect_contract_price_violations,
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
