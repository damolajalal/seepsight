import pandas as pd
from seepsight.purchase_splitting import detect_purchase_splitting, format_purchase_splitting


def sample():
    return pd.DataFrame([
        {"po_id":"PO-1","po_date":"2026-12-01","supplier_id":"S1","supplier":"Alpha","currency":"NGN","po_total_amount":850,"approval_limit":1000},
        {"po_id":"PO-2","po_date":"2026-12-04","supplier_id":"S1","supplier":"Alpha","currency":"NGN","po_total_amount":900,"approval_limit":1000},
        {"po_id":"PO-3","po_date":"2026-12-05","supplier_id":"S2","supplier":"Beta","currency":"NGN","po_total_amount":900,"approval_limit":1000},
    ])


def test_detects_related_below_threshold_orders_that_collectively_cross_limit():
    result=detect_purchase_splitting(sample())
    assert result["candidate_count"]==1
    row=result["candidates"].iloc[0]
    assert row["supplier_id"]=="S1"
    assert set(row["po_ids"])=={"PO-1","PO-2"}
    assert row["aggregate_amount"]=="1750"
    assert row["approval_threshold"]=="1000"
    assert "not proof" in " ".join(result["limitations"])


def test_requires_explicit_threshold_and_core_evidence():
    data=sample().drop(columns=["approval_limit"])
    result=detect_purchase_splitting(data)
    assert result["status"]=="insufficient_data"
    assert result["candidate_count"]==0


def test_never_combines_different_suppliers_currencies_or_thresholds():
    data=sample()
    data.loc[1,"currency"]="USD"
    result=detect_purchase_splitting(data)
    assert result["candidate_count"]==0
    data.loc[1,"currency"]="NGN"
    data.loc[1,"approval_limit"]=2000
    assert detect_purchase_splitting(data)["candidate_count"]==0


def test_excludes_orders_outside_window_and_orders_at_or_above_limit():
    data=sample().iloc[:2].copy()
    data.loc[1,"po_date"]="2026-12-20"
    assert detect_purchase_splitting(data)["candidate_count"]==0
    data.loc[1,"po_date"]="2026-12-04"
    data.loc[1,"po_total_amount"]=1000
    assert detect_purchase_splitting(data)["candidate_count"]==0


def test_missing_or_invalid_fields_are_unresolved_not_zero():
    data=sample()
    data.loc[0,"po_date"]=None
    result=detect_purchase_splitting(data)
    assert result["candidate_count"]==0
    assert result["insufficient_reasons"]


def test_formatter_labels_aggregate_as_order_value_not_exposure():
    result=detect_purchase_splitting(sample())
    rendered=format_purchase_splitting(result)
    assert "combined order value" in rendered
    assert "not proof of deliberate" in rendered


def test_rejects_invalid_configuration():
    import unittest
    with unittest.TestCase().assertRaises(ValueError):
        detect_purchase_splitting(sample(),window_days=0)
    with unittest.TestCase().assertRaises(ValueError):
        detect_purchase_splitting(sample(),proximity_ratio=1)
