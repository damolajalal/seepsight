import pandas as pd

from seepsight.control_detectors import (
    detect_purchases_against_rejected_requisitions,
)


def test_flags_only_orders_linked_to_explicitly_rejected_requisitions():
    orders = pd.DataFrame([
        {"po_id": "PO-1", "requisition_id": "REQ-1", "supplier": "North"},
        {"po_id": "PO-2", "requisition_id": "REQ-2", "supplier": "South"},
        {"po_id": "PO-3", "requisition_id": "REQ-3", "supplier": "East"},
    ])
    requisitions = pd.DataFrame([
        {"requisition_id": "REQ-1", "requisition_status": "Rejected"},
        {"requisition_id": "REQ-2", "requisition_status": "Approved"},
        {"requisition_id": "REQ-3", "requisition_status": "Pending"},
    ])

    findings = detect_purchases_against_rejected_requisitions(orders, requisitions)

    assert findings["po_id"].tolist() == ["PO-1"]
    assert findings.iloc[0]["requisition_status"] == "rejected"
    assert "verify status chronology" in findings.iloc[0]["evidence"]


def test_ignores_missing_or_ambiguous_requisition_status():
    orders = pd.DataFrame([
        {"po_id": "PO-1", "requisition_id": "REQ-1"},
        {"po_id": "PO-2", "requisition_id": "REQ-2"},
    ])
    requisitions = pd.DataFrame([
        {"requisition_id": "REQ-1", "requisition_status": "Rejected"},
        {"requisition_id": "REQ-1", "requisition_status": "Approved"},
        {"requisition_id": "REQ-2", "requisition_status": None},
    ])

    findings = detect_purchases_against_rejected_requisitions(orders, requisitions)

    assert findings.empty


def test_repeated_requisition_lines_with_consistent_rejection_are_supported():
    orders = pd.DataFrame([
        {"po_id": "PO-1", "requisition_id": "REQ-1"},
    ])
    requisitions = pd.DataFrame([
        {"requisition_id": "REQ-1", "requisition_status": "Declined"},
        {"requisition_id": "REQ-1", "requisition_status": " declined "},
    ])

    findings = detect_purchases_against_rejected_requisitions(orders, requisitions)

    assert findings["po_id"].tolist() == ["PO-1"]
    assert findings.iloc[0]["requisition_status"] == "declined"
