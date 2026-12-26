import pandas as pd
from seepsight.receipt_quality import analyse_receipt_quality, format_receipt_quality


def test_explicit_rejected_status_is_flagged_with_receipt_reference():
    frame = pd.DataFrame([{"receipt_id":"GRN-1","po_id":"PO-1","quality_status":"Rejected","accepted_qty":6,"rejected_qty":4}])
    result = analyse_receipt_quality(frame)
    assert result["metrics"]["explicit_rejections"] == 1
    assert result["table"].iloc[0]["receipt_id"] == "GRN-1"
    assert result["table"].iloc[0]["rejected_qty"] == 4


def test_missing_status_does_not_infer_rejection_from_quantity():
    frame = pd.DataFrame([{"receipt_id":"GRN-2","rejected_qty":10}])
    result = analyse_receipt_quality(frame)
    assert result["metrics"]["missing_quality_status"] == 1
    assert result["table"].empty


def test_accepted_with_rejected_quantity_is_a_reconciliation_conflict():
    frame = pd.DataFrame([{"receipt_id":"GRN-3","quality_status":"Accepted","accepted_qty":5,"rejected_qty":2}])
    result = analyse_receipt_quality(frame)
    assert result["metrics"]["quantity_status_conflicts"] == 0
    assert result["table"].empty


def test_rejected_zero_quantity_is_explicitly_retained_for_review():
    frame = pd.DataFrame([{"receipt_id":"GRN-4","quality_status":"Rejected","accepted_qty":5,"rejected_qty":0}])
    result = analyse_receipt_quality(frame)
    assert result["metrics"]["explicit_rejections"] == 1
    assert result["metrics"]["quantity_status_conflicts"] == 1
    assert "quantity/status conflict" in result["table"].iloc[0]["review_reason"]


def test_negative_quantity_is_reported_as_invalid():
    frame = pd.DataFrame([{"receipt_id":"GRN-5","quality_status":"Rejected","rejected_qty":-1}])
    result = analyse_receipt_quality(frame)
    assert result["metrics"]["invalid_quantity_rows"] == 1


def test_summary_avoids_loss_claim():
    result = analyse_receipt_quality(pd.DataFrame([{"quality_status":"Rejected","rejected_qty":2}]))
    assert "not confirmed financial loss" in format_receipt_quality(result)
