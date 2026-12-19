"""Grounded procurement Q&A for the authenticated company workspace.

This module deliberately answers from the current workspace tables only.
It does not invent facts or silently treat skipped detectors as clean results.
"""
import re

import pandas as pd

from seepsight import plain, temporal_analytics


def _frame(value):
    return value if isinstance(value, pd.DataFrame) else pd.DataFrame()


def _money(currency, value):
    try:
        return f"{currency} {float(value):,.2f}"
    except (TypeError, ValueError):
        return f"{currency} 0.00"


def _contains(text, patterns):
    return any(re.search(pattern, text) for pattern in patterns)


def _evidence_for(evidence, finding_id):
    if evidence.empty or "finding_id" not in evidence.columns:
        return evidence.iloc[0:0]
    return evidence[evidence["finding_id"].astype(str) == str(finding_id)]


def answer_question(workspace, question):
    """Return an evidence-grounded answer and optional supporting table."""
    q = str(question or "").strip()
    if not q:
        return {"answer": "Please enter a procurement question.", "table": None}

    text = q.casefold()
    currency = workspace.get("cur", "NGN")
    findings = _frame(workspace.get("findings"))
    evidence = _frame(workspace.get("evidence"))
    exposure = _frame(workspace.get("exposure"))
    monthly = _frame(workspace.get("monthly"))
    log = workspace.get("log") or {}
    detectors = log.get("detectors") or {}
    skipped = [name for name, status in detectors.items() if str(status).casefold() != "ready"]

    def finish(message, table=None):
        if skipped:
            message += (
                "\n\nCoverage note: this analysis has checks that did not run: "
                + ", ".join(skipped)
                + ". Treat the results as incomplete until those checks are resolved."
            )
        return {"answer": message, "table": table}

    temporal_result = temporal_analytics.answer_question(
        workspace, q, currency=currency, finish=finish
    )
    if temporal_result is not None:
        return temporal_result

    supplier_performance_question = _contains(text, [
        r"best.*supplier", r"supplier.*best", r"best performing", r"top performing",
        r"supplier performance", r"performing supplier", r"rank suppliers",
        r"supplier ranking", r"most reliable supplier", r"strongest supplier",
    ])
    if findings.empty and not supplier_performance_question:
        if skipped:
            return finish(
                "I can't confirm that procurement is clear. No findings were saved, "
                "and some checks could not run. Resolve the missing data or mappings "
                "and rerun the analysis."
            )
        if detectors:
            return finish(
                "The recorded checks completed without producing a qualifying finding. "
                "That conclusion applies only to the checks and fields listed in this analysis."
            )
        return finish(
            "There is no completed procurement analysis in this workspace yet. "
            "Connect the source files and run the checks first."
        )

    # Supplier-specific questions should be scoped to the named supplier.
    supplier_names = set()
    if "supplier" in findings.columns:
        supplier_names.update(
            str(value) for value in findings["supplier"].dropna()
        )
    if "supplier_names" in findings.columns:
        for values in findings["supplier_names"].dropna():
            if isinstance(values, (list, tuple, set)):
                supplier_names.update(str(value) for value in values if value)
    if "entity" in findings.columns:
        supplier_names.update(
            str(value) for value in findings["entity"].dropna()
            if str(value).casefold() != "multiple suppliers"
        )
    if {"supplier"}.issubset(exposure.columns):
        supplier_names.update(
            str(value) for value in exposure["supplier"].dropna()
        )
    if "supplier" in evidence.columns:
        supplier_names.update(
            str(value) for value in evidence["supplier"].dropna()
        )
    supplier_names = sorted(supplier_names, key=len, reverse=True)
    matched_supplier = next(
        (name for name in supplier_names if name.casefold() in text), None
    )

    # List/count questions about the full set of findings.
    if _contains(text, [r"how many", r"number of", r"count", r"all findings", r"list (?:the )?(?:issues|findings)", r"what did you find"]) and not _contains(text, [r"invoice", r"overbill", r"overpric", r"price discrep", r"short deliver", r"quantity short", r"missing quantit", r"not fully receiv", r"under.?deliver", r"late deliver", r"delivery delay", r"slow approv", r"approval delay"]):
        counts = (
            findings.groupby(["finding_type", "severity"], dropna=False)
            .size().reset_index(name="count")
            .sort_values(["count", "severity"], ascending=[False, True])
        )
        message = f"I found {len(findings)} procurement finding(s) in this analysis."
        return finish(message, counts)

    # Compare potential exposure by finding/issue type.
    if _contains(text, [
        r"(?:issue|finding)\s+types?.*(?:most|highest|largest).*(?:exposure|impact)",
        r"(?:most|highest|largest).*(?:exposure|impact).*(?:issue|finding)\s+types?",
        r"which.*(?:issue|finding)\s+types?.*(?:contribute|account|responsible)",
    ]):
        if "finding_type" not in findings.columns or "identified_exposure" not in findings.columns:
            return finish("Finding-type exposure is not available in the saved analysis.")
        by_type = findings[["finding_type", "identified_exposure"]].copy()
        by_type["identified_exposure"] = pd.to_numeric(
            by_type["identified_exposure"], errors="coerce"
        ).fillna(0)
        by_type = (
            by_type.groupby("finding_type", dropna=False)["identified_exposure"]
            .sum().reset_index()
            .sort_values("identified_exposure", ascending=False)
        )
        by_type = by_type.rename(columns={
            "finding_type": "Issue type",
            "identified_exposure": "Potential exposure",
        })
        if by_type.empty:
            return finish("No finding-type exposure values are available in the saved analysis.")
        top = by_type.iloc[0]
        return finish(
            f"{top['Issue type']} contributes the highest recorded potential exposure at "
            f"{_money(currency, top['Potential exposure'])}. This ranks the issue types "
            "by the saved finding exposure; it is an amount to investigate, not a confirmed loss.",
            by_type,
        )

    # Supplier performance is a distinct question from supplier exposure.
    # Do not route "best performing supplier" into the highest-exposure answer.
    if supplier_performance_question:
        performance = _frame(workspace.get("supplier_performance"))
        if performance.empty or "supplier" not in performance.columns:
            return finish(
                "A supplier performance scorecard is not available for this saved analysis. "
                "Re-run the procurement analysis to generate the evidence-based supplier metrics."
            )
        score_values = (
            pd.to_numeric(performance["overall_score"], errors="coerce")
            if "overall_score" in performance.columns
            else pd.Series(float("nan"), index=performance.index)
        )
        if score_values.notna().any():
            ranked = performance.assign(_score=score_values).sort_values(
                "_score", ascending=False
            )
            winner = ranked.iloc[0]
            return finish(
                f"{winner['supplier']} has the highest comparable supplier performance score "
                f"({float(winner['_score']):.1f}/100) in this analysis. The score equally weights "
                "on-time delivery, quantity fulfilment, recorded quality and compliance. "
                "It is a screening indicator, not a substitute for contract-specific service levels.",
                ranked.drop(columns=["_score"]),
            )

        def top_supplier(metric, ascending=False, min_coverage=None, coverage_column=None):
            if metric not in performance.columns:
                return None
            values = pd.to_numeric(performance[metric], errors="coerce")
            eligible = values.notna()
            if min_coverage is not None and coverage_column in performance.columns:
                coverage = pd.to_numeric(performance[coverage_column], errors="coerce")
                eligible &= coverage.ge(min_coverage)
            candidates = performance.loc[eligible].copy()
            if candidates.empty:
                return None
            candidates["_metric"] = values.loc[eligible]
            return candidates.sort_values("_metric", ascending=ascending).iloc[0]

        best_compliance = top_supplier("compliance_rate", ascending=False)
        best_quality = top_supplier(
            "defect_rate", ascending=True, min_coverage=0.80,
            coverage_column="defect_data_coverage",
        )
        fastest_delivery = top_supplier(
            "avg_lead_days", ascending=True, min_coverage=0.80,
            coverage_column="delivery_date_coverage",
        )
        indicators = []
        if best_compliance is not None:
            indicators.append(
                f"highest recorded compliance is {best_compliance['supplier']} "
                f"({float(best_compliance['_metric']):.1%})"
            )
        if best_quality is not None:
            indicators.append(
                f"lowest recorded defect rate among suppliers with at least 80% defect-data "
                f"coverage is {best_quality['supplier']} "
                f"({float(best_quality['_metric']):.2%})"
            )
        if fastest_delivery is not None:
            indicators.append(
                f"shortest average order-to-delivery time among suppliers with at least 80% "
                f"delivery-date coverage is {fastest_delivery['supplier']} "
                f"({float(fastest_delivery['_metric']):.1f} days)"
            )
        table_columns = [
            column for column in [
                "supplier", "orders", "delivered_orders", "avg_lead_days",
                "delivery_date_coverage", "defect_rate", "defect_data_coverage",
                "compliance_rate", "compliance_data_coverage", "ranking_status",
            ] if column in performance.columns
        ]
        table = performance[table_columns].copy()
        if indicators:
            return finish(
                "I can't name one overall best-performing supplier because this dataset does not "
                "contain promised delivery dates or received quantities, so on-time delivery and "
                "quantity fulfilment cannot be measured. The strongest available indicators are: "
                + "; ".join(indicators)
                + ". These are separate dimensions, not an overall supplier ranking.",
                table,
            )
        return finish(
            "I can't rank suppliers reliably because the saved analysis does not contain enough "
            "comparable delivery, quality and compliance measures.",
            table,
        )

    # Highest exposure / supplier comparison.
    if _contains(text, [r"which supplier", r"top supplier", r"supplier.*(?:highest|most|largest)", r"who.*(?:cost|exposure|overpay)"]):
        if matched_supplier:
            if not exposure.empty and {"supplier", "total"}.issubset(exposure.columns):
                supplier_rows = exposure[
                    exposure["supplier"].astype(str).str.casefold()
                    == matched_supplier.casefold()
                ]
                amount = pd.to_numeric(
                    supplier_rows["total"], errors="coerce"
                ).fillna(0).sum()
            else:
                supplier_rows = pd.DataFrame()
                if {"supplier", "exposure"}.issubset(evidence.columns):
                    supplier_rows = evidence[
                        evidence["supplier"].astype(str).str.casefold()
                        == matched_supplier.casefold()
                    ]
                amount = pd.to_numeric(
                    supplier_rows.get("exposure", pd.Series(dtype="float64")),
                    errors="coerce",
                ).fillna(0).sum()

            if "supplier_names" in findings.columns:
                relevant = findings[
                    findings["supplier_names"].map(
                        lambda values: isinstance(values, (list, tuple, set))
                        and any(
                            str(value).casefold() == matched_supplier.casefold()
                            for value in values
                        )
                    )
                ]
            elif "supplier" in findings.columns:
                relevant = findings[
                    findings["supplier"].astype(str).str.casefold()
                    == matched_supplier.casefold()
                ]
            else:
                relevant = findings[
                    findings.get("entity", pd.Series(index=findings.index, dtype="object"))
                    .astype(str).str.casefold() == matched_supplier.casefold()
                ]
            return finish(
                f"{matched_supplier} appears in {len(relevant)} finding group(s) in this analysis, with "
                f"{_money(currency, amount)} in potential cost exposure to review. "
                "This is an investigation amount, not a confirmed loss."
            )
        if not exposure.empty and {"supplier", "total"}.issubset(exposure.columns):
            table = exposure[["supplier", "total"]].copy()
            table["total"] = pd.to_numeric(table["total"], errors="coerce").fillna(0)
            table = table.sort_values("total", ascending=False).head(10)
            if table.empty:
                return finish("The analysis does not show supplier-level cost exposure.")
            top = table.iloc[0]
            return finish(
                f"{top['supplier']} has the highest recorded potential cost exposure at "
                f"{_money(currency, top['total'])}. The table shows the leading suppliers. "
                "These amounts need invoice and purchase-order review; they are not confirmed losses.",
                table.rename(columns={"supplier": "Supplier", "total": "Potential exposure"}),
            )
        return finish("Supplier-level exposure is not available in the saved analysis.")

    # Monthly purchasing-spend trend from the saved analysis table.
    if _contains(text, [r"spend.*(?:over time|trend|month|change)", r"how.*spend.*change", r"purchas(?:ing|e).*spend.*(?:trend|change|over time)", r"monthly spend"]):
        if monthly.empty:
            return finish("The saved analysis does not contain a monthly purchasing-spend table, so I can't establish a spend trend. Re-run the analysis with dated purchase-order records.")
        month_col = next((col for col in ("po_month", "month", "period", "month_start", "date") if col in monthly.columns), None)
        spend_col = next((col for col in ("spend", "total_spend", "purchasing_spend", "amount") if col in monthly.columns), None)
        if not month_col or not spend_col:
            # A single saved spend row can support the limited conclusion that
            # one period is present, but without a month field it cannot support
            # a dated comparison or a trend.
            if len(monthly) == 1 and spend_col:
                single_spend = pd.to_numeric(
                    pd.Series([monthly.iloc[0][spend_col]]), errors="coerce"
                ).iloc[0]
                if pd.notna(single_spend):
                    return finish(
                        f"The saved analysis contains one purchasing-spend value: "
                        f"{_money(currency, single_spend)}. One month is not enough "
                        "to establish whether spend increased or decreased over time, "
                        "and the saved row does not identify its month."
                    )
            return finish("The saved monthly table is missing a recognized month or spend field. I can't safely calculate a purchasing-spend trend from it.")
        trend = monthly[[month_col, spend_col]].copy()
        trend[spend_col] = pd.to_numeric(trend[spend_col], errors="coerce")
        trend["_period"] = pd.to_datetime(trend[month_col], errors="coerce")
        trend = trend.dropna(subset=["_period", spend_col]).sort_values("_period")
        if trend.empty:
            return finish("The saved monthly table contains no valid month-and-spend values, so I can't establish a trend.")
        trend = trend.groupby("_period", as_index=False)[spend_col].sum().sort_values("_period")
        trend[month_col] = trend["_period"].dt.strftime("%Y-%m")
        trend = trend[[month_col, spend_col]].rename(columns={month_col: "Month", spend_col: "Purchasing spend"})
        first = float(trend.iloc[0]["Purchasing spend"])
        latest = float(trend.iloc[-1]["Purchasing spend"])
        first_month = str(trend.iloc[0]["Month"])
        latest_month = str(trend.iloc[-1]["Month"])
        if len(trend) == 1:
            message = f"The saved analysis contains purchasing spend for {latest_month} only: {_money(currency, latest)}. One month is not enough to establish whether spend increased or decreased over time."
        else:
            change = latest - first
            if first != 0:
                pct = (change / abs(first)) * 100
                direction = "increased" if change > 0 else "decreased" if change < 0 else "remained unchanged"
                message = f"Purchasing spend {direction} by {_money(currency, abs(change))} ({abs(pct):.1f}%) between {first_month} and {latest_month}, from {_money(currency, first)} to {_money(currency, latest)}. This compares the first and latest months in the saved analysis; it does not by itself explain why spend changed."
            else:
                message = f"Purchasing spend changed by {_money(currency, change)} between {first_month} and {latest_month}, from {_money(currency, first)} to {_money(currency, latest)}. The first month's spend is zero, so a percentage change is not meaningful."
        return finish(message, trend)

    # Total financial exposure and spend.
    if _contains(text, [r"how much", r"total.*(?:exposure|overpay|saving|spend|cost)", r"(?:exposure|overpayment).*(?:total|amount)", r"financial impact"]):
        amount = pd.to_numeric(findings.get("identified_exposure", pd.Series(dtype=float)), errors="coerce").fillna(0).sum()
        held = pd.to_numeric(findings.get("order_value_held_up", pd.Series(dtype=float)), errors="coerce").fillna(0).sum()
        spend = pd.to_numeric(monthly.get("spend", pd.Series(dtype=float)), errors="coerce").fillna(0).sum()
        return finish(
            f"The analysis reviewed {_money(currency, spend)} in purchasing spend. "
            f"It identified {_money(currency, amount)} in potential cost exposure and "
            f"{_money(currency, held)} associated with orders awaiting attention. "
            "These figures are different: potential exposure is not confirmed savings or recovered cash."
        )

    # Priorities.
    if _contains(text, [r"high priority", r"urgent", r"most serious", r"critical", r"what should.*first", r"where should.*start"]) and not _contains(text, [r"recommend", r"what should", r"next step", r"action plan", r"fix this"]):
        high = findings[findings.get("severity", pd.Series(index=findings.index, dtype=str)).astype(str).str.casefold().eq("high")]
        if high.empty:
            return finish("There are no findings labelled High priority in this analysis.")
        table = high[[c for c in ["finding_type", "supplier", "po_id", "severity", "identified_exposure"] if c in high.columns]].copy()
        message = f"There are {len(high)} High-priority finding(s). Start by checking the supporting purchase orders and invoices for these items."
        return finish(message, table)

    # Slow approval questions.
    if _contains(text, [r"approv", r"waiting for approval", r"approval delay"]):
        subset = findings[findings.get("finding_type", pd.Series(index=findings.index, dtype=str)).astype(str).eq("Slow approvals")]
        if subset.empty:
            status = detectors.get("Slow approvals")
            if status and str(status).casefold() != "ready":
                return finish(f"Slow-approval detection did not run successfully ({status}). I cannot conclude that approvals were timely.")
            return finish("No slow-approval findings were recorded. This means no approval delay crossed the configured threshold in the available records.")
        rows = []
        for _, row in subset.iterrows():
            ev = _evidence_for(evidence, row.get("finding_id"))
            rows.append(plain.what_we_found(row, ev, currency))
        return finish("Slow-approval findings:\n" + "\n".join(f"• {line}" for line in rows))

    # Late delivery.
    if _contains(text, [r"late deliver", r"delivery delay", r"arriv(?:e|ed) late", r"delayed order"]):
        subset = findings[findings.get("finding_type", pd.Series(index=findings.index, dtype=str)).astype(str).eq("Late delivery")]
        if subset.empty:
            return finish("No late-delivery findings were recorded in this analysis.")
        rows = [plain.what_we_found(row, _evidence_for(evidence, row.get("finding_id")), currency) for _, row in subset.iterrows()]
        return finish(f"I found {len(rows)} late-delivery finding(s):\n" + "\n".join(f"• {line}" for line in rows))

    # Short delivery.
    if _contains(text, [r"short deliver", r"quantity short", r"missing quantit", r"not fully receiv", r"under.?deliver"]):
        subset = findings[findings.get("finding_type", pd.Series(index=findings.index, dtype=str)).astype(str).eq("Short delivery")]
        if subset.empty:
            return finish("No short-delivery findings were recorded in this analysis.")
        rows = [plain.what_we_found(row, _evidence_for(evidence, row.get("finding_id")), currency) for _, row in subset.iterrows()]
        return finish(f"I found {len(rows)} short-delivery finding(s):\n" + "\n".join(f"• {line}" for line in rows))

    # Financial document-control questions must resolve to their own finding
    # types. A broad "invoice" match must not silently answer duplicate-invoice
    # or payment-reconciliation questions with invoice-price findings.
    financial_controls = [
        (r"duplicate\s+(?:supplier\s+)?invoices?|repeated\s+invoices?", "Duplicate invoice", "duplicate-invoice"),
        (r"duplicate\s+(?:payment\s+)?references?|repeated\s+payment\s+references?", "Duplicate payment reference", "duplicate-payment-reference"),
        (r"payments?\s+(?:that\s+)?(?:exceed|exceeded|above)\s+(?:the\s+)?invoice|overpaid\s+invoices?", "Payments exceed invoice amount", "payment over invoice"),
        (r"payments?\s+without\s+(?:a\s+)?matching\s+invoices?|unmatched\s+payments?", "Payment without matching invoice", "unmatched-payment"),
        (r"duplicate\s+(?:purchase\s+)?orders?|repeated\s+purchase\s+orders?", "Duplicate purchase order", "duplicate-purchase-order"),
    ]
    for pattern, finding_type, label in financial_controls:
        if re.search(pattern, text):
            subset = findings[
                findings.get("finding_type", pd.Series(index=findings.index, dtype=str))
                .astype(str).str.casefold().eq(finding_type.casefold())
            ]
            if subset.empty:
                return finish(f"No {label.replace('-', ' ')} findings were recorded in this analysis.")
            rows = []
            for _, row in subset.iterrows():
                details = []
                supporting = _evidence_for(evidence, row.get("finding_id"))
                evidence_row = supporting.iloc[0] if not supporting.empty else {}
                for field, field_label in (
                    ("supplier", "Supplier"),
                    ("po_id", "PO"),
                    ("invoice_id", "Invoice"),
                    ("invoice_number", "Invoice"),
                    ("payment_reference", "Payment reference"),
                ):
                    value = row.get(field)
                    if value is None or pd.isna(value) or not str(value).strip():
                        value = evidence_row.get(field)
                    if value is not None and not pd.isna(value) and str(value).strip():
                        details.append(f"{field_label}: {value}")
                amount = row.get("identified_exposure")
                if amount is not None and not pd.isna(amount):
                    details.append(f"Potential exposure: {currency} {float(amount):,.2f}" if currency else f"Potential exposure: {float(amount):,.2f}")
                rows.append("; ".join(details) if details else f"Finding ID: {row.get('finding_id', 'Not supplied')}")
            table_cols = [c for c in ("finding_type", "supplier", "po_id", "invoice_id", "invoice_number", "payment_reference", "severity", "identified_exposure") if c in subset.columns]
            table = subset[table_cols].copy() if table_cols else None
            return finish(f"I found {len(rows)} {label.replace('-', ' ')} finding(s):\\n" + "\\n".join(f"• {line}" for line in rows), table)

    # Invoice price / overbilling.
    if (
        _contains(text, [r"invoice", r"overpric", r"overbill", r"charged", r"price discrep"])
        and not _contains(text, [
            r"duplicate\s+(?:supplier\s+)?invoices?", r"repeated\s+invoices?",
            r"payments?\s+(?:exceed|exceeded|above)\s+(?:the\s+)?invoice",
            r"overpaid\s+invoices?", r"payments?\s+without\s+(?:a\s+)?matching\s+invoices?",
            r"unmatched\s+payments?",
        ])
    ):
        subset = findings[findings.get("finding_type", pd.Series(index=findings.index, dtype=str)).astype(str).eq("Invoice price above PO price")]
        if subset.empty:
            return finish("No invoice-price-above-order findings were recorded in this analysis.")
        rows = [plain.what_we_found(row, _evidence_for(evidence, row.get("finding_id")), currency) for _, row in subset.iterrows()]
        return finish(f"I found {len(rows)} invoice-price finding(s):\n" + "\n".join(f"• {line}" for line in rows))

    # Supplier performance questions include grouped findings. A grouped
    # finding may name several suppliers; its group-level exposure must not be
    # attributed in full to each supplier. Use supplier-level evidence amounts
    # when available, otherwise report the finding-group count without an
    # invented supplier-specific exposure.
    if matched_supplier:
        if "supplier_names" in findings.columns:
            grouped_match = findings["supplier_names"].map(
                lambda values: isinstance(values, (list, tuple, set))
                and any(
                    str(value).casefold() == matched_supplier.casefold()
                    for value in values
                )
            )
        else:
            grouped_match = pd.Series(False, index=findings.index)
        if "supplier" in findings.columns:
            direct_match = findings["supplier"].astype(str).str.casefold().eq(
                matched_supplier.casefold()
            )
        else:
            direct_match = pd.Series(False, index=findings.index)
        if "entity" in findings.columns:
            entity_match = findings["entity"].astype(str).str.casefold().eq(
                matched_supplier.casefold()
            )
        else:
            entity_match = pd.Series(False, index=findings.index)
        subset = findings[direct_match | grouped_match | entity_match]
        if subset.empty:
            return finish(f"No findings are currently associated with {matched_supplier}.")
        table = subset[[c for c in ["finding_type", "po_id", "severity", "identified_exposure"] if c in subset.columns]].copy()
        supplier_evidence = pd.DataFrame()
        if {"supplier", "exposure"}.issubset(evidence.columns):
            supplier_evidence = evidence[
                evidence["supplier"].astype(str).str.casefold().eq(
                    matched_supplier.casefold()
                )
            ]
        if not supplier_evidence.empty:
            amount = pd.to_numeric(
                supplier_evidence["exposure"], errors="coerce"
            ).fillna(0).sum()
            exposure_text = (
                f", with {_money(currency, amount)} in supplier-attributed "
                "potential cost exposure to review"
            )
        elif "supplier" in findings.columns and direct_match.any():
            amount = pd.to_numeric(
                subset.loc[direct_match, "identified_exposure"], errors="coerce"
            ).fillna(0).sum()
            exposure_text = (
                f", with {_money(currency, amount)} in recorded potential cost "
                "exposure to review"
            )
        else:
            exposure_text = (
                ". Supplier-specific exposure is not separately available for "
                "these grouped findings"
            )
        return finish(
            f"{matched_supplier} appears in {len(subset)} finding group(s){exposure_text}. "
            "Open each finding and inspect its supplier-level source evidence before contacting the supplier.",
            table,
        )

    # Ranked investigation plan grounded in current findings and recorded evidence.
    if _contains(text, [r"recommend", r"what should", r"next step", r"how can.*(?:improv|reduce|prevent)", r"action plan", r"fix this"]):
        if "finding_type" not in findings.columns:
            return finish("The saved findings do not contain issue types, so I cannot prepare an evidence-based action plan.")
        plan = findings.copy()
        plan["_exposure"] = pd.to_numeric(
            plan.get("identified_exposure", pd.Series(0, index=plan.index)),
            errors="coerce",
        ).fillna(0)
        plan["_severity"] = (
            plan.get("severity", pd.Series("Unrated", index=plan.index))
            .fillna("Unrated").astype(str).str.strip()
        )
        severity_order = {"critical": 0, "high": 1, "medium": 2, "moderate": 2, "low": 3}
        plan["_severity_rank"] = plan["_severity"].str.casefold().map(severity_order).fillna(4)
        ranked = (
            plan.groupby("finding_type", dropna=False)
            .agg(
                Severity=("_severity_rank", "min"),
                **{"Potential exposure": ("_exposure", "sum")},
                **{"Affected orders": ("affected_orders", "sum")} if "affected_orders" in plan.columns else {"Affected orders": ("_exposure", "size")},
            )
            .reset_index()
            .sort_values(["Severity", "Potential exposure"], ascending=[True, False])
        )
        ranked["Priority"] = range(1, len(ranked) + 1)
        ranked["Severity"] = ranked["Severity"].map(
            {0: "Critical", 1: "High", 2: "Medium", 3: "Low"}
        ).fillna("Unrated")
        ranked["Recommended next step"] = ranked["finding_type"].map(plain.ACTION).fillna(
            "Review the source records, confirm the issue and document the decision."
        )
        ranked = ranked.rename(columns={"finding_type": "Issue type"})
        ranked = ranked[[
            "Priority", "Issue type", "Severity", "Affected orders",
            "Potential exposure", "Recommended next step",
        ]]
        actions = [
            f"• {row['Priority']}. {row['Issue type']} ({row['Severity']}): {row['Recommended next step']}"
            for _, row in ranked.iterrows()
        ]
        return finish(
            "Recommended investigation order, ranked first by recorded severity and then by potential exposure:\n"
            + "\n".join(actions)
            + "\n\nExposure is an investigation amount, not confirmed loss or savings. Assign an owner and deadline in Cases and actions, then record the outcome; finance must confirm any recovered amount.",
            ranked,
        )

    # Explicit confidence / model reliability questions.
    if _contains(text, [r"model", r"prediction", r"early warning", r"accuracy", r"precision", r"recall", r"reliable"]):
        metrics = log.get("risk_model") or {}
        if not metrics:
            return finish("This saved analysis does not contain model-validation metrics, so I can't make a reliability claim about predictive warnings.")
        return finish(
            f"The saved model evaluation reports precision of {float(metrics.get('precision', 0)):.0%} "
            f"and recall of {float(metrics.get('recall', 0)):.0%}. Precision describes how often its warnings were correct in the evaluation; "
            "recall describes how many known problem cases it caught. These are test results, not a guarantee about future orders."
        )

    examples = (
        "Try asking: Which supplier has the highest potential exposure? "
        "How many invoice discrepancies were found? Which issues are high priority? "
        "Show me the short deliveries. What should we investigate first?"
    )
    return finish(
        "I couldn't match that question to a supported analysis in this workspace. "
        "I can answer questions about supplier exposure, findings, invoice prices, short deliveries, "
        "late deliveries, approval delays, model evaluation and recommended next steps. "
        + examples
    )
