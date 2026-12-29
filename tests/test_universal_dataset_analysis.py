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
    assert overages[0]["calculated_exposure"] == 200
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
        if item["type"] == "Rejected or poor-quality receipts"
    ]
    assert len(rejected) == 1
    assert "explicitly marks quality as rejected" in rejected[0]["evidence"]
