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




    def test_onboarding_reports_readiness_for_all_thirty_three_controls(self):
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

        self.assertEqual(len(statuses), 33)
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
                "requisition_id", "product_id", "unit_of_measure",
            ]),
            "invoices": pd.DataFrame(columns=[
                "invoice_id", "invoice_number", "supplier", "supplier_id",
                "po_id", "invoice_qty", "invoice_amount", "currency", "product_id",
            ]),
            "suppliers": pd.DataFrame(columns=["supplier_id", "supplier", "supplier_status"]),
            "payments": pd.DataFrame(columns=[
                "payment_reference", "payment_id", "invoice_id", "payment_amount",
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
        }

        readiness = engine._supplemental_control_readiness(tables)

        self.assertEqual(len(readiness), 17)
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


    def test_defect_units_on_pending_or_cancelled_orders_are_not_confirmed_defects(self):
        """Separate contradictory defect records from delivered-order quality findings."""
        ledger = pd.DataFrame([
            {"po_id": "PO-DELIVERED", "supplier": "Supplier A", "ordered_qty": 100,
             "defective_units": 5, "po_status": "Delivered"},
            {"po_id": "PO-PENDING", "supplier": "Supplier A", "ordered_qty": 100,
             "defective_units": 5, "po_status": "Pending"},
            {"po_id": "PO-CANCELLED", "supplier": "Supplier A", "ordered_qty": 100,
             "defective_units": 5, "po_status": "Cancelled"},
        ])

        findings = engine.detect(ledger)
        confirmed = findings[findings["finding_type"] == "Defective goods"]
        inconsistent = findings[findings["finding_type"] == "Defect record/status inconsistency"]

        self.assertEqual(set(confirmed["po_ids"].explode()), {"PO-DELIVERED"})
        self.assertEqual(set(inconsistent["po_ids"].explode()), {"PO-PENDING", "PO-CANCELLED"})
        self.assertNotIn("PO-PENDING", confirmed["po_ids"].explode().tolist())
        self.assertNotIn("PO-CANCELLED", confirmed["po_ids"].explode().tolist())

    def test_defect_quantity_above_ordered_quantity_is_not_counted_as_defective_goods(self):
        """Reject impossible defect quantities from the confirmed defect rate."""
        ledger = pd.DataFrame([{
            "po_id": "PO-IMPOSSIBLE-DEFECTS", "supplier": "Supplier A",
            "ordered_qty": 10, "defective_units": 12, "po_status": "Delivered",
        }])

        findings = engine.detect(ledger)

        self.assertNotIn("Defective goods", set(findings["finding_type"]))

    def test_negotiated_price_variance_is_flagged_without_inventing_currency_exposure(self):
        """Surface a same-row rate gap while withholding monetary exposure if context is absent."""
        ledger = pd.DataFrame([{
            "po_id": "PO-NEGOTIATED-001", "supplier": "Supplier A",
            "ordered_qty": 100, "po_unit_price": 125.0,
            "negotiated_unit_price": 100.0, "po_total": 12500.0,
        }])

        findings = engine.detect(ledger)
        variance = findings[findings["finding_type"] == "Negotiated price variance"]

        self.assertEqual(len(variance), 1)
        self.assertEqual(variance.iloc[0]["po_ids"], ["PO-NEGOTIATED-001"])
        self.assertEqual(float(variance.iloc[0]["leakage"]), 0.0)
        self.assertIn("not confirmed loss", variance.iloc[0]["evidence"])
        self.assertIn("currency and unit-of-measure", variance.iloc[0]["evidence"])

    def test_negotiated_price_variance_quantifies_only_with_currency_and_unit_context(self):
        """Calculate a candidate amount only when currency and unit basis are explicit."""
        ledger = pd.DataFrame([{
            "po_id": "PO-NEGOTIATED-002", "supplier": "Supplier A",
            "ordered_qty": 10, "po_unit_price": 125.0,
            "negotiated_unit_price": 100.0, "currency": "NGN",
            "unit_of_measure": "each", "po_total": 1250.0,
        }])

        findings = engine.detect(ledger)
        variance = findings[findings["finding_type"] == "Negotiated price variance"]

        self.assertEqual(len(variance), 1)
        self.assertAlmostEqual(float(variance.iloc[0]["leakage"]), 250.0, places=6)
        self.assertIn("NGN", variance.iloc[0]["evidence"])
        self.assertIn("not confirmed loss", variance.iloc[0]["evidence"])


    def test_supplier_scorecard_withholds_overall_ranking_when_delivery_inputs_are_missing(self):
        """Expose quality/compliance metrics but do not invent on-time or fill rates."""
        ledger = pd.DataFrame([
            {"supplier": "Supplier A", "po_id": "A1", "po_status": "Delivered",
             "po_date": "2026-01-01", "received_date": "2026-01-05",
             "ordered_qty": 100, "defective_units": 2, "compliance_status": "Yes"},
            {"supplier": "Supplier A", "po_id": "A2", "po_status": "Delivered",
             "po_date": "2026-01-02", "received_date": "2026-01-08",
             "ordered_qty": 100, "defective_units": 4, "compliance_status": "No"},
        ])

        summary = engine.supplier_performance_summary(ledger)
        supplier = summary.iloc[0]

        self.assertTrue(pd.isna(supplier["on_time_rate"]))
        self.assertTrue(pd.isna(supplier["fill_rate"]))
        self.assertTrue(pd.isna(supplier["overall_score"]))
        self.assertAlmostEqual(float(supplier["defect_rate"]), 0.03, places=6)
        self.assertAlmostEqual(float(supplier["compliance_rate"]), 0.5, places=6)
        self.assertEqual(supplier["ranking_status"], "Insufficient comparable metrics")

    def test_supplier_scorecard_calculates_overall_score_when_all_core_metrics_exist(self):
        """Score suppliers only when on-time, fulfilment, quality and compliance are measurable."""
        ledger = pd.DataFrame([
            {"supplier": "Supplier A", "po_id": f"A{i+1}", "po_status": "Delivered",
             "po_date": f"2026-01-0{i+1}", "promised_date": promised,
             "received_date": f"2026-01-{day:02d}", "ordered_qty": 100,
             "received_qty": received, "defective_units": defects, "compliance_status": "Yes"}
            for i, (promised, day, received, defects) in enumerate([
                ("2026-01-09", 9, 100, 2), ("2026-01-10", 11, 90, 4),
                ("2026-01-12", 11, 100, 0), ("2026-01-08", 8, 100, 3),
                ("2026-01-11", 12, 85, 1),
            ])
        ])

        summary = engine.supplier_performance_summary(ledger)
        supplier = summary.iloc[0]

        self.assertAlmostEqual(float(supplier["on_time_rate"]), 0.6, places=6)
        self.assertAlmostEqual(float(supplier["on_time_data_coverage"]), 1.0, places=6)
        self.assertAlmostEqual(float(supplier["fill_rate"]), 0.95, places=6)
        self.assertAlmostEqual(float(supplier["fill_data_coverage"]), 1.0, places=6)
        self.assertAlmostEqual(float(supplier["defect_rate"]), 10 / 475, places=6)
        self.assertAlmostEqual(float(supplier["compliance_rate"]), 1.0, places=6)
        self.assertAlmostEqual(float(supplier["overall_score"]), (60 + 95 + (1 - 10 / 475) * 100 + 100) / 4, places=6)
        self.assertEqual(supplier["ranking_status"], "Comparable score available")


    def test_negotiated_price_variance_suppresses_gaps_below_materiality_threshold(self):
        """Do not turn small price differences into findings by default."""
        ledger = pd.DataFrame([{
            "po_id": "PO-NEGOTIATED-LOW", "supplier": "Supplier A",
            "ordered_qty": 100, "po_unit_price": 102.0,
            "negotiated_unit_price": 100.0,
        }])

        findings = engine.detect(ledger)

        self.assertNotIn("Negotiated price variance", set(findings["finding_type"]))


    def test_supplier_defect_rate_uses_received_quantity_when_available(self):
        """Quality rate should use delivered volume, not the original ordered quantity."""
        ledger = pd.DataFrame([
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": 80, "defective_units": 8, "compliance_status": "Yes"},
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": 100, "defective_units": 10, "compliance_status": "Yes"},
        ])

        supplier = engine.supplier_performance_summary(ledger).iloc[0]

        self.assertAlmostEqual(float(supplier["defect_rate"]), 0.10, places=6)
        self.assertAlmostEqual(float(supplier["defect_data_coverage"]), 1.0, places=6)

    def test_supplier_defect_rate_does_not_fall_back_to_ordered_qty_when_receipt_is_missing(self):
        """Missing receipt volume reduces quality coverage rather than mixing denominators."""
        ledger = pd.DataFrame([
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": 80, "defective_units": 8, "compliance_status": "Yes"},
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": pd.NA, "defective_units": 10, "compliance_status": "Yes"},
        ])

        supplier = engine.supplier_performance_summary(ledger).iloc[0]

        self.assertAlmostEqual(float(supplier["defect_rate"]), 0.10, places=6)
        self.assertAlmostEqual(float(supplier["defect_data_coverage"]), 0.5, places=6)


    def test_supplier_scorecard_excludes_invalid_receipt_quantities(self):
        """Negative and over-order receipts must not inflate fulfilment or quality scores."""
        ledger = pd.DataFrame([
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": 80, "defective_units": 8, "compliance_status": "Yes"},
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": -5, "defective_units": 0, "compliance_status": "Yes"},
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": 120, "defective_units": 0, "compliance_status": "Yes"},
            {"supplier": "Supplier A", "po_status": "Delivered", "ordered_qty": 100,
             "received_qty": 0, "defective_units": 0, "compliance_status": "Yes"},
        ])

        supplier = engine.supplier_performance_summary(ledger).iloc[0]

        self.assertAlmostEqual(float(supplier["fill_rate"]), 0.40, places=6)
        self.assertAlmostEqual(float(supplier["fill_data_coverage"]), 0.50, places=6)
        self.assertAlmostEqual(float(supplier["receipt_quantity_valid_coverage"]), 0.50, places=6)
        self.assertEqual(int(supplier["receipt_quantity_anomaly_count"]), 2)
        self.assertAlmostEqual(float(supplier["defect_rate"]), 0.10, places=6)
        self.assertAlmostEqual(float(supplier["defect_data_coverage"]), 0.25, places=6)



if __name__ == "__main__":
    unittest.main()
