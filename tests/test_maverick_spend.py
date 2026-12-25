import pandas as pd
from seepsight.maverick_spend import analyse_maverick_spend, format_maverick_spend


def test_only_explicit_nonapproved_supplier_status_is_flagged():
    orders=pd.DataFrame([{"po_id":"P1","supplier_id":"S1"},{"po_id":"P2","supplier_id":"S2"},{"po_id":"P3","supplier_id":"S3"}])
    suppliers=pd.DataFrame([{"supplier_id":"S1","supplier_status":"Suspended"},{"supplier_id":"S2","supplier_status":"Approved"},{"supplier_id":"S3","supplier_status":"Pending"}])
    result=analyse_maverick_spend(orders,suppliers)
    assert result["candidate_count"]==1
    assert result["candidates"].iloc[0]["po_id"]=="P1"
    assert "Pending" in " ".join(result["insufficient_reasons"])


def test_absent_supplier_master_is_not_a_breach():
    result=analyse_maverick_spend(pd.DataFrame([{"po_id":"P1","supplier_id":"S1"}]))
    assert result["status"]=="no_supported_exceptions"
    assert result["candidate_count"]==0


def test_contract_absence_requires_explicit_policy_and_complete_register():
    orders=pd.DataFrame([{"po_id":"P1","supplier_id":"S1","contract_required":True}])
    result=analyse_maverick_spend(orders,contract_register_complete=False)
    assert result["candidate_count"]==0
    assert "completeness is not confirmed" in " ".join(result["insufficient_reasons"])
    result=analyse_maverick_spend(orders,contract_register_complete=True)
    assert result["candidate_count"]==1


def test_contracts_join_only_by_exact_supplier_ids():
    orders=pd.DataFrame([{"po_id":"P1","supplier_id":"S1","contract_id":"C1","contract_required":True},
                         {"po_id":"P2","supplier_id":"S2","contract_id":"C2","contract_required":True},
                         {"po_id":"P3","supplier_id":"S3","contract_id":"C3","contract_required":True}])
    contracts=pd.DataFrame([{"contract_id":"C1","supplier_id":"S1"},{"contract_id":"C2","supplier_id":"S9"}])
    result=analyse_maverick_spend(orders,contracts=contracts,contract_register_complete=True)
    assert set(result["candidates"]["po_id"])=={"P2","P3"}


def test_conflicting_master_keys_are_unresolved_not_guessed():
    orders=pd.DataFrame([{"po_id":"P1","supplier_id":"S1"},{"po_id":"P2","supplier_id":"S2","contract_id":"C1","contract_required":True}])
    suppliers=pd.DataFrame([{"supplier_id":"S1","supplier_status":"Approved"},{"supplier_id":"S1","supplier_status":"Suspended"}])
    contracts=pd.DataFrame([{"contract_id":"C1","supplier_id":"S2"},{"contract_id":"C1","supplier_id":"S3"}])
    result=analyse_maverick_spend(orders,suppliers,contracts,contract_register_complete=True)
    assert result["candidate_count"]==0
    assert len(result["insufficient_reasons"])==2


def test_missing_foreign_keys_remain_unresolved():
    result=analyse_maverick_spend(pd.DataFrame([{"po_id":"","supplier_id":"S1"},{"po_id":"P2","supplier_id":None}]))
    assert result["status"]=="insufficient_data"
    assert result["candidate_count"]==0


def test_formatter_does_not_claim_savings_or_confirmed_loss():
    result=analyse_maverick_spend(pd.DataFrame([{"po_id":"P1","supplier_id":"S1"}]))
    rendered=format_maverick_spend(result)
    assert "No maverick-spend exception" in rendered
    assert "No financial exposure or savings is estimated." in rendered
