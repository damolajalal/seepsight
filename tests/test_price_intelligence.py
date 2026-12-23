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
    assert all(row["source_type"] == "unspecified" for row in result["evidence"])


def test_quote_comparison_can_isolate_purchase_order_benchmarks():
    records = [
        {"item": "Maize", "unit": "bag", "currency": "NGN", "price": "100", "observed_on": "2026-01-01", "source_type": "purchase_order"},
        {"item": "Maize", "unit": "bag", "currency": "NGN", "price": "102", "observed_on": "2026-02-01", "source_type": "purchase_order"},
        {"item": "Maize", "unit": "bag", "currency": "NGN", "price": "98", "observed_on": "2026-03-01", "source_type": "purchase_order"},
        {"item": "Maize", "unit": "bag", "currency": "NGN", "price": "150", "observed_on": "2026-04-01", "source_type": "market_reference"},
    ]
    result = compare_quote("Maize", "bag", "NGN", "120", records, source_type="purchase_order")
    assert result["historical_record_count"] == 3
    assert result["source_type"] == "purchase_order"
    assert all(row["source_type"] == "purchase_order" for row in result["evidence"])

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


from seepsight.price_intelligence import build_price_trends


def _monthly_history(prices, item="Maize", unit="bag", currency="NGN"):
    return [
        {
            "price_record_id": f"record-{index}",
            "item": item,
            "unit": unit,
            "currency": currency,
            "price": str(price),
            "observed_on": f"2026-{index:02d}-15",
            "source_type": "purchase_order",
        }
        for index, price in enumerate(prices, start=1)
    ]


def test_monthly_price_trends_flag_rising_prices_with_three_periods():
    trends = build_price_trends(_monthly_history([100, 108, 115]))
    assert len(trends) == 1
    assert trends[0]["status"] == "rising"
    assert trends[0]["change_percent"] == "15.00"
    assert [month["month"] for month in trends[0]["months"]] == [
        "2026-01", "2026-02", "2026-03"
    ]


def test_monthly_price_trends_flag_falling_and_stable_prices():
    falling = build_price_trends(_monthly_history([120, 110, 100]))[0]
    stable = build_price_trends(_monthly_history([100, 102, 101]))[0]
    assert falling["status"] == "falling"
    assert stable["status"] == "stable"


def test_monthly_price_trends_require_three_periods_for_alerts():
    trend = build_price_trends(_monthly_history([100, 130]))[0]
    assert trend["status"] == "limited_history"
    assert "at least 3" in trend["reason"]


def test_monthly_price_trends_never_mix_units_or_currencies():
    records = (
        _monthly_history([100, 110, 120])
        + _monthly_history([10, 11, 12], unit="tonne")
        + _monthly_history([90, 95, 100], currency="USD")
    )
    trends = build_price_trends(records)
    assert len(trends) == 3
    assert {(row["unit"], row["currency"]) for row in trends} == {
        ("bag", "NGN"), ("tonne", "NGN"), ("bag", "USD")
    }


def test_monthly_price_trends_keep_different_source_types_separate():
    records = (
        _monthly_history([100, 110, 120], item="Maize")
        + [
            {
                "price_record_id": f"market-{index}",
                "item": "Maize", "unit": "bag", "currency": "NGN",
                "price": str(price),
                "observed_on": f"2026-{index:02d}-20",
                "source_type": "market_reference",
            }
            for index, price in enumerate([150, 130, 110], start=1)
        ]
    )
    trends = build_price_trends(records)
    assert len(trends) == 2
    by_source = {row["source_type"]: row for row in trends}
    assert by_source["purchase_order"]["status"] == "rising"
    assert by_source["market_reference"]["status"] == "falling"


def test_monthly_price_trends_use_monthly_medians_and_ignore_bad_rows():
    records = _monthly_history([100, 110, 120])
    records.extend([
        {"item": "Maize", "unit": "bag", "currency": "NGN",
         "price": "300", "observed_on": "2026-01-20", "source_type": "purchase_order"},
        {"item": "Maize", "unit": "bag", "currency": "NGN",
         "price": "NaN", "observed_on": "2026-02-20"},
    ])
    trend = build_price_trends(records)[0]
    assert trend["months"][0]["median_price"] == "200"
    assert trend["months"][0]["observation_count"] == 2
    assert trend["months"][1]["observation_count"] == 1


def test_purchase_order_price_extraction_requires_complete_item_unit_price_and_date():
    import pandas as pd
    from seepsight.price_intelligence import build_purchase_order_price_records

    ledger = pd.DataFrame([
        {"po_id": "PO-1", "supplier": "Supplier A", "product": "Maize",
         "unit_of_measure": "bag", "po_unit_price": "1250.50",
         "po_date": "2026-01-02"},
        {"po_id": "PO-2", "supplier": "Supplier B", "product": "Rice",
         "unit_of_measure": "kg", "po_unit_price": "900",
         "po_date": "2026-02-03"},
        {"po_id": "PO-3", "supplier": "Supplier C", "product": "Beans",
         "unit_of_measure": None, "po_unit_price": "700",
         "po_date": "2026-02-03"},
        {"po_id": "PO-4", "supplier": "Supplier D", "product": "Beans",
         "unit_of_measure": "bag", "po_unit_price": "0",
         "po_date": "2026-02-03"},
        {"po_id": "PO-5", "supplier": "Supplier E", "product": "Beans",
         "unit_of_measure": "bag", "po_unit_price": "700",
         "po_date": None},
    ])
    records = build_purchase_order_price_records(ledger, "NGN", "group-1")
    assert len(records) == 2
    assert records[0]["source_type"] == "purchase_order"
    assert records[0]["currency"] == "NGN"
    assert records[0]["source_dataset_id"] == "group-1"
    assert records[0]["source_reference"] == "PO-1"
    assert records[0]["price"] == "1250.50"
    assert records[0]["unit"] == "bag"
    assert len(records[0]["idempotency_key"]) == 64


def test_purchase_order_price_extraction_is_repeatable_for_duplicate_rows():
    import pandas as pd
    from seepsight.price_intelligence import build_purchase_order_price_records

    row = {"po_id": "PO-1", "supplier": "Supplier A", "product": "Maize",
           "unit_of_measure": "bag", "po_unit_price": 1250,
           "po_date": "2026-01-02"}
    first = build_purchase_order_price_records(pd.DataFrame([row, row]), "NGN")
    second = build_purchase_order_price_records(pd.DataFrame([row, row]), "NGN")
    assert [r["idempotency_key"] for r in first] == [r["idempotency_key"] for r in second]
    assert first[0]["idempotency_key"] != first[1]["idempotency_key"]


def test_purchase_order_price_extraction_does_not_guess_missing_currency_or_unit():
    import pandas as pd
    from seepsight.price_intelligence import build_purchase_order_price_records

    ledger = pd.DataFrame([{
        "product": "Maize", "unit_of_measure": "bag", "po_unit_price": 1250,
        "po_date": "2026-01-02",
    }])
    assert build_purchase_order_price_records(ledger, None) == []
    assert build_purchase_order_price_records(
        ledger.drop(columns=["unit_of_measure"]), "NGN"
    ) == []
