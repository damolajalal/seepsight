import pandas as pd

from seepsight import engine


def test_supplier_master_can_be_analysed_without_purchase_orders():
    source = pd.DataFrame({
        "Vendor ID": ["V-1", "V-2", "V-3"],
        "Vendor Name": ["Alpha", "Beta", "Gamma"],
        "Vendor Status": ["Approved", "Approved", "Pending"],
    })

    result = engine.onboard_tables({"suppliers": source}, verbose=False, with_ml=False)

    assert not result.get("stopped")
    assert result["ledger"].empty
    assert result["findings"].empty
    assert result["universal_analysis"]["mode"] == "universal_procurement"
    assert result["universal_analysis"]["record_count"] == 3
    assert "suppliers" in result["normalized_tables"]
    assert result["dataset_quality"]["suppliers"]["rows_normalised"] == 3


def test_payment_dataset_reports_currency_separated_supplier_concentration():
    source = pd.DataFrame({
        "Payment ID": ["P1", "P2", "P3", "P4"],
        "Vendor ID": ["V1", "V1", "V2", "V3"],
        "Payment Amount": [100, 200, 400, 400],
        "Currency": ["NGN", "NGN", "NGN", "USD"],
        "Payment Date": ["2026-01-02", "2026-01-12", "2026-02-01", "2026-02-04"],
    })

    result = engine.onboard_tables({"payments": source}, verbose=False, with_ml=False)

    concentration = [
        item for item in result["universal_analysis"]["insights"]
        if item["type"] == "Supplier spend concentration"
    ]
    assert len(concentration) == 2
    ngn = next(item for item in concentration if item["currency"] == "NGN")
    usd = next(item for item in concentration if item["currency"] == "USD")
    assert ngn["supplier_count"] == 2
    assert ngn["top_supplier"] == "V2"
    assert ngn["top_supplier_share"] == 4 / 7
    assert usd["supplier_count"] == 1
    assert usd["top_supplier_share"] == 1.0


def test_market_price_dataset_flags_distinct_value_against_zero_dispersion_peers():
    source = pd.DataFrame({
        "product": ["Maize"] * 7,
        "market_price_date": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04", "2026-01-05", "2026-01-06", None]),
        "market_price": [100, 100, 100, 100, 100, 100, 180],
        "unit_of_measure": ["kg"] * 7,
        "currency": ["NGN"] * 7,
        "market_source": ["Source A"] * 7,
    })

    result = engine.onboard_tables({"market_prices": source}, verbose=False, with_ml=False)

    outliers = result["universal_analysis"]["datasets"]["market_prices"]["price_outliers"]
    assert len(outliers) == 1
    assert outliers[0]["observed_value"] == 180
    assert outliers[0]["peer_median"] == 100
    assert outliers[0]["row_index"] == 6
    periods = result["universal_analysis"]["datasets"]["market_prices"]["time_trends"]["market_price_date"]["periods"]
    assert all(item["period"] != "NaT" for item in periods)


def test_non_po_data_pack_keeps_universal_analysis_in_run_log(tmp_path):
    source = pd.DataFrame({
        "Vendor ID": ["V1", "V2"],
        "Vendor Name": ["Alpha", "Beta"],
    })
    result = engine.onboard_tables({"suppliers": source}, verbose=False, with_ml=False)

    folder = engine.build_data_pack(
        result, "Universal Test Company", out_dir=str(tmp_path / "pack"), zip_it=False
    )

    import json
    from pathlib import Path

    log = json.loads((Path(folder) / "run_log.json").read_text(encoding="utf-8"))
    assert log["universal_analysis"]["record_count"] == 2
    assert "No purchase-order ledger was supplied" in log["note"]



def test_workspace_reader_accepts_empty_po_tables(tmp_path):
    from seepsight import workspace

    empty_file = tmp_path / "findings.csv"
    empty_file.write_text("\n", encoding="utf-8")

    result = workspace._read(str(tmp_path), "findings.csv")

    assert isinstance(result, pd.DataFrame)
    assert result.empty



def test_unclassified_procurement_table_uses_shared_core_field_contract():
    source = pd.DataFrame({
        "Supplier Name": ["Alpha", "Beta"],
        "Product Description": ["Rice", "Beans"],
        "Transaction Date": ["2026-01-02", "2026-01-03"],
        "Units Purchased": [10, 20],
        "Unit Cost": [100, 200],
        "Total Amount": [1000, 4000],
        "Currency": ["NGN", "NGN"],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)

    assert result["universal_analysis"]["mode"] == "universal_procurement"
    assert result["universal_analysis"]["record_count"] == 2
    mapped = result["normalized_tables"]["universal"]
    assert {"supplier", "product_description", "po_date", "ordered_qty", "po_unit_price", "po_total_amount"} <= set(mapped.columns)
    profile = result["universal_analysis"]["datasets"]["universal"]
    assert profile["currency_totals"]["NGN"]["value"] == 5000
    assert "po_date" in profile["time_trends"]



def test_non_po_datasets_can_be_related_without_inventing_a_purchase_order_ledger():
    suppliers = pd.DataFrame({
        "supplier_id": ["S1", "S2"],
        "supplier": ["Alpha", "Beta"],
    })
    payments = pd.DataFrame({
        "payment_id": ["PAY-1", "PAY-2", "PAY-3"],
        "supplier_id": ["S1", "S1", "S3"],
        "payment_amount": [100, 200, 50],
        "currency": ["NGN", "NGN", "NGN"],
    })

    result = engine.onboard_tables(
        {"suppliers": suppliers, "payments": payments},
        verbose=False,
        with_ml=False,
    )

    relationship = result["relationships"]["payments_supplier_id_to_suppliers_supplier_id"]
    assert relationship["matched_keys"] == 1
    assert relationship["orphan_keys"] == 1
    assert result["ledger"].empty
    assert result["universal_analysis"]["record_count"] == 5
    assert any("do not match the supplied suppliers dataset" in warning
               for warning in result["quality"]["warnings"])



def test_payment_controls_run_without_po_ledger_and_do_not_infer_missing_po():
    payments = pd.DataFrame({
        "payment_id": ["P-1", "P-2"],
        "payment_reference": ["BANK-77", "BANK-77"],
        "supplier_id": ["S-1", "S-1"],
        "payment_amount": [2500, 2500],
        "payment_date": ["2026-01-10", "2026-01-10"],
        "currency": ["NGN", "NGN"],
        "payment_status": ["Completed", "Completed"],
    })

    result = engine.onboard_tables(
        {"payments": payments}, verbose=False, with_ml=False
    )

    signals = result["universal_analysis"]["insights"]
    duplicate = [item for item in signals if item["type"] == "Duplicate payment reference"]
    missing_po = [item for item in signals if item["type"] == "Payment without matching purchase order"]

    assert len(duplicate) == 1
    assert duplicate[0]["entity"] == "S-1"
    assert missing_po == []
    assert any(
        "no purchase-order ledger was supplied" in warning.lower()
        for warning in result["quality"]["warnings"]
    )



def test_invoice_payment_overage_control_runs_without_purchase_orders():
    invoices = pd.DataFrame({
        "invoice_id": ["INV-1"],
        "supplier_id": ["S-1"],
        "invoice_amount": [1000],
        "currency": ["NGN"],
    })
    payments = pd.DataFrame({
        "payment_id": ["PAY-1"],
        "invoice_id": ["INV-1"],
        "supplier_id": ["S-1"],
        "payment_amount": [1200],
        "payment_status": ["Completed"],
        "currency": ["NGN"],
    })

    result = engine.onboard_tables(
        {"invoices": invoices, "payments": payments},
        verbose=False,
        with_ml=False,
    )

    overages = [
        item for item in result["universal_analysis"]["insights"]
        if item["type"] == "Payments exceed invoice amount"
    ]
    assert len(overages) == 1
    assert overages[0]["amount_for_review"] == 200
    assert result["ledger"].empty


def test_rejected_receipt_control_runs_without_purchase_orders():
    receipts = pd.DataFrame({
        "receipt_id": ["GRN-1", "GRN-2"],
        "quality_status": ["Rejected", "Accepted"],
        "rejected_qty": [5, 0],
        "accepted_qty": [0, 10],
    })

    result = engine.onboard_tables(
        {"receipts": receipts}, verbose=False, with_ml=False
    )

    rejected = [
        item for item in result["universal_analysis"]["insights"]
        if item["type"] == "Rejected or poor-quality receipt"
    ]
    assert len(rejected) == 1
    assert "explicitly marked" in rejected[0]["evidence"]



def test_unknown_source_indicators_are_profiled_without_becoming_po_fields():
    source = pd.DataFrame({
        "Country": ["A", "B", "C", "D", "E", "F", "G", "H"],
        "Procurement expenditure percentage": [10, 12, 9, 11, 13, 10, 12, 95],
        "Number of tenders": [100, 120, 90, 110, 130, 100, 120, 140],
        "Direct award share percentage": [5, 7, 6, 8, 5, 7, 6, 101],
        "Institutional note": ["x"] * 8,
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    profile = result["universal_analysis"]["datasets"]["universal"]

    assert result["ledger"].empty
    assert "Procurement expenditure percentage" in profile["source_numeric"]
    assert profile["source_numeric"]["Number of tenders"]["inferred_kind"] == "count"
    assert profile["source_column_count"] == 4
    assert any(
        check["type"] == "Percentage outside expected range"
        and check["field"] == "Direct award share percentage"
        for check in profile["source_checks"]
    )
    assert any(
        item["type"] == "Statistical indicator outlier"
        and item["field"] == "Procurement expenditure percentage"
        for item in result["universal_analysis"]["insights"]
    )
    assert result["source_tables"]["universal"].equals(source)


def test_unmapped_numeric_columns_are_available_in_source_profile():
    source = pd.DataFrame({
        "Region label": ["North", "South", "East", "West"],
        "Awarded contract value local units": [1000, 2000, 1500, 3000],
        "Supplier participation index": [0.2, 0.4, 0.3, 0.5],
    })
    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    profile = result["universal_analysis"]["datasets"]["universal"]
    assert "Awarded contract value local units" in profile["source_numeric"]
    assert "Supplier participation index" in profile["source_numeric"]
    assert result["ledger"].empty



def test_country_and_state_are_recognised_as_geographic_analysis_dimensions():
    source = pd.DataFrame({
        "Country": ["Nigeria", "Nigeria", "Ghana", "Kenya", None],
        "State": ["Lagos", "Kano", "Greater Accra", "Nairobi", "Lagos"],
        "Procurement expenditure": [1000, 700, 500, 600, 200],
        "Number of tenders": [10, 7, 5, 6, 2],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    profile = result["universal_analysis"]["datasets"]["universal"]
    geography = profile["location_dimensions"]

    assert geography["country"]["source_column"] == "Country"
    assert geography["country"]["distinct_values"] == 3
    assert geography["country"]["missing_values"] == 1
    assert geography["country"]["top_values"][0] == {"value": "Nigeria", "records": 2}
    assert "Country" not in result["unmapped"]
    assert "State" not in result["unmapped"]
    assert geography["state"]["source_column"] == "State"
    assert geography["state"]["distinct_values"] == 4
    assert geography["state"]["top_values"][0] == {"value": "Lagos", "records": 2}
    assert result["ledger"].empty


def test_country_name_and_province_aliases_are_recognised():
    source = pd.DataFrame({
        "Country Name": ["Nigeria", "Ghana", "Nigeria"],
        "Province": ["Lagos", "Ashanti", "Kano"],
        "Award Value": [100, 200, 300],
    })
    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    geography = result["universal_analysis"]["datasets"]["universal"]["location_dimensions"]
    assert geography["country"]["source_column"] == "Country Name"
    assert geography["state"]["source_column"] == "Province"



def test_flat_purchase_order_analysis_retains_country_and_state_geography():
    source = pd.DataFrame({
        "PO Number": ["PO-1", "PO-2", "PO-3"],
        "Supplier": ["A", "B", "C"],
        "PO Date": ["2026-01-01", "2026-01-02", "2026-01-03"],
        "Quantity": [1, 2, 3],
        "Unit Price": [100, 200, 300],
        "Country": ["Nigeria", "Nigeria", "Ghana"],
        "State": ["Lagos", "Kano", "Greater Accra"],
    })
    result = engine.onboard(df=source, verbose=False, with_ml=False)
    geography = result["location_dimensions"]["orders"]
    assert geography["country"]["distinct_values"] == 2
    assert geography["state"]["distinct_values"] == 3
    assert geography["country"]["top_values"][0] == {"value": "Nigeria", "records": 2}


def test_multi_table_order_analysis_profiles_geography_for_each_source():
    orders = pd.DataFrame({
        "PO Number": ["PO-1", "PO-2"],
        "Supplier": ["A", "B"],
        "PO Date": ["2026-01-01", "2026-01-02"],
        "Quantity": [1, 2],
        "Unit Price": [100, 200],
        "Country": ["Nigeria", "Nigeria"],
        "State": ["Lagos", "Kano"],
    })
    result = engine.onboard_tables({"orders": orders}, verbose=False, with_ml=False)
    geography = result["location_dimensions"]["orders"]
    assert geography["country"]["distinct_values"] == 1
    assert geography["state"]["distinct_values"] == 2
    assert "orders: Country" not in result["unmapped"]
    assert "orders: State" not in result["unmapped"]



def test_country_and_state_profiles_are_persisted_for_dashboard(tmp_path):
    import json
    from pathlib import Path

    source = pd.DataFrame({
        "PO Number": ["PO-1", "PO-2", "PO-3"],
        "Supplier": ["A", "B", "C"],
        "PO Date": ["2026-01-01", "2026-01-02", "2026-01-03"],
        "Quantity": [1, 2, 3],
        "Unit Price": [100, 200, 300],
        "Country": ["Nigeria", "Nigeria", "Ghana"],
        "State": ["Lagos", "Kano", "Greater Accra"],
    })
    result = engine.onboard(df=source, verbose=False, with_ml=False)
    folder = engine.build_data_pack(
        result, "Geography Test Company", out_dir=str(tmp_path / "geo-pack"), zip_it=False
    )
    log = json.loads((Path(folder) / "run_log.json").read_text(encoding="utf-8"))
    assert log["location_dimensions"]["orders"]["country"]["distinct_values"] == 2
    assert log["location_dimensions"]["orders"]["state"]["distinct_values"] == 3



def test_universal_dataset_compares_indicators_across_available_dimensions():
    source = pd.DataFrame({
        "Country": ["Nigeria", "Nigeria", "Ghana", "Ghana"],
        "Year": [2020, 2021, 2020, 2021],
        "Supplier ID": ["S-1", "S-2", "S-3", "S-4"],
        "Procurement expenditure USD": [100, 140, 80, 120],
        "Number of tenders": [10, 14, 8, 12],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    comparisons = result["universal_analysis"]["datasets"]["universal"]["dimension_comparisons"]

    assert "Country" in comparisons
    assert "Year" in comparisons
    assert "Supplier ID" not in comparisons
    nigeria_spend = next(
        row for row in comparisons["Country"]
        if row["indicator"] == "Procurement expenditure USD" and row["group"] == "Nigeria"
    )
    assert nigeria_spend["observations"] == 2
    assert nigeria_spend["mean"] == 120
    assert nigeria_spend["total"] == 240
    assert result["ledger"].empty


def test_generic_indicator_headers_receive_broad_semantic_hints():
    source = pd.DataFrame({
        "Year": [2018, 2019, 2020, 2021, 2022, 2023],
        "Procurement expenditure USD": [100, 120, 110, 130, 140, 150],
        "Number of tenders": [10, 12, 11, 13, 14, 15],
        "Complaint resolution days": [20, 22, 18, 25, 19, 21],
        "Direct award share percentage": [10, 12, 11, 13, 14, 15],
        "Supplier participation index": [0.2, 0.4, 0.3, 0.5, 0.6, 0.7],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    profile = result["universal_analysis"]["datasets"]["universal"]["source_numeric"]

    assert profile["Year"]["inferred_kind"] == "time_period"
    assert profile["Procurement expenditure USD"]["inferred_kind"] == "monetary_value"
    assert profile["Number of tenders"]["inferred_kind"] == "count"
    assert profile["Complaint resolution days"]["inferred_kind"] == "duration"
    assert profile["Direct award share percentage"]["inferred_kind"] == "percentage_or_ratio"
    assert profile["Supplier participation index"]["inferred_kind"] == "numeric_indicator"
    assert result["ledger"].empty


def test_sparse_but_useful_source_indicators_are_profiled():
    source = pd.DataFrame({
        "Country": [f"Country-{i}" for i in range(10)],
        "Number of annual tenders": [100, None, None, 120, None, 90, None, None, None, None],
        "Value of annual contracts (USD)": [None, 1000, None, None, 2500, None, None, None, None, None],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    profile = result["universal_analysis"]["datasets"]["universal"]["source_numeric"]

    assert profile["Number of annual tenders"]["observations"] == 3
    assert profile["Number of annual tenders"]["coverage"] == 0.3
    assert profile["Value of annual contracts (USD)"]["observations"] == 2
    assert profile["Value of annual contracts (USD)"]["coverage"] == 0.2
    assert result["ledger"].empty



def test_dimension_comparisons_exclude_time_fields_as_numeric_measures():
    source = pd.DataFrame({
        "Country": ["Nigeria", "Nigeria", "Ghana", "Ghana", None],
        "Year": [2020, 2021, 2020, 2021, 2022],
        "Procurement expenditure USD": [100, 140, 80, 120, 90],
        "Supplier ID": [10001, 10002, 10003, 10004, 10005],
        "Unique contract reference": ["C1", "C2", "C3", "C4", "C5"],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    comparisons = result["universal_analysis"]["datasets"]["universal"]["dimension_comparisons"]

    assert "Country" in comparisons
    assert "Year" in comparisons
    assert all(row["indicator"] != "Year" for row in comparisons["Country"])
    assert all(row["indicator"] != "Year" for row in comparisons["Year"])
    assert all(row["indicator"] != "Supplier ID" for rows in comparisons.values() for row in rows)
    assert all(row["indicator"] != "Unique contract reference" for rows in comparisons.values() for row in rows)



def test_procurement_mapping_recognises_public_tender_and_award_aliases():
    source = pd.DataFrame({
        "Economic Operator Name": ["Alpha Ltd", "Beta Plc"],
        "Awarded Contract Value": [125000, 250000],
        "Tender Reference": ["TN-001", "TN-002"],
    })

    mapping, _, needs_choice = engine.suggest_mapping(
        source,
        accept_score=0.60,
        fields=["supplier", "contract_value", "quote_id"],
    )

    assert mapping["supplier"]["column"] == "Economic Operator Name"
    assert mapping["contract_value"]["column"] == "Awarded Contract Value"
    assert mapping["quote_id"]["column"] == "Tender Reference"
    assert not {"supplier", "contract_value", "quote_id"} & set(needs_choice)

def test_procurement_entity_country_and_admin_level_one_geography_aliases():
    source = pd.DataFrame({
        "Procuring Entity Country": ["Nigeria", "Nigeria", "Ghana"],
        "Administrative Area 1": ["Lagos", "Kano", "Ashanti"],
        "Municipality": ["Ikeja", "Kano", "Kumasi"],
        "Award Value": [100, 200, 300],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    geography = result["universal_analysis"]["datasets"]["universal"]["location_dimensions"]

    assert geography["country"]["source_column"] == "Procuring Entity Country"
    assert geography["state"]["source_column"] == "Administrative Area 1"
    assert geography["city"]["source_column"] == "Municipality"
    assert "Procuring Entity Country" not in result["unmapped"]
    assert "Administrative Area 1" not in result["unmapped"]
    assert "Municipality" not in result["unmapped"]
    assert result["ledger"].empty

def test_universal_numeric_indicators_receive_descriptive_procurement_domain_labels():
    source = pd.DataFrame({
        "Country": ["A", "B", "C", "D", "E", "F"],
        "Average Number of Bidders": [2, 3, 4, 2, 5, 3],
        "SME Contract Award Value": [10, 20, 15, 25, 18, 22],
        "Direct Award Percentage": [10, 20, 15, 25, 18, 22],
        "Complaint Resolution Days": [5, 8, 7, 6, 9, 4],
        "E Procurement Transactions": [1, 2, 3, 4, 5, 6],
        "Green Procurement Contracts": [0, 1, 2, 1, 3, 2],
        "Unclassified Metric": [11, 12, 13, 14, 15, 16],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    numeric = result["universal_analysis"]["datasets"]["universal"]["source_numeric"]

    assert "competition_and_bidding" in numeric["Average Number of Bidders"]["semantic_families"]
    assert "sme_participation" in numeric["SME Contract Award Value"]["semantic_families"]
    assert "contract_and_award_activity" in numeric["SME Contract Award Value"]["semantic_families"]
    assert "percentage_or_ratio" in numeric["Direct Award Percentage"]["semantic_families"]
    assert "complaints_and_review" in numeric["Complaint Resolution Days"]["semantic_families"]
    assert "delivery_and_efficiency" in numeric["Complaint Resolution Days"]["semantic_families"]
    assert "e_procurement" in numeric["E Procurement Transactions"]["semantic_families"]
    assert "sustainability" in numeric["Green Procurement Contracts"]["semantic_families"]
    assert numeric["Unclassified Metric"]["semantic_families"] == ["general_indicator"]
    assert result["ledger"].empty

def test_universal_dataset_describes_categorical_relationships_without_flagging_errors():
    source = pd.DataFrame({
        "Supplier": ["Alpha", "Alpha", "Beta", "Beta", "Gamma", "Gamma"],
        "Country": ["Nigeria", "Nigeria", "Ghana", "Ghana", "Nigeria", "Kenya"],
        "Procurement Category": ["Works", "Goods", "Services", "Works", "Goods", "Services"],
        "Supplier ID": ["S1", "S1", "S2", "S2", "S3", "S3"],
        "Contract Reference": ["C1", "C2", "C3", "C4", "C5", "C6"],
    })

    result = engine.onboard_tables({"universal": source}, verbose=False, with_ml=False)
    relationships = result["universal_analysis"]["datasets"]["universal"]["categorical_relationships"]

    supplier_country = next(
        item for item in relationships
        if item["left_dimension"] == "Supplier" and item["right_dimension"] == "Country"
    )
    assert supplier_country["paired_observations"] == 6
    assert supplier_country["left_values_with_multiple_right_values"] == 1
    assert supplier_country["maximum_right_values_per_left"] == 2
    assert all("Supplier ID" not in (item["left_dimension"], item["right_dimension"]) for item in relationships)
    assert all("Contract Reference" not in (item["left_dimension"], item["right_dimension"]) for item in relationships)
    assert result["ledger"].empty

def test_relationship_quality_discovers_shared_identifiers_across_non_order_tables():
    tables = {
        "contracts": pd.DataFrame({
            "contract_reference": ["C-1", "C-2", "C-3"],
            "supplier": ["Alpha", "Beta", "Gamma"],
        }),
        "payments": pd.DataFrame({
            "contract_reference": ["C-1", "C-3", "C-4"],
            "payment_reference": ["P-1", "P-2", "P-3"],
        }),
    }

    relationships, warnings = engine._relationship_quality(tables)
    candidate = relationships["contracts.contract_reference_candidate_to_payments.contract_reference"]

    assert candidate["matched_keys"] == 2
    assert candidate["left_coverage"] == 0.667
    assert candidate["right_coverage"] == 0.667
    assert candidate["relationship_type"] == "candidate_shared_identifier"
    assert not tables["contracts"].empty
    assert not tables["payments"].empty
    assert not any("source records" in warning and "removed" in warning for warning in warnings)


def test_candidate_identifier_discovery_ignores_words_containing_id_substring():
    tables = {
        "bids": pd.DataFrame({
            "bidder_name": ["Alpha", "Beta"],
            "supplier_id": ["S1", "S2"],
        }),
        "suppliers": pd.DataFrame({
            "bidder_name": ["Alpha", "Gamma"],
            "supplier_id": ["S1", "S3"],
        }),
    }
    relationships, _ = engine._relationship_quality(tables)
    assert not any("bidder_name" in key for key in relationships)
    candidate = relationships["bids.supplier_id_candidate_to_suppliers.supplier_id"]
    assert candidate["matched_keys"] == 1

def test_contract_payment_review_flags_only_same_currency_exact_contract_excess():
    contracts = pd.DataFrame({
        "contract_id": ["C1", "C2", "C3"],
        "contract_value": [1000, 500, 700],
        "currency": ["NGN", "NGN", "USD"],
    })
    payments = pd.DataFrame({
        "contract_id": ["C1", "C1", "C2", "C3", "C3", "C4"],
        "payment_amount": [600, 500, 600, 400, 400, 900],
        "currency": ["NGN", "NGN", "USD", "USD", "USD", "NGN"],
        "payment_status": ["Completed", "Completed", "Completed", "Completed", "Reversed", "Completed"],
    })
    reviews, warnings = engine._contract_payment_review({"contracts": contracts, "payments": payments})
    assert len(reviews) == 1
    assert reviews[0]["contract_id"] == "C1"
    assert reviews[0]["linked_payments"] == 1100
    assert reviews[0]["difference_for_review"] == 100
    assert not warnings


def test_contract_payment_review_skips_conflicting_values_and_missing_currency():
    contracts = pd.DataFrame({
        "contract_id": ["C1", "C1"], "contract_value": [1000, 1200],
        "currency": ["NGN", "NGN"],
    })
    payments = pd.DataFrame({
        "contract_id": ["C1"], "payment_amount": [1500], "currency": ["NGN"],
    })
    reviews, warnings = engine._contract_payment_review({"contracts": contracts, "payments": payments})
    assert reviews == []
    assert any("conflicting recorded contract values" in item for item in warnings)
    reviews, warnings = engine._contract_payment_review({
        "contracts": contracts, "payments": payments.drop(columns=["currency"]),
    })
    assert reviews == []
    assert any("exact contract ID, amount and currency" in item for item in warnings)
