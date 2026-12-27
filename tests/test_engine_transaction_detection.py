"""Transaction-level procurement discrepancy detector regression tests."""

import unittest

import pandas as pd

from seepsight import engine


class TransactionLevelDetectionTests(unittest.TestCase):
    def setUp(self):
        self.ledger = pd.DataFrame([{
            "po_id": "PO-SMALL-001",
            "supplier": "Example Supplier",
            "branch": "Kano",
            "po_date": pd.Timestamp("2026-01-01"),
            "promised_date": pd.Timestamp("2026-01-05"),
            "received_date": pd.Timestamp("2026-01-06"),
            "ordered_qty": 2.0,
            "received_qty": 1.0,
            "invoice_qty": 1.0,
            "po_unit_price": 100.00,
            "invoice_unit_price": 100.01,
            "invoice_date": pd.Timestamp("2026-01-06"),
            "approval_requested_at": pd.Timestamp("2026-01-01"),
            "approval_completed_at": pd.Timestamp("2026-01-06 00:14:24"),
            "approval_days": 5.01,
            "days_late": 1.0,
            "po_total": 200.0,
            "po_month": "2026-01",
        }])

    def test_one_small_record_generates_transaction_findings(self):
        findings = engine.detect(self.ledger)
        types = set(findings["finding_type"])

        self.assertIn("Short delivery", types)
        self.assertIn("Invoice price above PO price", types)
        self.assertIn("Slow approvals", types)
        self.assertIn("Late delivery", types)
        self.assertEqual(len(findings), 4)
        short = findings[findings["finding_type"] == "Short delivery"]
        self.assertEqual(float(short.iloc[0]["leakage"]), 0.0)

    def test_tiny_positive_price_difference_is_not_suppressed(self):
        findings = engine.detect(self.ledger)
        price = findings[findings["finding_type"] == "Invoice price above PO price"]

        self.assertEqual(len(price), 1)
        self.assertAlmostEqual(float(price.iloc[0]["leakage"]), 0.01, places=6)
        self.assertEqual(price.iloc[0]["severity"], "Low")

    def test_one_day_late_is_detected_and_grouped_as_one_supplier_issue(self):
        findings = engine.detect(self.ledger)
        late = findings[findings["finding_type"] == "Late delivery"]
        self.assertEqual(len(late), 1)
        self.assertEqual(int(late.iloc[0]["affected_orders"]), 1)
        self.assertEqual(late.iloc[0]["po_ids"], ["PO-SMALL-001"])
        evidence = engine.build_evidence(self.ledger, findings, engine.DEFAULT_CONFIG)
        late_evidence = evidence[evidence["finding_id"] == late.iloc[0]["finding_id"]]
        self.assertEqual(len(late_evidence), 1)
        self.assertEqual(float(late_evidence.iloc[0]["days_late"]), 1.0)

    def test_many_orders_across_suppliers_are_one_grouped_issue(self):
        second = self.ledger.assign(
            po_id="PO-SMALL-002", supplier="Another Supplier"
        )
        ledger = pd.concat([self.ledger, second], ignore_index=True)
        findings = engine.detect(ledger)
        late = findings[findings["finding_type"] == "Late delivery"]
        self.assertEqual(len(late), 1)
        self.assertEqual(int(late.iloc[0]["affected_orders"]), 2)
        self.assertEqual(int(late.iloc[0]["supplier_count"]), 2)
        self.assertEqual(late.iloc[0]["entity"], "Multiple suppliers")
        evidence = engine.build_evidence(ledger, findings, engine.DEFAULT_CONFIG)
        late_evidence = evidence[evidence["finding_id"] == late.iloc[0]["finding_id"]]
        self.assertEqual(set(late_evidence["po_id"]), {"PO-SMALL-001", "PO-SMALL-002"})
        self.assertEqual(set(late_evidence["supplier"]), {"Example Supplier", "Another Supplier"})

    def test_engine_handles_one_hundred_thousand_comparable_purchase_orders(self):
        count = 100_000
        ledger = pd.DataFrame({
            "po_id": [f"PO-{i}" for i in range(count)],
            "supplier": ["Supplier A"] * count,
            "product": ["Standard item"] * count,
            "po_unit_price": [100.0] * count,
            "ordered_qty": [10.0] * count,
            "po_total": [1000.0] * count,
        })
        findings = engine.detect(ledger)
        self.assertNotIn("Statistical unit-price outlier", set(findings.get("finding_type", [])))
        self.assertNotIn("Unusual order quantity", set(findings.get("finding_type", [])))

    def test_evidence_builder_handles_fifty_thousand_source_rows(self):
        count = 50_000
        ledger = pd.DataFrame({
            "po_id": [f"PO-{i}" for i in range(count)],
            "supplier": ["Supplier A"] * count,
            "po_date": pd.date_range("2025-01-01", periods=count, freq="min"),
            "po_unit_price": [100.0] * count,
            "ordered_qty": [10.0] * count,
        })
        findings = pd.DataFrame([{
            "finding_id": "F-LARGE-1",
            "finding_type": "Large evidence review",
            "entity": "Supplier A",
            "po_ids": ledger["po_id"].tolist(),
            "po_id": None,
        }])
        evidence = engine.build_evidence(ledger, findings, engine.DEFAULT_CONFIG)
        self.assertEqual(len(evidence), count)
        self.assertEqual(evidence["po_id"].nunique(), count)

    def test_statistical_price_outlier_compares_within_product_peers(self):
        ledger = pd.DataFrame([
            {"po_id": f"PO-P{i}", "supplier": f"Supplier {i%2}", "product": "Rice",
             "po_unit_price": price, "ordered_qty": 10, "po_total": price * 10}
            for i, price in enumerate([100, 101, 99, 102, 98, 1000])
        ])
        findings = engine.detect(ledger)
        outliers = findings[findings["finding_type"] == "Statistical unit-price outlier"]
        self.assertEqual(int(outliers.iloc[0]["affected_orders"]), 1)
        evidence = engine.build_evidence(ledger, findings, engine.DEFAULT_CONFIG)
        self.assertIn("PO-P5", evidence["po_id"].tolist())
        self.assertIn("robust z-score", outliers.iloc[0]["evidence"])

    def test_unusual_quantity_is_detected_with_sufficient_peer_history(self):
        ledger = pd.DataFrame([
            {"po_id": f"PO-Q{i}", "supplier": "Supplier A", "category": "Packaging",
             "po_unit_price": 10, "ordered_qty": qty, "po_total": qty * 10}
            for i, qty in enumerate([10, 11, 9, 12, 8, 100])
        ])
        findings = engine.detect(ledger)
        outliers = findings[findings["finding_type"] == "Unusual order quantity"]
        self.assertEqual(int(outliers.iloc[0]["affected_orders"]), 1)
        self.assertEqual(outliers.iloc[0]["po_ids"], ["PO-Q5"])

    def test_zero_dispersion_peer_group_still_flags_a_distinct_positive_value(self):
        ledger = pd.DataFrame([
            {"po_id": f"PO-Z{i}", "supplier": "Supplier A", "product": "Diesel",
             "po_unit_price": price, "ordered_qty": 10, "po_total": price * 10}
            for i, price in enumerate([100, 100, 100, 100, 100, 900])
        ])
        findings = engine.detect(ledger)
        outliers = findings[findings["finding_type"] == "Statistical unit-price outlier"]
        self.assertEqual(int(outliers.iloc[0]["affected_orders"]), 1)
        self.assertEqual(outliers.iloc[0]["po_ids"], ["PO-Z5"])
        self.assertIn("zero-dispersion", outliers.iloc[0]["evidence"])

    def test_nonpositive_values_are_not_used_as_statistical_peer_candidates(self):
        ledger = pd.DataFrame([
            {"po_id": f"PO-N{i}", "supplier": "Supplier A", "product": "Diesel",
             "po_unit_price": price, "ordered_qty": 10, "po_total": price * 10}
            for i, price in enumerate([100, 100, 100, 100, 100, -900])
        ])
        findings = engine.detect(ledger)
        self.assertNotIn("Statistical unit-price outlier", set(findings["finding_type"]))

    def test_statistical_outlier_skips_small_peer_samples(self):
        ledger = pd.DataFrame([
            {"po_id": f"PO-S{i}", "supplier": "Supplier A", "product": "Steel",
             "po_unit_price": price, "ordered_qty": 10, "po_total": price * 10}
            for i, price in enumerate([100, 101, 99, 102, 1000])
        ])
        findings = engine.detect(ledger)
        self.assertNotIn("Statistical unit-price outlier", set(findings["finding_type"]))

    def test_supplier_trend_without_quantity_fields_does_not_crash(self):
        dates = pd.date_range("2025-01-01", periods=6, freq="MS")
        ledger = pd.DataFrame({
            "po_id": [f"PO-{i}" for i in range(6)],
            "supplier": ["Supplier A"] * 6,
            "po_date": dates,
            "promised_date": dates,
            "received_date": dates + pd.to_timedelta([0, 0, 0, 5, 5, 5], unit="D"),
            "days_late": [0, 0, 0, 5, 5, 5],
            "po_month": dates.to_period("M").astype(str),
        })
        findings = engine.detect(ledger)
        self.assertIn("Supplier performance decline", set(findings["finding_type"]))

    def test_missing_order_value_does_not_break_slow_approval_detection(self):
        ledger = self.ledger.copy()
        ledger.loc[0, "po_total"] = pd.NA
        findings = engine.detect(ledger)
        self.assertIn("Slow approvals", set(findings["finding_type"]))

    def test_overpriced_invoice_is_not_hidden_by_a_cheaper_invoice(self):
        orders = pd.DataFrame([{
            "po_id": "PO-MULTI-001", "supplier": "Supplier A",
            "po_date": "2026-01-01", "ordered_qty": 20, "po_unit_price": 100,
        }])
        invoices = pd.DataFrame([
            {"invoice_id": "INV-HIGH", "po_id": "PO-MULTI-001", "invoice_qty": 1,
             "invoice_unit_price": 120, "invoice_date": "2026-01-03"},
            {"invoice_id": "INV-LOW", "po_id": "PO-MULTI-001", "invoice_qty": 1,
             "invoice_unit_price": 80, "invoice_date": "2026-01-04"},
        ])
        result = engine.onboard_tables(
            {"orders": orders, "invoices": invoices}, verbose=False, with_ml=False
        )
        price = result["findings"][
            result["findings"]["finding_type"] == "Invoice price above PO price"
        ]
        self.assertEqual(len(price), 1)
        self.assertAlmostEqual(float(price.iloc[0]["leakage"]), 20.0, places=6)
        self.assertIn("INV-HIGH", price.iloc[0]["evidence"])
        evidence = engine.build_evidence(result["ledger"], result["findings"], result["config"])
        price_evidence = evidence[evidence["finding_id"] == price.iloc[0]["finding_id"]]
        self.assertAlmostEqual(float(price_evidence.iloc[0]["exposure"]), 20.0, places=6)
        self.assertIn("INV-HIGH", price_evidence.iloc[0]["overpriced_invoice_ids"])

    def test_multiple_receipts_use_final_receipt_date_for_delivery_delay(self):
        orders = pd.DataFrame([{
            "po_id": "PO-RECEIPTS-001", "supplier": "Supplier B",
            "po_date": "2026-01-01", "ordered_qty": 10, "po_unit_price": 50,
            "promised_date": "2026-01-05",
        }])
        receipts = pd.DataFrame([
            {"po_id": "PO-RECEIPTS-001", "received_qty": 4, "received_date": "2026-01-02"},
            {"po_id": "PO-RECEIPTS-001", "received_qty": 6, "received_date": "2026-01-07"},
        ])
        result = engine.onboard_tables(
            {"orders": orders, "receipts": receipts}, verbose=False, with_ml=False
        )
        late = result["findings"][result["findings"]["finding_type"] == "Late delivery"]
        self.assertEqual(len(late), 1)
        self.assertIn("2 day", late.iloc[0]["evidence"])

    def test_outstanding_order_past_due_is_not_confirmed_as_late(self):
        ledger = self.ledger.copy()
        ledger.loc[0, "received_date"] = pd.NaT
        ledger.loc[0, "received_qty"] = 0
        ledger.loc[0, "days_late"] = pd.NA
        findings = engine.detect(ledger, {"as_of_date": "2026-01-10"})
        overdue = findings[findings["finding_type"] == "Overdue order awaiting receipt confirmation"]
        self.assertEqual(len(overdue), 1)
        self.assertEqual(int(overdue.iloc[0]["affected_orders"]), 1)
        self.assertNotIn("Late delivery", set(findings["finding_type"]))
        self.assertNotIn("Short delivery", set(findings["finding_type"]))
        evidence = engine.build_evidence(ledger, findings, engine.DEFAULT_CONFIG)
        overdue_evidence = evidence[evidence["finding_id"] == overdue.iloc[0]["finding_id"]]
        self.assertEqual(len(overdue_evidence), 1)
        self.assertTrue(pd.isna(overdue_evidence.iloc[0]["received_date"]))

    def test_partial_delivery_before_due_date_is_not_short_delivery(self):
        ledger = self.ledger.copy()
        ledger.loc[0, "promised_date"] = pd.Timestamp("2026-12-01")
        ledger.loc[0, "received_date"] = pd.Timestamp("2026-11-20")
        ledger.loc[0, "received_qty"] = 1
        ledger.loc[0, "invoice_qty"] = 1
        findings = engine.detect(ledger, {"as_of_date": "2026-11-23"})
        self.assertNotIn("Short delivery", set(findings["finding_type"]))

    def test_missing_delivery_date_only_flags_fulfilled_orders(self):
        ledger = pd.DataFrame([
            {"po_id": "PO-DONE", "supplier": "Supplier A", "po_date": "2026-01-01",
             "po_status": "Delivered", "received_date": pd.NaT},
            {"po_id": "PO-PENDING", "supplier": "Supplier A", "po_date": "2026-01-02",
             "po_status": "Pending", "received_date": pd.NaT},
            {"po_id": "PO-CANCELLED", "supplier": "Supplier A", "po_date": "2026-01-03",
             "po_status": "Cancelled", "received_date": pd.NaT},
        ])
        findings = engine.detect(ledger)
        missing = findings[findings["finding_type"] == "Missing delivery date"]
        self.assertEqual(set(missing["po_ids"].explode()), {"PO-DONE"})

    def test_missing_defect_information_is_not_zero_for_delivered_orders(self):
        ledger = pd.DataFrame([
            {"po_id": "PO-INSPECT", "supplier": "Supplier A", "po_date": "2026-01-01",
             "po_status": "Delivered", "ordered_qty": 10, "defective_units": pd.NA},
            {"po_id": "PO-OPEN", "supplier": "Supplier A", "po_date": "2026-01-02",
             "po_status": "Pending", "ordered_qty": 10, "defective_units": pd.NA},
        ])
        findings = engine.detect(ledger)
        missing = findings[findings["finding_type"] == "Missing defect information"]
        self.assertEqual(set(missing["po_ids"].explode()), {"PO-INSPECT"})

    def test_receipt_before_po_date_is_flagged(self):
        ledger = pd.DataFrame([{
            "po_id": "PO-BAD-DATES", "supplier": "Supplier A",
            "po_date": "2026-01-05", "received_date": "2026-01-04",
        }])
        findings = engine.detect(ledger)
        self.assertIn("Invalid delivery date sequence", set(findings["finding_type"]))

    def test_delivery_status_conflict_is_flagged(self):
        ledger = pd.DataFrame([{
            "po_id": "PO-STATUS", "supplier": "Supplier A", "po_date": "2026-01-01",
            "po_status": "Delivered", "ordered_qty": 10, "received_qty": 6,
        }])
        findings = engine.detect(ledger)
        self.assertIn("Delivery status inconsistency", set(findings["finding_type"]))

    def test_evidence_is_scoped_to_the_single_purchase_order(self):
        findings = engine.detect(self.ledger)
        evidence = engine.build_evidence(self.ledger, findings, engine.DEFAULT_CONFIG)
        self.assertEqual(set(evidence["po_id"]), {"PO-SMALL-001"})
        for finding_id in findings["finding_id"]:
            self.assertEqual(int((evidence["finding_id"] == finding_id).sum()), 1)




    def test_onboarding_reports_readiness_for_all_thirty_four_controls(self):
        orders = pd.DataFrame([{
            "po_id": "PO-READINESS-001",
            "supplier": "Example Supplier",
            "po_date": "2026-01-01",
            "ordered_qty": 10,
            "po_unit_price": 100,
        }])

        result = engine.onboard_tables(
            {"orders": orders}, verbose=False, with_ml=False
        )
        statuses = result["quality"]["detectors"]

        self.assertEqual(len(statuses), 34)
        self.assertIn("Short delivery", statuses)
        self.assertIn("Invoice quantity exceeds accepted receipt", statuses)
        self.assertTrue(
            statuses["Invoice quantity exceeds accepted receipt"].startswith("skipped -")
        )

    def test_all_supplemental_controls_have_field_aware_readiness(self):
        tables = {
            "orders": pd.DataFrame(columns=[
                "po_id", "supplier", "supplier_id", "po_date", "po_unit_price",
                "po_total_amount", "ordered_qty", "currency", "contract_id",
                "requisition_id", "product_id", "unit_of_measure", "department",
            ]),
            "invoices": pd.DataFrame(columns=[
                "invoice_id", "invoice_number", "supplier", "supplier_id",
                "po_id", "invoice_qty", "invoice_amount", "currency", "product_id",
            ]),
            "suppliers": pd.DataFrame(columns=["supplier_id", "supplier", "supplier_status"]),
            "payments": pd.DataFrame(columns=[
                "payment_reference", "payment_id", "invoice_id", "po_id", "payment_amount",
                "supplier_id", "currency",
            ]),
            "receipts": pd.DataFrame(columns=["po_id", "accepted_qty", "quality_status", "supplier_id", "currency", "product_id"]),
            "contracts": pd.DataFrame(columns=[
                "contract_id", "supplier_id", "supplier", "product_id",
                "baseline_unit_price", "contract_unit_price", "contract_end_date",
                "currency", "unit_of_measure",
            ]),
            "returns": pd.DataFrame(columns=["return_id", "supplier_id"]),
            "requisitions": pd.DataFrame(columns=["requisition_id", "requisition_status"]),
            "inventory": pd.DataFrame(columns=["stock_on_hand", "reorder_level", "as_of_date"]),
            "budgets": pd.DataFrame(columns=[
                "budget_amount", "period_start", "period_end", "budget_status", "currency",
            ]),
            "quotations": pd.DataFrame(columns=[
                "requisition_id", "quote_unit_price", "currency", "product_id", "supplier_id",
            ]),
            "price_amendments": pd.DataFrame(columns=[
                "approval_status", "amended_unit_price",
            ]),
            "approvals": pd.DataFrame(columns=["po_id", "approval_stage"]),
            "approval_limits": pd.DataFrame(columns=["approval_level", "max_amount", "currency"]),
        }

        readiness = engine._supplemental_control_readiness(tables)

        self.assertEqual(len(readiness), 20)
        self.assertTrue(all(value == "ready" for value in readiness.values()))

    def test_negotiated_savings_integrates_with_unambiguous_like_for_like_contract(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-SAV-001", "supplier": "Supplier A", "supplier_id": "SUP-A",
                "po_date": "2026-02-01", "ordered_qty": 100, "po_unit_price": 110,
                "contract_id": "CON-SAV-001", "product_id": "ITEM-1",
                "currency": "NGN", "unit_of_measure": "kg", "baseline_unit_price": 999,
                "contract_unit_price": 777,
            }]),
            "contracts": pd.DataFrame([{
                "contract_id": "CON-SAV-001", "supplier": "Supplier A", "supplier_id": "SUP-A",
                "product_id": "ITEM-1", "baseline_unit_price": 120,
                "contract_unit_price": 100, "currency": "NGN", "unit_of_measure": "kg",
                "contract_start_date": "2026-01-01", "contract_end_date": "2026-12-31",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        savings = findings[findings["finding_type"] == "Negotiated savings estimate"]
        self.assertEqual(len(savings), 1)
        row = savings.iloc[0]
        self.assertEqual(row["estimated_savings"], 2000)
        self.assertEqual(row["leakage"], 0)
        self.assertEqual(row["severity"], "Low")
        self.assertIn("not realised cash savings", row["evidence"])
        contract_price = findings[findings["finding_type"] == "Contract price violation"]
        self.assertEqual(len(contract_price), 1)
        self.assertEqual(contract_price.iloc[0]["leakage"], 1000)
        self.assertIn("contract unit price 100", contract_price.iloc[0]["evidence"])

    def test_negotiated_savings_skips_ambiguous_contract_versions(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-SAV-002", "supplier": "Supplier A", "supplier_id": "SUP-A",
                "po_date": "2026-02-01", "ordered_qty": 100, "po_unit_price": 110,
                "contract_id": "CON-SAV-002", "product_id": "ITEM-1",
                "currency": "NGN", "unit_of_measure": "kg",
            }]),
            "contracts": pd.DataFrame([
                {
                    "contract_id": "CON-SAV-002", "supplier": "Supplier A", "supplier_id": "SUP-A",
                    "product_id": "ITEM-1", "baseline_unit_price": 120,
                    "contract_unit_price": 100, "currency": "NGN", "unit_of_measure": "kg",
                },
                {
                    "contract_id": "CON-SAV-002", "supplier": "Supplier A", "supplier_id": "SUP-A",
                    "product_id": "ITEM-1", "baseline_unit_price": 125,
                    "contract_unit_price": 105, "currency": "NGN", "unit_of_measure": "kg",
                },
            ]),
        }, verbose=False, with_ml=False)

        self.assertNotIn("Negotiated savings estimate", set(result["findings"]["finding_type"]))
        self.assertTrue(any("multiple contract records" in warning for warning in result["quality"]["warnings"]))

    def test_order_baseline_cannot_substitute_for_missing_contract_baseline(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-SAV-003", "supplier": "Supplier A", "supplier_id": "SUP-A",
                "po_date": "2026-02-01", "ordered_qty": 100, "po_unit_price": 110,
                "contract_id": "CON-SAV-003", "product_id": "ITEM-1",
                "currency": "NGN", "unit_of_measure": "kg", "baseline_unit_price": 120,
            }]),
            "contracts": pd.DataFrame([{
                "contract_id": "CON-SAV-003", "supplier": "Supplier A", "supplier_id": "SUP-A",
                "product_id": "ITEM-1", "contract_unit_price": 100,
                "currency": "NGN", "unit_of_measure": "kg",
            }]),
        }, verbose=False, with_ml=False)

        self.assertNotIn("Negotiated savings estimate", set(result["findings"]["finding_type"]))

    def test_negotiated_savings_readiness_requires_explicit_baseline_and_full_context(self):
        readiness = engine._supplemental_control_readiness({
            "orders": pd.DataFrame(columns=[
                "contract_id", "supplier", "product_id", "po_date", "ordered_qty",
                "po_unit_price", "currency", "unit_of_measure",
            ]),
            "contracts": pd.DataFrame(columns=[
                "contract_id", "supplier", "product_id", "contract_unit_price",
                "currency", "unit_of_measure",
            ]),
        })
        self.assertTrue(readiness["Negotiated savings estimates"].startswith("skipped -"))

    def test_supplemental_readiness_skips_controls_when_evidence_fields_are_missing(self):
        tables = {
            "orders": pd.DataFrame(columns=["po_id", "supplier", "po_date"]),
            "invoices": pd.DataFrame(columns=["po_id", "invoice_qty"]),
            "receipts": pd.DataFrame(columns=["po_id", "received_qty"]),
            "budgets": pd.DataFrame(columns=[
                "budget_amount", "period_start", "period_end", "budget_status",
            ]),
        }

        readiness = engine._supplemental_control_readiness(tables)

        self.assertEqual(
            readiness["Invoice quantity exceeds accepted receipt"], "ready"
        )
        self.assertTrue(
            readiness["Purchase commitments exceed approved budget"].startswith("skipped -")
        )
        self.assertTrue(
            readiness["Purchases from unapproved suppliers"].startswith("skipped -")
        )
        self.assertTrue(
            readiness["Duplicate invoices"].startswith("skipped -")
        )



    def test_quotation_comparison_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-QUOTE-001", "supplier": "Supplier A",
                "po_date": "2026-03-01", "ordered_qty": 10, "po_unit_price": 100,
            }]),
            "quotations": pd.DataFrame([
                {
                    "quote_id": "Q-LOW", "requisition_id": "REQ-QUOTE-001",
                    "supplier_id": "SUP-A", "product_id": "ITEM-1",
                    "quote_date": "2026-02-01", "quote_unit_price": 100,
                    "currency": "NGN", "unit_of_measure": "kg",
                },
                {
                    "quote_id": "Q-HIGH", "requisition_id": "REQ-QUOTE-001",
                    "supplier_id": "SUP-B", "product_id": "ITEM-1",
                    "quote_date": "2026-02-02", "quote_unit_price": 125,
                    "currency": "NGN", "unit_of_measure": "kg",
                },
            ]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        comparison = findings[
            findings["finding_type"] == "Supplier quotation comparison"
        ]
        self.assertEqual(len(comparison), 1)
        self.assertIn("25", comparison.iloc[0]["evidence"])
        self.assertIn("NGN", comparison.iloc[0]["evidence"])
        self.assertEqual(float(comparison.iloc[0]["leakage"]), 0.0)
        self.assertEqual(
            result["quality"]["detectors"]["Supplier quotation comparison"],
            "ready",
        )

    def test_unapproved_price_amendment_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-AMEND-001", "supplier": "Supplier A",
                "po_date": "2026-03-01", "ordered_qty": 10, "po_unit_price": 100,
            }]),
            "price_amendments": pd.DataFrame([{
                "amendment_id": "AMEND-001", "po_id": "PO-AMEND-001",
                "supplier_id": "SUP-A", "product_id": "ITEM-1",
                "original_unit_price": 100, "amended_unit_price": 115,
                "effective_date": "2026-03-02", "approval_status": "Pending",
                "currency": "NGN",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        amendment = findings[
            findings["finding_type"] == "Unapproved price amendment"
        ]
        self.assertEqual(len(amendment), 1)
        row = amendment.iloc[0]
        self.assertEqual(row["po_id"], "PO-AMEND-001")
        self.assertEqual(row["severity"], "High")
        self.assertEqual(float(row["leakage"]), 0.0)
        self.assertIn("Pending", row["evidence"])
        self.assertIn("difference 15 per unit", row["evidence"])
        self.assertEqual(
            result["quality"]["detectors"]["Unapproved price amendments"],
            "ready",
        )


    def test_payment_overage_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-PAY-001", "supplier": "Supplier A",
                "po_date": "2026-03-01", "ordered_qty": 10, "po_unit_price": 100,
            }]),
            "invoices": pd.DataFrame([{
                "invoice_id": "INV-PAY-001", "supplier_id": "SUP-A",
                "invoice_amount": 1000, "currency": "NGN",
            }]),
            "payments": pd.DataFrame([{
                "payment_id": "PAY-001", "invoice_id": "INV-PAY-001",
                "supplier_id": "SUP-A", "payment_amount": 1250,
                "payment_status": "paid", "currency": "NGN",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        overage = findings[findings["finding_type"] == "Payments exceed invoice amount"]
        self.assertEqual(len(overage), 1)
        row = overage.iloc[0]
        self.assertEqual(float(row["leakage"]), 250.0)
        self.assertEqual(row["severity"], "High")
        self.assertIn("invoice amount 1000 NGN", row["evidence"])
        self.assertIn("difference 250", row["evidence"])
        self.assertEqual(
            result["quality"]["detectors"]["Payments exceed invoice amount"],
            "ready",
        )

    def test_inventory_reorder_risk_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-STOCK-001", "supplier": "Supplier A",
                "po_date": "2026-03-01", "ordered_qty": 10, "po_unit_price": 100,
            }]),
            "inventory": pd.DataFrame([{
                "inventory_id": "STOCK-001", "product_id": "ITEM-1",
                "sku": "SKU-1", "warehouse": "Main",
                "stock_on_hand": 5, "reorder_level": 8,
                "as_of_date": "2026-03-10",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        stock = findings[
            findings["finding_type"] == "Inventory at or below reorder level"
        ]
        self.assertEqual(len(stock), 1)
        self.assertIn("stock 5, reorder level 8", stock.iloc[0]["evidence"])
        self.assertEqual(float(stock.iloc[0]["leakage"]), 0.0)
        self.assertEqual(
            result["quality"]["detectors"]["Inventory at or below reorder level"],
            "ready",
        )


    def test_rejected_receipt_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-QUALITY-001", "supplier": "Supplier A",
                "po_date": "2026-03-01", "ordered_qty": 10, "po_unit_price": 100,
            }]),
            "receipts": pd.DataFrame([{
                "receipt_id": "RCPT-QUALITY-001", "po_id": "PO-QUALITY-001",
                "supplier_id": "SUP-A", "quality_status": "Rejected",
                "rejected_qty": 4, "accepted_qty": 6,
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        rejected = findings[
            findings["finding_type"] == "Rejected or poor-quality receipt"
        ]
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected.iloc[0]["po_id"], "PO-QUALITY-001")
        self.assertIn("Rejected", rejected.iloc[0]["evidence"])
        self.assertIn("rejected quantity 4", rejected.iloc[0]["evidence"])
        self.assertEqual(float(rejected.iloc[0]["leakage"]), 0.0)
        self.assertEqual(
            result["quality"]["detectors"]["Rejected or poor-quality receipts"],
            "ready",
        )


    def test_rejected_requisition_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-REQ-001", "supplier": "Supplier A",
                "po_date": "2026-03-01", "ordered_qty": 10, "po_unit_price": 100,
                "requisition_id": "REQ-001",
            }]),
            "requisitions": pd.DataFrame([{
                "requisition_id": "REQ-001", "requisition_status": "Rejected",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        rejected = findings[
            findings["finding_type"] == "Purchase against rejected requisition"
        ]
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected.iloc[0]["po_id"], "PO-REQ-001")
        self.assertIn("REQ-001", rejected.iloc[0]["evidence"])
        self.assertIn("rejected", rejected.iloc[0]["evidence"].lower())
        self.assertEqual(float(rejected.iloc[0]["leakage"]), 0.0)
        self.assertEqual(
            result["quality"]["detectors"]["Purchases against rejected requisitions"],
            "ready",
        )


    def test_payment_without_matching_invoice_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-UNMATCHED-001", "supplier": "Supplier A",
                "po_date": "2026-03-01", "ordered_qty": 10, "po_unit_price": 100,
            }]),
            "invoices": pd.DataFrame([{
                "invoice_id": "INV-EXISTS-001", "supplier_id": "SUP-A",
                "invoice_amount": 1000, "currency": "NGN",
            }]),
            "payments": pd.DataFrame([{
                "payment_id": "PAY-UNMATCHED-001", "invoice_id": "INV-MISSING-001",
                "supplier_id": "SUP-A", "payment_amount": 450,
                "payment_status": "paid", "currency": "NGN",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        unmatched = findings[
            findings["finding_type"] == "Payment without matching invoice"
        ]
        self.assertEqual(len(unmatched), 1)
        row = unmatched.iloc[0]
        self.assertIn("PAY-UNMATCHED-001", row["evidence"])
        self.assertIn("INV-MISSING-001", row["evidence"])
        self.assertEqual(float(row["review_amount"]), 450.0)
        self.assertEqual(float(row["leakage"]), 0.0)
        self.assertEqual(row["severity"], "Medium")
        self.assertEqual(
            result["quality"]["detectors"]["Payment without matching invoice"],
            "ready",
        )

    def test_purchase_commitments_over_budget_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-BUDGET-001", "supplier": "Supplier A",
                "po_date": "2026-04-15", "ordered_qty": 10,
                "po_unit_price": 100, "currency": "NGN",
            }]),
            "budgets": pd.DataFrame([{
                "budget_id": "BUDGET-001", "budget_amount": 800,
                "period_start": "2026-04-01", "period_end": "2026-04-30",
                "budget_status": "Approved", "currency": "NGN",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        overrun = findings[
            findings["finding_type"] == "Purchase commitments exceed approved budget"
        ]
        self.assertEqual(len(overrun), 1)
        row = overrun.iloc[0]
        self.assertEqual(float(row["review_amount"]), 200.0)
        self.assertEqual(float(row["leakage"]), 0.0)
        self.assertEqual(row["severity"], "Medium")
        self.assertIn("committed value, not paid expenditure", row["evidence"])
        self.assertEqual(
            result["quality"]["detectors"]["Purchase commitments exceed approved budget"],
            "ready",
        )

    def test_payment_without_matching_purchase_order_flows_into_onboarding_findings(self):
        result = engine.onboard_tables({
            "orders": pd.DataFrame([{
                "po_id": "PO-VALID-001", "supplier_id": "SUP-1",
                "currency": "NGN", "po_total_amount": 1000,
                "po_date": "2026-04-10",
            }]),
            "payments": pd.DataFrame([{
                "payment_id": "PAY-UNMATCHED-001", "po_id": "PO-MISSING-001",
                "supplier_id": "SUP-1", "currency": "NGN",
                "payment_amount": 450, "payment_status": "Paid",
            }]),
        }, verbose=False, with_ml=False)

        findings = result["findings"]
        unmatched = findings[
            findings["finding_type"] == "Payment without matching purchase order"
        ]
        self.assertEqual(len(unmatched), 1)
        row = unmatched.iloc[0]
        self.assertEqual(row["entity"], "SUP-1")
        self.assertEqual(float(row["review_amount"]), 450.0)
        self.assertEqual(float(row["leakage"]), 0.0)
        self.assertIn("PAY-UNMATCHED-001", row["evidence"])
        self.assertIn("PO-MISSING-001", row["evidence"])
        self.assertEqual(
            result["quality"]["detectors"]["Payment without matching purchase order"],
            "ready",
        )

if __name__ == "__main__":
    unittest.main()
