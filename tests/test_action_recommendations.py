import pandas as pd
from seepsight.action_recommendations import recommend_actions, format_recommendations


def _workspace():
    return {
        "findings": pd.DataFrame([{"finding_id":"F-101","finding_type":"price_variance","severity":"high","identified_exposure":1250}]),
        "evidence": pd.DataFrame([
            {"finding_id":"F-101","po_id":"PO-1","invoice_id":"INV-1","supplier_id":"SUP-1"},
            {"finding_id":"OTHER","po_id":"PO-OTHER"},
        ]),
    }


def test_recommendation_uses_exact_evidence_and_requires_approval():
    result = recommend_actions(_workspace(), "F-101")
    item = result["recommendations"][0]
    assert item["evidence_references"] == ["PO-1","INV-1","SUP-1"]
    assert item["approval_required"] is True
    assert item["execution_status"] == "recommendation_only"
    assert "not a confirmed loss" in item["impact"]


def test_missing_exposure_is_not_reported_as_zero():
    ws = _workspace()
    ws["findings"].loc[0,"identified_exposure"] = None
    assert "not quantified" in recommend_actions(ws,"F-101")["recommendations"][0]["impact"]


def test_ambiguous_finding_id_fails_closed():
    ws = _workspace()
    ws["findings"] = pd.concat([ws["findings"],ws["findings"]],ignore_index=True)
    result = recommend_actions(ws,"F-101")
    assert result["status"] == "insufficient_evidence"
    assert result["recommendations"] == []


def test_formatter_says_no_action_taken():
    rendered = format_recommendations(recommend_actions(_workspace(),"F-101"))
    assert "no action has been taken" in rendered
    assert "Approval required" in rendered
