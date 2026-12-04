import pandas as pd

from seepsight.engine import onboard_tables


def _orders():
    return pd.DataFrame([{
        "po_id": "PO-Q-1",
        "supplier": "Quality Supplier Ltd",
        "po_date": "2026-06-01",
        "ordered_qty": 10,
        "po_unit_price": 25,
    }])


def test_rejected_receipt_quality_control_integrates_into_findings():
    result = onboard_tables({
        "orders": _orders(),
        "receipts": pd.DataFrame([{
            "receipt_id": "REC-Q-1",
            "po_id": "PO-Q-1",
            "supplier_id": "SUP-Q-1",
            "quality_status": "Rejected",
            "rejected_qty": 4,
            "accepted_qty": 6,
        }]),
    }, verbose=False, with_ml=False)

    findings = result["findings"]
    matches = findings[findings["finding_type"] == "Rejected or poor-quality receipt"]
    assert len(matches) == 1
    assert matches.iloc[0]["po_id"] == "PO-Q-1"
    assert "inspection report" in matches.iloc[0]["evidence"]
    assert matches.iloc[0]["leakage"] == 0


def test_receipt_without_explicit_quality_status_is_not_flagged():
    result = onboard_tables({
        "orders": _orders(),
        "receipts": pd.DataFrame([{
            "receipt_id": "REC-Q-2",
            "po_id": "PO-Q-1",
            "rejected_qty": 4,
            "accepted_qty": 6,
        }]),
    }, verbose=False, with_ml=False)

    assert "Rejected or poor-quality receipt" not in set(result["findings"]["finding_type"])



def test_rejected_requisition_purchase_control_integrates_into_findings():
    result = onboard_tables({
        "orders": pd.DataFrame([{
            "po_id": "PO-R-1",
            "supplier": "Requisition Supplier Ltd",
            "po_date": "2026-06-01",
            "ordered_qty": 5,
            "po_unit_price": 20,
            "requisition_id": "REQ-R-1",
        }]),
        "requisitions": pd.DataFrame([{
            "requisition_id": "REQ-R-1",
            "requisition_status": "Rejected",
        }]),
    }, verbose=False, with_ml=False)

    findings = result["findings"]
    matches = findings[findings["finding_type"] == "Purchase against rejected requisition"]
    assert len(matches) == 1
    assert matches.iloc[0]["po_id"] == "PO-R-1"
    assert "verify status chronology" in matches.iloc[0]["evidence"]
    assert matches.iloc[0]["leakage"] == 0
    assert result["quality"]["detectors"]["Purchases against rejected requisitions"] == "ready"


def test_ambiguous_requisition_status_does_not_create_finding():
    result = onboard_tables({
        "orders": pd.DataFrame([{
            "po_id": "PO-R-2",
            "supplier": "Requisition Supplier Ltd",
            "po_date": "2026-06-01",
            "ordered_qty": 5,
            "po_unit_price": 20,
            "requisition_id": "REQ-R-2",
        }]),
        "requisitions": pd.DataFrame([
            {"requisition_id": "REQ-R-2", "requisition_status": "Rejected"},
            {"requisition_id": "REQ-R-2", "requisition_status": "Approved"},
        ]),
    }, verbose=False, with_ml=False)

    assert "Purchase against rejected requisition" not in set(
        result["findings"]["finding_type"]
    )
