import pandas as pd

from seepsight.decision_simulator import (
    simulate_procurement_decisions, format_procurement_decisions,
)


def scenarios():
    return pd.DataFrame([
        {"scenario": "Baseline", "product_id": "P1", "quantity": 10, "unit_price": 5, "currency": "NGN", "unit": "pcs", "lead_time_days": 8},
        {"scenario": "Alternative A", "product_id": "P1", "quantity": 10, "unit_price": 4, "currency": "NGN", "unit": "pcs", "lead_time_days": 6},
    ])


def test_compares_explicit_alternative_with_baseline():
    result = simulate_procurement_decisions(scenarios())
    row = result["table"].iloc[0]
    assert row["estimated_total"] == 40
    assert row["baseline_total"] == 50
    assert row["difference_vs_baseline"] == -10
    assert result["metrics"]["comparable_scenarios"] == 1


def test_currency_mismatch_withholds_financial_comparison():
    frame = scenarios()
    frame.loc[1, "currency"] = "USD"
    result = simulate_procurement_decisions(frame)
    assert pd.isna(result["table"].iloc[0]["difference_vs_baseline"])
    assert result["metrics"]["incomparable_scenarios"] == 1


def test_unit_mismatch_withholds_financial_comparison():
    frame = scenarios()
    frame.loc[1, "unit"] = "carton"
    result = simulate_procurement_decisions(frame)
    assert pd.isna(result["table"].iloc[0]["estimated_total"])


def test_missing_unique_baseline_is_not_inferred():
    frame = scenarios().iloc[[1]].copy()
    result = simulate_procurement_decisions(frame)
    assert result["table"].empty
    assert result["metrics"]["incomparable_scenarios"] == 1


def test_invalid_values_are_excluded():
    frame = scenarios()
    frame.loc[1, "unit_price"] = -1
    result = simulate_procurement_decisions(frame)
    assert result["metrics"]["invalid_scenarios"] == 1
    assert result["table"].empty


def test_summary_does_not_claim_confirmed_savings():
    result = simulate_procurement_decisions(scenarios())
    assert "not confirmed savings" in format_procurement_decisions(result)
