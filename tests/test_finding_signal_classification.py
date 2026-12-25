"""Tests for conservative finding signal classification."""

import pandas as pd

from seepsight.finding_signals import (
    DATA_QUALITY_EXCEPTION,
    DETECTED_DISCREPANCY,
    SUSPECTED_RISK_PATTERN,
    UNCLASSIFIED_SIGNAL,
    add_finding_signal_class,
    classify_finding_signal,
    prioritise_findings,
)


def test_recorded_price_and_quantity_comparisons_are_detected_discrepancies():
    assert classify_finding_signal("Invoice price above PO price") == DETECTED_DISCREPANCY
    assert classify_finding_signal("Short delivery") == DETECTED_DISCREPANCY
    assert classify_finding_signal("Defective goods") == DETECTED_DISCREPANCY


def test_statistical_and_duplicate_candidates_are_suspected_patterns():
    assert classify_finding_signal("Statistical unit-price outlier") == SUSPECTED_RISK_PATTERN
    assert classify_finding_signal("Supplier performance decline") == SUSPECTED_RISK_PATTERN
    assert classify_finding_signal("Duplicate invoice") == SUSPECTED_RISK_PATTERN


def test_missing_or_conflicting_source_records_are_data_quality_exceptions():
    assert classify_finding_signal("Missing defect information") == DATA_QUALITY_EXCEPTION
    assert classify_finding_signal("Delivery status inconsistency") == DATA_QUALITY_EXCEPTION
    assert classify_finding_signal("Invalid delivery date sequence") == DATA_QUALITY_EXCEPTION


def test_unknown_finding_type_is_not_guessed_into_a_risk_class():
    assert classify_finding_signal("New detector family") == UNCLASSIFIED_SIGNAL


def test_missing_finding_type_is_unclassified():
    assert classify_finding_signal(pd.NA) == UNCLASSIFIED_SIGNAL


def test_dataframe_classification_preserves_original_records():
    source = pd.DataFrame({"finding_type": ["Defective goods", "Duplicate invoice"]})
    result = add_finding_signal_class(source)
    assert "signal_class" not in source.columns
    assert result["signal_class"].tolist() == [
        DETECTED_DISCREPANCY,
        SUSPECTED_RISK_PATTERN,
    ]



def test_prioritisation_places_high_severity_before_larger_low_severity_amounts():
    findings = pd.DataFrame([
        {"finding_id": "F1", "severity": "Low", "leakage": 900000},
        {"finding_id": "F2", "severity": "High", "leakage": 0},
        {"finding_id": "F3", "severity": "Medium", "leakage": 1000},
        {"finding_id": "F4", "severity": "High", "leakage": 200},
    ])
    ordered = prioritise_findings(findings)
    assert ordered["finding_id"].tolist() == ["F4", "F2", "F3", "F1"]


def test_prioritisation_does_not_double_count_exposure_aliases():
    findings = pd.DataFrame([
        {"finding_id": "F1", "severity": "High", "identified_exposure": 100, "leakage": 100},
        {"finding_id": "F2", "severity": "High", "identified_exposure": None, "leakage": 150},
    ])
    ordered = prioritise_findings(findings)
    assert ordered["finding_id"].tolist() == ["F2", "F1"]



def test_prioritisation_uses_legacy_leakage_when_preferred_field_is_absent():
    findings = pd.DataFrame([
        {"finding_id": "F1", "severity": "High", "leakage": 75},
        {"finding_id": "F2", "severity": "High", "leakage": 200},
    ])
    ordered = prioritise_findings(findings)
    assert ordered["finding_id"].tolist() == ["F2", "F1"]
