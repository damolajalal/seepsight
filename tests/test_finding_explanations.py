"""Tests for deterministic, evidence-aware finding explanations."""
import pandas as pd

from seepsight.finding_explanations import explain_finding, format_finding_explanation


def test_explanation_uses_exact_linked_evidence_references():
    finding = {
        "finding_id": "F-100", "finding_type": "Short delivery",
        "entity": "Northstar Supplies", "affected_orders": 2,
        "identified_exposure": 1250,
    }
    evidence = pd.DataFrame([
        {"finding_id": "F-100", "po_id": "PO-10", "receipt_id": "GRN-10"},
        {"finding_id": "F-100", "po_id": "PO-11", "receipt_id": "GRN-11"},
    ])
    result = explain_finding(finding, evidence, "NGN")
    assert result["signal_class"] == "Detected discrepancy"
    assert "PO-10" in result["evidence_references"][0]
    assert "GRN-11" in result["evidence_references"][1]
    assert "NGN 1,250.00" in result["potential_exposure"]
    assert "not a confirmed loss" in result["potential_exposure"]


def test_missing_evidence_and_exposure_are_not_described_as_zero_risk():
    result = explain_finding(
        {"finding_type": "Late delivery", "identified_exposure": None},
        pd.DataFrame(),
        "NGN",
    )
    assert result["evidence_strength"] == "Limited evidence"
    assert "Not quantified" in result["potential_exposure"]
    assert "does not establish zero financial impact" in result["potential_exposure"]
    assert result["evidence_references"] == []


def test_legacy_leakage_is_used_once_as_potential_exposure():
    result = explain_finding(
        {"finding_type": "Invoice price above PO price",
         "identified_exposure": float("nan"), "leakage": 500},
        pd.DataFrame([{"po_id": "PO-20"}]),
        "NGN",
    )
    assert "NGN 500.00" in result["potential_exposure"]
    assert "leakage" in result["potential_exposure"]


def test_non_finite_or_non_positive_exposure_is_not_reported_as_amount():
    for amount in (float("inf"), float("-inf"), 0, -10):
        result = explain_finding(
            {"finding_type": "Defective goods", "identified_exposure": amount},
            pd.DataFrame(),
            "NGN",
        )
        assert "Not quantified" in result["potential_exposure"]


def test_explanation_does_not_invent_cause_and_recommends_proportionate_check():
    result = explain_finding(
        {"finding_type": "Invoice price above PO price"},
        pd.DataFrame([{"po_id": "PO-30"}]),
    )
    assert any("do not establish intent" in item for item in result["unknowns"])
    assert "approved price amendment" in result["recommended_next_check"]
    rendered = format_finding_explanation(result)
    assert "What happened" in rendered
    assert "What remains unknown" in rendered
