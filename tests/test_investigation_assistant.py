"""Tests for exact-key procurement investigation assembly."""
import pandas as pd

from seepsight.investigation_assistant import investigate_finding, format_investigation


def _workspace():
    return {
        "cur": "NGN",
        "findings": pd.DataFrame([{
            "finding_id": "F-1", "finding_type": "Short delivery",
            "identified_exposure": 1250,
        }]),
        "evidence": pd.DataFrame([
            {"finding_id": "F-1", "po_id": "PO-1", "supplier_id": "SUP-1"},
            {"finding_id": "F-1", "po_id": "PO-2", "supplier_id": "SUP-2"},
            {"finding_id": "F-OTHER", "po_id": "PO-X", "supplier_id": "SUP-X"},
        ]),
        "supplemental_tables": {
            "purchase_orders": pd.DataFrame([
                {"po_id": "PO-1", "po_date": "2026-01-01"},
                {"po_id": "PO-2", "po_date": "2026-01-02"},
                {"po_id": "PO-X", "po_date": "2026-01-03"},
            ]),
            "invoices": pd.DataFrame([
                {"invoice_id": "INV-1", "po_id": "PO-1", "invoice_date": "2026-01-04"},
                {"invoice_id": "INV-X", "po_id": "PO-X", "invoice_date": "2026-01-05"},
            ]),
            "receipts": pd.DataFrame([
                {"receipt_id": "GRN-1", "po_id": "PO-1", "received_date": "2026-01-06"},
            ]),
            "contracts": pd.DataFrame([
                {"contract_id": "CTR-1", "supplier_id": "SUP-1", "contract_start_date": "2025-12-01"},
                {"contract_id": "CTR-X", "supplier_id": "SUP-X", "contract_start_date": "2025-12-02"},
            ]),
            "suppliers": pd.DataFrame([
                {"supplier_id": "SUP-1", "supplier_name": "Supplier One"},
                {"supplier_id": "SUP-X", "supplier_name": "Unrelated Supplier"},
            ]),
        },
    }


def test_investigation_joins_only_exact_finding_and_transaction_keys():
    result = investigate_finding(_workspace(), "F-1")
    assert result["status"] == "success"
    assert result["coverage"]["finding_evidence_rows"] == 2
    assert result["coverage"]["purchase_orders"] == 2
    assert result["coverage"]["linked_purchase_order_rows"] == 2
    assert result["coverage"]["linked_invoice_rows"] == 1
    assert result["coverage"]["linked_receipt_rows"] == 1
    assert result["coverage"]["linked_contract_rows"] == 2
    assert "INV-X" not in " ".join(result["references"]["invoices"])
    assert "PO-X" not in " ".join(result["references"]["purchase_orders"])
    assert "CTR-X" not in " ".join(result["references"]["contracts"])


def test_contracts_are_not_joined_by_supplier_name_when_supplier_id_missing():
    workspace = _workspace()
    workspace["evidence"] = pd.DataFrame([
        {"finding_id": "F-1", "po_id": "PO-1", "supplier": "Same Supplier"},
    ])
    workspace["supplemental_tables"]["contracts"] = pd.DataFrame([
        {"contract_id": "CTR-1", "supplier": "Same Supplier"},
    ])
    result = investigate_finding(workspace, "F-1")
    assert result["coverage"]["linked_contract_rows"] == 0
    assert any("shared supplier_id" in item for item in result["missing_evidence"])


def test_missing_source_tables_are_reported_not_treated_as_clean():
    workspace = _workspace()
    workspace["supplemental_tables"] = {}
    result = investigate_finding(workspace, "F-1")
    assert result["coverage"]["linked_invoice_rows"] == 0
    assert any("No invoice records table" in item for item in result["missing_evidence"])
    assert any("No goods-receipt records table" in item for item in result["missing_evidence"])


def test_unknown_or_duplicate_finding_id_does_not_choose_a_record():
    workspace = _workspace()
    assert investigate_finding(workspace, "F-404")["status"] == "insufficient_evidence"
    workspace["findings"] = pd.concat([workspace["findings"], workspace["findings"]], ignore_index=True)
    assert investigate_finding(workspace, "F-1")["status"] == "insufficient_evidence"


def test_chronology_uses_recorded_dates_and_formatter_states_limits():
    result = investigate_finding(_workspace(), "F-1")
    assert result["chronology"][0]["date"] == "2025-12-01"
    rendered = format_investigation(result)
    assert "Investigation limits" in rendered
    assert "not a confirmed loss" in rendered


def test_supplier_history_joins_only_on_exact_supplier_id():
    workspace = _workspace()
    workspace["supplemental_tables"]["supplier_history"] = pd.DataFrame([
        {"supplier_id": "SUP-1", "month": "2026-01", "delivery_score": 92},
        {"supplier_id": "SUP-2", "month": "2026-02", "delivery_score": 88},
        {"supplier_id": "SUP-X", "month": "2026-03", "delivery_score": 10},
    ])
    result = investigate_finding(workspace, "F-1")
    assert result["coverage"]["supplier_history_rows"] == 2
    refs = " ".join(result["references"]["supplier_history"])
    assert "SUP-1" in refs
    assert "SUP-2" in refs
    assert "SUP-X" not in refs


def test_supplier_history_without_supplier_id_is_reported_unlinked():
    workspace = _workspace()
    workspace["supplemental_tables"]["supplier_history"] = pd.DataFrame([
        {"supplier": "Supplier One", "month": "2026-01", "delivery_score": 92},
    ])
    result = investigate_finding(workspace, "F-1")
    assert result["coverage"]["supplier_history_rows"] == 0
    assert any("supplier history rows" in item for item in result["missing_evidence"])


def test_invoice_reconciliation_flags_duplicate_invoice_and_po_price_difference():
    workspace = _workspace()
    workspace["supplemental_tables"]["purchase_orders"] = pd.DataFrame([
        {"po_id": "PO-1", "supplier_id": "SUP-1", "currency": "NGN", "ordered_qty": 10, "po_unit_price": 100},
    ])
    workspace["supplemental_tables"]["invoices"] = pd.DataFrame([
        {"invoice_id": "I-1", "invoice_number": "DUP-1", "po_id": "PO-1", "supplier_id": "SUP-1", "currency": "NGN", "invoice_qty": 10, "invoice_unit_price": 110, "invoice_total": 1100},
        {"invoice_id": "I-2", "invoice_number": "DUP-1", "po_id": "PO-1", "supplier_id": "SUP-1", "currency": "NGN", "invoice_qty": 10, "invoice_unit_price": 110, "invoice_total": 1100},
    ])
    result = investigate_finding(workspace, "F-1")["invoice_reconciliation"]
    assert result["status"] == "review"
    assert result["duplicate_documents"][0]["identifier"] == "DUP-1"
    assert all(any("unit price differs" in issue for issue in row["issues"]) for row in result["checks"])


def test_invoice_currency_mismatch_withholds_price_comparison():
    workspace = _workspace()
    workspace["supplemental_tables"]["purchase_orders"] = pd.DataFrame([
        {"po_id": "PO-1", "supplier_id": "SUP-1", "currency": "NGN", "ordered_qty": 10, "po_unit_price": 100},
    ])
    workspace["supplemental_tables"]["invoices"] = pd.DataFrame([
        {"invoice_id": "I-1", "po_id": "PO-1", "supplier_id": "SUP-1", "currency": "USD", "invoice_qty": 10, "invoice_unit_price": 110, "invoice_total": 1100},
    ])
    result = investigate_finding(workspace, "F-1")["invoice_reconciliation"]
    issues = result["checks"][0]["issues"]
    assert any("Currency mismatch" in issue for issue in issues)
    assert not any("unit price differs" in issue for issue in issues)


def test_invoice_missing_currency_is_reported_as_unavailable():
    workspace = _workspace()
    workspace["supplemental_tables"]["purchase_orders"] = pd.DataFrame([
        {"po_id": "PO-1", "supplier_id": "SUP-1", "ordered_qty": 10, "po_unit_price": 100},
    ])
    workspace["supplemental_tables"]["invoices"] = pd.DataFrame([
        {"invoice_id": "I-1", "po_id": "PO-1", "supplier_id": "SUP-1", "invoice_qty": 10, "invoice_unit_price": 100, "invoice_total": 1000},
    ])
    issues = investigate_finding(workspace, "F-1")["invoice_reconciliation"]["checks"][0]["issues"]
    assert any("Currency comparison unavailable" in issue for issue in issues)
