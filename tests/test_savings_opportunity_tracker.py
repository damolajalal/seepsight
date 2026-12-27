import pandas as pd

from seepsight.savings_opportunity_tracker import track_savings_opportunities


def test_tracks_opportunity_statuses_and_separates_currency_totals():
    frame = pd.DataFrame([
        {"opportunity_id":"O1","title":"Consolidate orders","status":"identified","currency":"NGN","potential_value":1000},
        {"opportunity_id":"O2","title":"Renegotiate price","status":"realised","currency":"NGN","potential_value":500,"realised_value":300},
        {"opportunity_id":"O3","title":"Reduce freight","status":"approved","currency":"USD","potential_value":50},
    ])
    result = track_savings_opportunities(frame)
    assert result["metrics"]["total"] == 3
    assert set(result["value_summary"]["currency"]) == {"NGN", "USD"}
    ngn = result["value_summary"].query("currency == 'NGN'").iloc[0]
    assert ngn["potential_value"] == 1500
    assert ngn["realised_value"] == 300


def test_missing_currency_withholds_monetary_values():
    frame = pd.DataFrame([{"opportunity_id":"O1","title":"Review","status":"identified","potential_value":100}])
    result = track_savings_opportunities(frame)
    assert pd.isna(result["table"].iloc[0]["potential_value"])


def test_invalid_status_and_duplicate_ids_are_withheld():
    frame = pd.DataFrame([
        {"opportunity_id":"O1","title":"A","status":"identified"},
        {"opportunity_id":"O1","title":"B","status":"approved"},
        {"opportunity_id":"O2","title":"C","status":"maybe"},
    ])
    result = track_savings_opportunities(frame)
    assert result["table"].empty
    assert result["metrics"]["withheld"] == 3


def test_potential_estimates_are_not_claimed_as_realised_savings():
    frame = pd.DataFrame([{"opportunity_id":"O1","title":"Review","status":"identified","currency":"NGN","potential_value":100}])
    result = track_savings_opportunities(frame)
    assert result["value_summary"].iloc[0]["realised_value"] is None or pd.isna(result["value_summary"].iloc[0]["realised_value"])
    assert "not confirmed savings" in result["summary"]


def test_empty_register_does_not_invent_opportunities():
    result = track_savings_opportunities(pd.DataFrame())
    assert result["metrics"]["total"] == 0
    assert "no opportunity" in result["summary"]


def test_non_finite_monetary_values_are_withheld_from_currency_totals():
    frame = pd.DataFrame([
        {"opportunity_id":"O1","title":"Potential","status":"identified","currency":"NGN","potential_value":float("inf")},
        {"opportunity_id":"O2","title":"Realised","status":"realised","currency":"NGN","realised_value":float("-inf")},
    ])
    result = track_savings_opportunities(frame)
    assert pd.isna(result["table"].set_index("opportunity_id").loc["O1", "potential_value"])
    assert pd.isna(result["table"].set_index("opportunity_id").loc["O2", "realised_value"])
    values = result["value_summary"].iloc[0]
    assert pd.isna(values["potential_value"])
    assert pd.isna(values["realised_value"])



def test_repeated_source_indexes_do_not_break_savings_totals():
    frame = pd.DataFrame([
        {"opportunity_id": "O1", "title": "First", "status": "identified",
         "currency": "NGN", "potential_value": 100},
        {"opportunity_id": "O2", "title": "Second", "status": "approved",
         "currency": "NGN", "potential_value": 250},
    ], index=[6, 6])
    result = track_savings_opportunities(frame)
    assert result["metrics"]["total"] == 2
    assert result["value_summary"].iloc[0]["potential_value"] == 350



def test_invalid_and_unlabelled_monetary_fields_are_counted_as_withheld():
    frame = pd.DataFrame([
        {"opportunity_id": "O1", "title": "Bad text", "status": "identified",
         "currency": "NGN", "potential_value": "not-a-number"},
        {"opportunity_id": "O2", "title": "Negative", "status": "approved",
         "currency": "NGN", "potential_value": -25},
        {"opportunity_id": "O3", "title": "No currency", "status": "identified",
         "potential_value": 100, "realised_value": 20},
    ])
    result = track_savings_opportunities(frame)
    assert result["metrics"]["total"] == 3
    assert result["metrics"]["withheld"] == 0
    assert result["metrics"]["value_fields_withheld"] == 4
    assert result["value_summary"].iloc[0]["currency"] == "NGN"
    assert pd.isna(result["value_summary"].iloc[0]["potential_value"])
    assert pd.isna(result["value_summary"].iloc[0]["realised_value"])
    assert "4" in result["summary"]


def test_finite_opportunity_values_whose_currency_total_overflows_are_withheld():
    frame = pd.DataFrame([
        {"opportunity_id": "O1", "title": "First", "status": "identified",
         "currency": "NGN", "potential_value": 1e308, "realised_value": 1e308},
        {"opportunity_id": "O2", "title": "Second", "status": "approved",
         "currency": "NGN", "potential_value": 1e308},
    ])
    result = track_savings_opportunities(frame)
    values = result["value_summary"].iloc[0]
    assert pd.isna(values["potential_value"])
    assert values["realised_value"] == 1e308
    assert result["metrics"]["value_fields_withheld"] == 2
    assert "overflowing aggregate monetary fields" in result["summary"]
