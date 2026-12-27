import pandas as pd

from seepsight.financial_exposure_intelligence import analyse_financial_exposure


def test_sums_one_recorded_amount_per_unique_finding_and_currency():
    findings = pd.DataFrame([
        {"finding_id":"F1","potential_exposure":100,"currency":"NGN"},
        {"finding_id":"F2","potential_exposure":50,"currency":"NGN"},
        {"finding_id":"F3","potential_exposure":10,"currency":"USD"},
    ])
    result = analyse_financial_exposure(findings)
    ngn = result["table"].query("currency == 'NGN'").iloc[0]
    assert ngn["potential_exposure"] == 150
    assert result["metrics"]["valued_findings"] == 3


def test_duplicate_finding_ids_are_withheld_not_double_counted():
    findings = pd.DataFrame([
        {"finding_id":"F1","exposure":100,"currency":"NGN"},
        {"finding_id":"F1","exposure":100,"currency":"NGN"},
    ])
    result = analyse_financial_exposure(findings)
    assert result["table"].empty
    assert result["metrics"]["withheld"] == 2


def test_missing_amount_is_not_zero_exposure():
    findings = pd.DataFrame([{"finding_id":"F1","potential_exposure":None,"currency":"NGN"}])
    result = analyse_financial_exposure(findings)
    assert result["metrics"]["unvalued_findings"] == 1
    assert result["table"].empty


def test_missing_currency_or_negative_amount_is_withheld():
    findings = pd.DataFrame([
        {"finding_id":"F1","exposure":100,"currency":None},
        {"finding_id":"F2","exposure":-10,"currency":"NGN"},
    ])
    result = analyse_financial_exposure(findings)
    assert result["table"].empty
    assert result["metrics"]["withheld"] == 2


def test_legacy_leakage_fallback_is_used_without_double_counting_aliases():
    findings = pd.DataFrame([{"finding_id":"F1","leakage":25,"currency":"NGN"}])
    result = analyse_financial_exposure(findings)
    assert result["table"].iloc[0]["potential_exposure"] == 25


def test_potential_exposure_is_never_called_confirmed_loss():
    findings = pd.DataFrame([{"finding_id":"F1","exposure":25,"currency":"NGN"}])
    result = analyse_financial_exposure(findings)
    assert "not confirmed loss" in result["summary"]


def test_row_level_legacy_fallback_when_preferred_field_is_blank():
    findings = pd.DataFrame([{
        "finding_id":"F1","potential_exposure":None,"leakage":40,"currency":"NGN"
    }])
    result = analyse_financial_exposure(findings)
    assert result["table"].iloc[0]["potential_exposure"] == 40



def test_repeated_source_indexes_do_not_break_exposure_aggregation():
    findings = pd.DataFrame([
        {"finding_id": "F1", "potential_exposure": None, "leakage": 100, "currency": "NGN"},
        {"finding_id": "F2", "potential_exposure": 50, "currency": "NGN"},
    ], index=[2, 2])
    result = analyse_financial_exposure(findings)
    assert result["metrics"]["valued_findings"] == 2
    assert result["table"].iloc[0]["potential_exposure"] == 150



def test_finite_rows_whose_currency_total_overflows_are_withheld():
    findings = pd.DataFrame([
        {"finding_id": "F1", "potential_exposure": 1e308, "currency": "NGN"},
        {"finding_id": "F2", "potential_exposure": 1e308, "currency": "NGN"},
    ])
    result = analyse_financial_exposure(findings)
    row = result["table"].iloc[0]
    assert pd.isna(row["potential_exposure"])
    assert row["findings_with_recorded_exposure"] == 0
    assert row["withheld_rows"] == 2
    assert result["metrics"]["valued_findings"] == 0
    assert result["metrics"]["withheld"] == 2
    assert "exceeds the finite numeric range" in result["summary"]


def test_currency_total_overflow_is_withheld_instead_of_reported_as_infinity():
    findings = pd.DataFrame([
        {"finding_id": "F1", "potential_exposure": 1e308, "currency": "NGN"},
        {"finding_id": "F2", "potential_exposure": 1e308, "currency": "NGN"},
    ])
    result = analyse_financial_exposure(findings)
    row = result["table"].iloc[0]
    assert pd.isna(row["potential_exposure"])
    assert row["withheld_rows"] == 2
    assert result["metrics"]["valued_findings"] == 0
    assert result["metrics"]["withheld"] == 2
    assert "aggregate exceeds the finite numeric range" in result["summary"]
