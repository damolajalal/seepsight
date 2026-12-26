import pandas as pd

from seepsight.audit_evidence_pack import build_audit_evidence_pack


def test_pack_links_only_evidence_for_selected_finding_ids():
    findings = pd.DataFrame([
        {"finding_id":"F1","title":"Price variance","severity":"High"},
        {"finding_id":"F2","title":"Duplicate order","severity":"Medium"},
    ])
    evidence = pd.DataFrame([
        {"finding_id":"F1","po_id":"PO1","source_table":"purchase_orders"},
        {"finding_id":"F2","invoice_id":"INV2","source_table":"invoices"},
        {"finding_id":"OTHER","po_id":"PO9"},
    ])
    result = build_audit_evidence_pack(findings, evidence, finding_ids=["F1"])
    assert result["metrics"]["findings"] == 1
    assert result["metrics"]["linked_evidence_rows"] == 1
    assert result["evidence"].iloc[0]["evidence_reference"] == "PO1"


def test_missing_evidence_is_reported_as_gap_not_fabricated():
    findings = pd.DataFrame([{"finding_id":"F1"}, {"finding_id":"F2"}])
    evidence = pd.DataFrame([{"finding_id":"F1","source_record_id":"SRC1"}])
    result = build_audit_evidence_pack(findings, evidence)
    assert result["metrics"]["findings_without_evidence"] == 1
    assert result["gaps"].iloc[0]["finding_id"] == "F2"
    assert result["status"] == "partial"


def test_no_source_record_identifier_is_not_counted_as_evidence():
    findings = pd.DataFrame([{"finding_id":"F1"}])
    evidence = pd.DataFrame([{"finding_id":"F1","description":"Unlinked note"}])
    result = build_audit_evidence_pack(findings, evidence)
    assert result["metrics"]["linked_evidence_rows"] == 0
    assert result["status"] == "insufficient_evidence"


def test_invalid_finding_ids_are_rejected():
    result = build_audit_evidence_pack(pd.DataFrame([{"title":"No ID"}]), pd.DataFrame())
    assert result["status"] == "insufficient_evidence"
    assert result["metrics"]["findings"] == 0


def test_evidence_row_count_is_not_unique_po_count():
    findings = pd.DataFrame([{"finding_id":"F1"}])
    evidence = pd.DataFrame([
        {"finding_id":"F1","po_id":"PO1","evidence_id":"E1"},
        {"finding_id":"F1","po_id":"PO1","evidence_id":"E2"},
    ])
    result = build_audit_evidence_pack(findings, evidence)
    assert result["metrics"]["linked_evidence_rows"] == 2
    assert "not a count of unique purchase orders" in result["summary"]


def test_single_string_finding_id_is_treated_as_one_identifier():
    findings = pd.DataFrame([{"finding_id": "F1"}, {"finding_id": "F2"}])
    evidence = pd.DataFrame([
        {"finding_id": "F1", "po_id": "PO1"},
        {"finding_id": "F2", "po_id": "PO2"},
    ])
    result = build_audit_evidence_pack(findings, evidence, finding_ids="F1")
    assert result["metrics"]["findings"] == 1
    assert result["evidence"].iloc[0]["evidence_reference"] == "PO1"


def test_evidence_row_limit_must_be_a_bounded_positive_integer():
    findings = pd.DataFrame([{"finding_id": "F1"}])
    evidence = pd.DataFrame([{"finding_id": "F1", "po_id": "PO1"}])
    for value in (True, 0, -1, 5001, 1.5, "10"):
        try:
            build_audit_evidence_pack(findings, evidence, max_evidence_rows=value)
        except ValueError as exc:
            assert "between 1 and 5000" in str(exc)
        else:
            raise AssertionError(f"Invalid max_evidence_rows accepted: {value!r}")
