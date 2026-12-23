from seepsight.price_intelligence import compare_quote


def history():
    return [
        {"price_record_id": "p1", "item": "Maize", "unit": "bag", "currency": "NGN", "price": "100", "observed_on": "2026-01-01", "supplier": "A"},
        {"price_record_id": "p2", "item": "maize", "unit": "bag", "currency": "NGN", "price": "102", "observed_on": "2026-02-01", "supplier": "B"},
        {"price_record_id": "p3", "item": "Maize", "unit": "bag", "currency": "NGN", "price": "98", "observed_on": "2026-03-01", "supplier": "C"},
        {"price_record_id": "p4", "item": "Maize", "unit": "bag", "currency": "USD", "price": "10", "observed_on": "2026-04-01"},
        {"price_record_id": "p5", "item": "Maize", "unit": "tonne", "currency": "NGN", "price": "900", "observed_on": "2026-04-01"},
        {"price_record_id": "p6", "item": "Rice", "unit": "bag", "currency": "NGN", "price": "80", "observed_on": "2026-04-01"},
    ]


def test_quote_is_compared_with_median_of_exact_compatible_history():
    result = compare_quote("MAIZE", "bag", "ngn", "120", history())
    assert result["status"] == "high"
    assert result["historical_median"] == "100"
    assert result["difference_percent"] == "20.00"
    assert result["historical_record_count"] == 3
    assert [row["price_record_id"] for row in result["evidence"]] == ["p1", "p2", "p3"]


def test_low_and_fair_classifications_use_configured_tolerance():
    assert compare_quote("Maize", "bag", "NGN", "90", history())["status"] == "low"
    assert compare_quote("Maize", "bag", "NGN", "104", history())["status"] == "fair"


def test_insufficient_history_is_explicit_and_does_not_guess():
    result = compare_quote("Maize", "bag", "NGN", "120", history()[:2])
    assert result["status"] == "insufficient_data"
    assert result["historical_median"] is None
    assert "At least 3" in result["reason"]


def test_incompatible_currency_and_unit_records_are_not_compared():
    result = compare_quote("Maize", "bag", "NGN", "120", history()[2:])
    assert result["status"] == "insufficient_data"
    assert result["historical_record_count"] == 1


def test_invalid_quote_and_missing_comparison_context_are_rejected():
    import pytest

    with pytest.raises(ValueError, match="positive finite"):
        compare_quote("Maize", "bag", "NGN", "0", history())
    with pytest.raises(ValueError, match="Item, unit"):
        compare_quote("", "bag", "NGN", "120", history())


def test_malformed_history_rows_are_ignored_not_used_as_evidence():
    records = history()[:3] + [
        {"item": "Maize", "unit": "bag", "currency": "NGN", "price": "NaN", "observed_on": "2026-04-01"},
        {"item": "Maize", "unit": "bag", "currency": "NGN", "price": "100", "observed_on": "not-a-date"},
    ]
    result = compare_quote("Maize", "bag", "NGN", "100", records)
    assert result["status"] == "fair"
    assert result["historical_record_count"] == 3
