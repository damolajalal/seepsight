"""Regression tests for delivery-status consistency rules."""

import pandas as pd

from seepsight.engine import DEFAULT_CONFIG, detect


def _detect(rows):
    ledger = pd.DataFrame(rows)
    return detect(ledger, {**DEFAULT_CONFIG, "as_of_date": "2026-12-24"})


def _types(findings):
    return set(findings.get("finding_type", pd.Series(dtype=str)).tolist())


def test_pending_order_with_receipt_evidence_is_flagged():
    findings = _detect([{
        "po_id": "PO-1", "supplier": "A", "ordered_qty": 10,
        "received_qty": 10, "received_date": "2026-01-10", "po_status": "Pending",
    }])
    assert "Delivery status inconsistency" in _types(findings)


def test_delivered_order_with_short_recorded_receipt_is_flagged():
    findings = _detect([{
        "po_id": "PO-2", "supplier": "A", "ordered_qty": 10,
        "received_qty": 7, "received_date": "2026-01-10", "po_status": "Delivered",
    }])
    assert "Delivery status inconsistency" in _types(findings)


def test_partial_order_fully_received_is_flagged():
    findings = _detect([{
        "po_id": "PO-3", "supplier": "A", "ordered_qty": 10,
        "received_qty": 10, "received_date": "2026-01-10", "po_status": "Partially received",
    }])
    assert "Delivery status inconsistency" in _types(findings)


def test_pending_order_without_receipt_evidence_is_not_flagged_as_inconsistent():
    findings = _detect([{
        "po_id": "PO-4", "supplier": "A", "ordered_qty": 10,
        "received_qty": None, "received_date": None, "po_status": "Pending",
    }])
    assert "Delivery status inconsistency" not in _types(findings)


def test_cancelled_order_without_receipt_evidence_is_not_flagged():
    findings = _detect([{
        "po_id": "PO-5", "supplier": "A", "ordered_qty": 10,
        "received_qty": 0, "received_date": None, "po_status": "Cancelled",
    }])
    assert "Delivery status inconsistency" not in _types(findings)


def test_overdue_order_without_receipt_is_not_misreported_as_late_delivery():
    findings = _detect([{
        "po_id": "PO-6", "supplier": "A",
        "promised_date": "2026-01-10",
        "received_date": None,
    }])

    types = _types(findings)
    assert "Overdue order awaiting receipt confirmation" in types
    assert "Late delivery" not in types
    evidence = findings.loc[
        findings["finding_type"] == "Overdue order awaiting receipt confirmation", "evidence"
    ].iloc[0]
    assert "lateness is unconfirmed" in evidence


def test_late_delivery_requires_and_uses_recorded_receipt_date():
    findings = _detect([{
        "po_id": "PO-7", "supplier": "A",
        "promised_date": "2026-01-10",
        "received_date": "2026-01-15",
        "days_late": 5,
    }])

    late = findings[findings["finding_type"] == "Late delivery"]
    assert len(late) == 1
    assert "5 day(s)" in late.iloc[0]["evidence"]
