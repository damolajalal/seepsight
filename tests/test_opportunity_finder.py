import pandas as pd

from seepsight.opportunity_finder import find_procurement_opportunities, format_opportunities


def test_finder_identifies_unique_review_opportunities_and_exact_evidence():
    workspace = {
        "cur": "NGN",
        "findings": pd.DataFrame([
            {"finding_id": "F-1", "finding_type": "Invoice price above PO price", "severity": "High", "identified_exposure": 500},
            {"finding_id": "F-1", "finding_type": "Invoice price above PO price", "severity": "High", "identified_exposure": 500},
            {"finding_id": "F-2", "finding_type": "Short delivery", "severity": "Medium"},
        ]),
        "evidence": pd.DataFrame([
            {"finding_id": "F-1", "po_id": "PO-1", "invoice_id": "INV-1"},
            {"finding_id": "F-2", "po_id": "PO-2"},
            {"finding_id": "OTHER", "po_id": "PO-OTHER"},
        ]),
    }
    result = find_procurement_opportunities(workspace)
    assert result["metrics"]["candidate_count"] == 2
    assert result["metrics"]["recorded_potential_exposure"] is None  # one candidate has no quantified value
    assert result["metrics"]["estimated_savings"] is None
    first = next(item for item in result["opportunities"] if item["finding_id"] == "F-1")
    assert first["evidence_references"] == ["PO-1", "INV-1"]
    assert "not confirmed loss" in first["financial_interpretation"]
    rendered = format_opportunities(result)
    assert "Estimated savings: not calculated" in rendered
    assert "PO-OTHER" not in rendered


def test_no_findings_or_missing_ids_fail_closed():
    assert find_procurement_opportunities({})["status"] == "insufficient_evidence"
    result = find_procurement_opportunities({"findings": pd.DataFrame([{"finding_type": "Price"}])})
    assert result["status"] == "insufficient_evidence"
    assert result["opportunities"] == []


def test_missing_exposure_is_not_zero_and_not_a_savings_estimate():
    result = find_procurement_opportunities({
        "findings": pd.DataFrame([{"finding_id": "F-1", "finding_type": "Price variance"}])
    })
    item = result["opportunities"][0]
    assert item["recorded_potential_exposure"] is None
    assert "not quantified" in item["financial_interpretation"]
    assert result["metrics"]["estimated_savings"] is None


def test_non_finite_and_non_positive_exposure_is_excluded():
    result = find_procurement_opportunities({
        "findings": pd.DataFrame([
            {"finding_id": "F-1", "finding_type": "Price variance", "identified_exposure": float("inf")},
            {"finding_id": "F-2", "finding_type": "Short delivery", "identified_exposure": -10},
            {"finding_id": "F-3", "finding_type": "Contract price violation", "identified_exposure": 250},
        ])
    })
    item = next(item for item in result["opportunities"] if item["finding_id"] == "F-3")
    assert item["recorded_potential_exposure"] == 250
    assert result["metrics"]["recorded_potential_exposure"] is None


def test_limit_is_validated():
    import pytest
    with pytest.raises(ValueError):
        find_procurement_opportunities({}, limit=0)



def test_shared_transaction_evidence_prevents_exposure_double_counting():
    result = find_procurement_opportunities({
        "findings": pd.DataFrame([
            {"finding_id": "F-1", "finding_type": "Price variance", "identified_exposure": 100},
            {"finding_id": "F-2", "finding_type": "Short delivery", "identified_exposure": 200},
        ]),
        "evidence": pd.DataFrame([
            {"finding_id": "F-1", "po_id": "PO-SHARED"},
            {"finding_id": "F-2", "po_id": "PO-SHARED"},
        ]),
    })
    assert result["metrics"]["recorded_potential_exposure"] is None
    assert result["metrics"]["estimated_savings"] is None


def test_disjoint_fully_evidenced_candidates_can_show_recorded_exposure_total():
    result = find_procurement_opportunities({
        "findings": pd.DataFrame([
            {"finding_id": "F-1", "finding_type": "Price variance", "identified_exposure": 100},
            {"finding_id": "F-2", "finding_type": "Short delivery", "identified_exposure": 200},
        ]),
        "evidence": pd.DataFrame([
            {"finding_id": "F-1", "po_id": "PO-1"},
            {"finding_id": "F-2", "po_id": "PO-2"},
        ]),
    })
    assert result["metrics"]["recorded_potential_exposure"] == 300
