import pandas as pd

from seepsight.engine import _multi_table_control_findings, _supplemental_control_readiness


def _tables(matrix):
    return {
        "orders": pd.DataFrame([{
            "po_id": "PO-100", "po_total_amount": 1250.0, "currency": "USD",
            "supplier": "Supplier A",
        }]),
        "approvals": pd.DataFrame([{
            "po_id": "PO-100", "approval_stage": "Finance",
        }]),
        "approval_limits": matrix,
    }


def test_explicit_authority_matrix_produces_review_finding_for_over_limit_po():
    tables = _tables(pd.DataFrame([{
        "approval_level": "Finance", "max_amount": 1000.0, "currency": "USD",
    }]))
    readiness = _supplemental_control_readiness(tables)
    findings, warnings = _multi_table_control_findings(tables, {"orders": tables["orders"]}, {})
    matches = findings[findings["finding_type"] == "Approval limit exceeded - review required"]
    assert readiness["Approval limit monitoring"] == "ready"
    assert len(matches) == 1
    assert matches.iloc[0]["po_id"] == "PO-100"
    assert matches.iloc[0]["review_amount"] == 1250.0
    assert matches.iloc[0]["leakage"] == 0.0
    assert "not proof of unauthorised purchasing" in matches.iloc[0]["evidence"].casefold()


def test_ambiguous_authority_matrix_does_not_create_finding():
    tables = _tables(pd.DataFrame([
        {"approval_level": "Finance", "max_amount": 1000.0, "currency": "USD"},
        {"approval_level": "Finance", "max_amount": 1500.0, "currency": "USD"},
    ]))
    findings, _ = _multi_table_control_findings(tables, {"orders": tables["orders"]}, {})
    assert findings[findings["finding_type"] == "Approval limit exceeded - review required"].empty


def test_missing_authority_matrix_is_not_ready_and_creates_no_finding():
    tables = _tables(pd.DataFrame())
    readiness = _supplemental_control_readiness(tables)
    findings, _ = _multi_table_control_findings(tables, {"orders": tables["orders"]}, {})
    assert readiness["Approval limit monitoring"].startswith("skipped -")
    assert findings[findings["finding_type"] == "Approval limit exceeded - review required"].empty


def test_currency_mismatch_does_not_create_approval_limit_finding():
    tables = _tables(pd.DataFrame([{
        "approval_level": "Finance", "max_amount": 1000.0, "currency": "EUR",
    }]))
    findings, _ = _multi_table_control_findings(tables, {"orders": tables["orders"]}, {})
    assert findings[findings["finding_type"] == "Approval limit exceeded - review required"].empty


def test_repeated_inline_authority_rows_are_deduplicated():
    from seepsight.engine import _extract_inline_procurement_tables

    wide = pd.DataFrame([
        {"po_id": "PO-1", "approval_event_id": "EV-1", "approval_stage": "Finance", "approval_level": "Finance", "max_amount": 1000, "currency": "USD"},
        {"po_id": "PO-2", "approval_event_id": "EV-2", "approval_stage": "Finance", "approval_level": "Finance", "max_amount": 1000, "currency": "USD"},
    ])
    tables = _extract_inline_procurement_tables(wide)
    assert "approval_limits" in tables
    assert len(tables["approval_limits"]) == 1
