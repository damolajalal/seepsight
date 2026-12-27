"""Persistent, page-aware entry point for Seepsight procurement investigations."""
import re

import pandas as pd
import streamlit as st

from seepsight import (
    agent_orchestrator,
    agent_tool_registry,
    ask_engine,
    action_recommendations,
    management_reports,
    opportunity_finder,
    supplier_price_dispersion,
    maverick_spend,
    purchase_splitting,
    demand_aggregation,
    requisition_intelligence,
    policy_monitor,
    contract_intelligence,
    contract_renewal_alerts,
    approval_limit_monitor,
    procurement_cycle_time,
    inventory_ageing,
    expiry_intelligence,
    excess_stock,
    stockout_risk,
    demand_forecasting,
    reorder_optimisation,
    receipt_quality,
    decision_simulator,
    spend_categorisation,
    budget_guard,
    supplier_cashflow,
    supplier_dependency,
    supplier_risk_profile,
    supplier_quote_comparison,
    supplier_switch_simulator,
    price_increase_impact,
    purchase_consolidation,
    procurement_maturity,
    intelligence_readiness,
    procurement_performance_benchmark,
    audit_evidence_pack,
    management_action_tracker,
    investigation_history,
    procurement_performance_report,
    savings_opportunity_tracker,
    procurement_alerts,
    financial_exposure_intelligence,
    supplier_alternative_coverage,
    supplier_duplicate_detection,
    finding_explanations,
    investigation_assistant,
    hybrid_retrieval,
    procurement_memory,
    semantic_retrieval,
    nvidia_authorization,
    nvidia_nim,
    firestore_db,
    workspace as workspace_module,
)


PAGE_TABLES = {
    "Overview": ("monthly", "findings", "evidence", "exposure"),
    "Analysis": ("monthly", "findings", "evidence", "exposure", "supplier_month", "commodity_month"),
    "Findings": ("findings", "evidence"),
    "Suppliers": ("supplier_month", "exposure"),
    "Supplier Scorecard": ("supplier_month",),
    "Check Before You Pay": ("findings", "evidence"),
    "Best Price Check": ("findings", "evidence"),
    "Price Trends": ("commodity_month",),
    "Reorder Planner": ("inventory",),
    "Goals & Performance": ("supplier_month", "monthly"),
}


def _page_frames(workspace, page_title):
    """Return only the saved workspace tables relevant to the current page."""
    names = PAGE_TABLES.get(str(page_title or ""), ("findings", "evidence"))
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    frames = {}
    for name in names:
        value = workspace.get(name)
        if not isinstance(value, pd.DataFrame):
            value = supplemental.get(name)
        if isinstance(value, pd.DataFrame) and not value.empty:
            frames[name] = value.copy()
    return frames


def _is_page_summary(question):
    text = str(question or "").casefold()
    return bool(re.search(
        r"\b(this page|the page|this screen|what am i looking at|summari[sz]e this|explain this page)\b",
        text,
    ))


def _page_summary(workspace, page_title):
    frames = _page_frames(workspace, page_title)
    if not frames:
        return {
            "answer": (
                f"You are viewing **{page_title}**. I can answer questions using the "
                "company's saved procurement analysis, but this page does not currently "
                "expose a populated summary table to the global agent."
            ),
            "table": None,
        }
    rows = []
    for name, frame in frames.items():
        rows.append({
            "Data area": name.replace("_", " ").title(),
            "Records available": len(frame),
            "Fields available": ", ".join(str(column) for column in frame.columns[:12]),
        })
    summary = pd.DataFrame(rows)
    return {
        "answer": (
            f"You're viewing **{page_title}**. The agent has selected the following "
            "company-workspace data areas as the context for this page. Ask a follow-up "
            "about any finding, supplier, transaction, price or trend to investigate it."
        ),
        "table": summary,
    }



def _active_page_filter_context():
    """Collect only non-sensitive, user-selected filter controls from Streamlit state."""
    try:
        state = st.session_state
        keys = list(state.keys())
    except Exception:
        return "Active page filters: unavailable."
    filter_terms = ("filter", "selected", "date_range", "granularity", "period")
    excluded_terms = ("auth", "token", "password", "secret", "credential", "email")
    entries = []
    for key in keys:
        key_text = str(key)
        lowered = key_text.casefold()
        if not any(term in lowered for term in filter_terms):
            continue
        if any(term in lowered for term in excluded_terms):
            continue
        try:
            value = state[key]
        except Exception:
            continue
        if isinstance(value, (str, int, float, bool)):
            rendered = str(value).strip()
        elif isinstance(value, (list, tuple)):
            rendered = ", ".join(str(item)[:60] for item in value[:10])
        else:
            continue
        if rendered:
            entries.append(f"{key_text}={rendered[:160]}")
    if not entries:
        return "Active page filters: none recorded."
    return "Active page filters: " + "; ".join(entries[:20])



def _page_evidence_context(workspace, page_title, max_rows=8):
    """Format a bounded, page-specific evidence snapshot with traceable row IDs."""
    frames = _page_frames(workspace, page_title)
    if not frames:
        return (
            f"Current page: {page_title}. "
            "No populated page-specific summary tables are available."
        )
    sections = [f"Current Seepsight page: {page_title}.", _active_page_filter_context()]
    for name, frame in frames.items():
        view = frame.head(max_rows).copy()
        sections.append(
            f"Page data area: {name}. Showing {len(view)} of {len(frame)} available rows."
        )
        sections.append("Available fields: " + ", ".join(str(col) for col in view.columns[:20]))
        id_columns = [
            col for col in (
                "finding_id", "po_id", "order_id", "supplier_id",
                "supplier", "product", "item", "month", "period",
            ) if col in view.columns
        ]
        if id_columns:
            view = view[id_columns + [col for col in view.columns if col not in id_columns][:12]]
        sections.append(view.to_string(index=False, max_rows=max_rows, max_cols=16))
    return "\n\n".join(sections)



def _evidence_reference_note(workspace, page_title, max_rows=8):
    """Return exact identifiers from page evidence without inventing references."""
    frames = _page_frames(workspace, page_title)
    evidence = frames.get("evidence")
    if not isinstance(evidence, pd.DataFrame) or evidence.empty:
        return ""
    identifier_columns = [
        column for column in (
            "finding_id", "po_id", "order_id", "invoice_id",
            "receipt_id", "supplier_id", "supplier",
        ) if column in evidence.columns
    ]
    if not identifier_columns:
        return ""
    references = evidence[identifier_columns].drop_duplicates().head(max_rows)
    lines = [
        "; ".join(
            f"{column}={str(row[column]).strip()}"
            for column in identifier_columns
            if pd.notna(row[column]) and str(row[column]).strip()
        )
        for _, row in references.iterrows()
    ]
    lines = [line for line in lines if line]
    if not lines:
        return ""
    coverage = f"Showing {len(references)} of {len(evidence)} available evidence rows."
    return "Evidence references (exact identifiers from the current page):\n- " + "\n- ".join(lines) + "\n" + coverage



def _compose_agent_context(retrieval_context, page_context, verified_answer, max_chars=40000):
    """Keep page evidence and deterministic results inside the bounded model context."""
    priority_context = (
        "\n\nPAGE-SPECIFIC EVIDENCE CONTEXT:\n"
        + str(page_context or "")
        + "\n\nDETERMINISTIC SEEPSIGHT RESULT (verified calculation):\n"
        + str(verified_answer or "")
    )
    priority_context = priority_context[-min(30000, max_chars):]
    retrieval_budget = max(0, max_chars - len(priority_context))
    return str(retrieval_context or "")[:retrieval_budget] + priority_context




def _finding_explanation_context(workspace, question):
    """Explain only an explicitly identified finding or an unambiguous singleton."""
    text = str(question or "").casefold()
    if not re.search(r"\b(explain|why|evidence|impact|investigat|what happened|next step)\b", text):
        return ""
    findings = workspace.get("findings")
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return ""
    candidates = []
    for _, row in findings.iterrows():
        finding_id = str(row.get("finding_id") or "").strip()
        finding_type = str(row.get("finding_type") or "").strip()
        entity = str(row.get("entity") or row.get("supplier") or "").strip()
        if finding_id and finding_id.casefold() in text:
            candidates.append(row)
        elif finding_type and finding_type.casefold() in text:
            candidates.append(row)
        elif entity and entity.casefold() in text:
            candidates.append(row)
    if not candidates and len(findings) == 1:
        candidates = [findings.iloc[0]]
    if not candidates:
        if len(findings) > 1:
            return (
                "A specific finding was not selected. Ask using its finding ID or "
                "finding type so the agent does not explain the wrong record."
            )
        return ""
    # A supplier or type can match multiple records. Do not collapse them into
    # one explanation or attach evidence from unrelated findings.
    unique = {}
    for row in candidates:
        key = str(row.get("finding_id") or f"{row.get('finding_type')}|{row.get('entity')}")
        unique[key] = row
    if len(unique) > 1:
        ids = [str(row.get("finding_id")) for row in unique.values() if str(row.get("finding_id") or "").strip()]
        return (
            "More than one finding matches that description. Specify one finding ID "
            + (", ".join(ids[:8]) if ids else "or a narrower finding type")
            + " before requesting a single-record explanation."
        )
    finding = next(iter(unique.values()))
    finding_id = str(finding.get("finding_id") or "").strip()
    evidence = workspace.get("evidence")
    if not isinstance(evidence, pd.DataFrame):
        evidence = pd.DataFrame()
    if finding_id and "finding_id" in evidence.columns:
        evidence = evidence[evidence["finding_id"].astype(str) == finding_id]
    else:
        evidence = evidence.iloc[0:0]
    explanation = finding_explanations.explain_finding(
        finding, evidence, str(workspace.get("cur") or "")
    )
    return finding_explanations.format_finding_explanation(explanation)

def _agent_text(value):
    """Convert a scalar workspace value to text without leaking NA markers."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        return ""
    return str(value).strip()


def _investigation_assistant_context(workspace, question):
    """Build a transaction investigation only for one safely selected finding."""
    text = str(question or "").casefold()
    if not re.search(r"\b(investigat|trace|reconcil|timeline|chronology|transaction trail|audit trail)\b", text):
        return ""
    findings = workspace.get("findings")
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return ""
    matches = []
    for _, row in findings.iterrows():
        finding_id = _agent_text(row.get("finding_id"))
        finding_type = _agent_text(row.get("finding_type"))
        entity = _agent_text(row.get("entity")) or _agent_text(row.get("supplier"))
        if finding_id and finding_id.casefold() in text:
            matches.append(row)
        elif finding_type and finding_type.casefold() in text:
            matches.append(row)
        elif entity and entity.casefold() in text:
            matches.append(row)
    if not matches and len(findings) == 1:
        matches = [findings.iloc[0]]
    unique = {}
    for row in matches:
        finding_id = _agent_text(row.get("finding_id"))
        if finding_id:
            unique[finding_id] = row
    if len(unique) != 1:
        if len(unique) > 1:
            return (
                "More than one finding matches this investigation request. "
                "Specify one finding ID: " + ", ".join(list(unique)[:8]) + "."
            )
        if len(findings) > 1:
            return (
                "A single finding was not selected. Include its finding ID "
                "so the transaction investigation does not attach unrelated records."
            )
        return ""
    finding_id = next(iter(unique))
    result = investigation_assistant.investigate_finding(workspace, finding_id)
    return investigation_assistant.format_investigation(result)



def _action_recommendation_context(workspace, question):
    """Recommend evidence-linked next steps without executing side effects."""
    text = str(question or "").casefold()
    if not re.search(r"\b(recommend|what should i do|next action|how should i address|how do i resolve)\b", text):
        return ""
    findings = workspace.get("findings")
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return ""
    matches = []
    for _, row in findings.iterrows():
        fid = _agent_text(row.get("finding_id"))
        kind = _agent_text(row.get("finding_type"))
        entity = _agent_text(row.get("entity")) or _agent_text(row.get("supplier"))
        if fid and fid.casefold() in text:
            matches.append(row)
        elif kind and kind.casefold() in text:
            matches.append(row)
        elif entity and entity.casefold() in text:
            matches.append(row)
    if not matches and len(findings) == 1:
        matches = [findings.iloc[0]]
    unique = {_agent_text(row.get("finding_id")): row for row in matches if _agent_text(row.get("finding_id"))}
    if len(unique) != 1:
        if len(unique) > 1:
            return "Several findings match. Specify one finding ID before I recommend a targeted action: " + ", ".join(list(unique)[:8]) + "."
        return "Specify a finding ID so the recommendation is grounded in one finding rather than unrelated records."
    result = action_recommendations.recommend_actions(workspace, next(iter(unique)))
    return action_recommendations.format_recommendations(result)


def _supplier_price_dispersion_context(workspace, question):
    """Compare historical supplier prices only for an authenticated company."""
    text = str(question or "").casefold()
    if not re.search(r"\b(supplier price dispersion|price differences between suppliers|compare supplier prices|supplier price comparison)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Supplier price dispersion is unavailable in the shared demo workspace; it uses company-scoped historical price records."
    company_id = str(workspace.get("company_id") or "").strip()
    if not company_id:
        return "Supplier price dispersion is unavailable because an authenticated company workspace could not be confirmed."
    try:
        from seepsight import firestore_db
        history_result = firestore_db.get_company_price_history(
            company_id, limit=2000, include_metadata=True
        )
        result = supplier_price_dispersion.analyse_supplier_price_dispersion(
            history_result.get("records", [])
        )
        rendered = supplier_price_dispersion.format_supplier_price_dispersion(result)
        if history_result.get("truncated"):
            rendered += "\n\nOnly the latest 2,000 company price records were available; older records may change the comparison."
        return rendered
    except Exception:
        return "Supplier price dispersion could not be calculated because company price history is currently unavailable. No comparison has been inferred."










def _supplier_duplicate_detection_context(workspace, question):
    """Screen the company supplier register for duplicate-master review candidates."""
    text = str(question or "").casefold()
    if not re.search(r"\b(duplicate suppliers?|supplier duplicates?|duplicate vendor|vendor duplicates?|supplier master duplicates?|same supplier|duplicate supplier records?)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Duplicate supplier screening requires a company supplier register; the shared demo is not used for this assessment."
    if not str(workspace.get("company_id") or "").strip():
        return "Duplicate supplier screening is unavailable because an authenticated company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    suppliers = workspace.get("suppliers")
    if not isinstance(suppliers, pd.DataFrame):
        suppliers = supplemental.get("suppliers")
    if not isinstance(suppliers, pd.DataFrame) or suppliers.empty:
        return "Duplicate supplier screening is inconclusive: no company supplier master register is available."
    result = supplier_duplicate_detection.detect_duplicate_suppliers(suppliers)
    return supplier_duplicate_detection.format_duplicate_supplier_report(result)

def _supplier_alternative_coverage_context(workspace, question):
    """Surface historically observed alternative suppliers without claiming qualification."""
    text = str(question or "").casefold()
    if not re.search(r"\b(supplier alternative coverage|alternative suppliers|alternative supplier|backup suppliers|backup supplier|supplier alternatives|second source|dual sourcing|multi sourcing|single source coverage)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Supplier alternative coverage requires company purchase-order and quotation evidence; the shared demo is not used for this assessment."
    if not str(workspace.get("company_id") or "").strip():
        return "Supplier alternative coverage is unavailable because an authenticated company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    def table(*names):
        return next((frame for name in names for frame in (workspace.get(name), supplemental.get(name))
                     if isinstance(frame, pd.DataFrame)), None)
    orders = table("purchase_orders", "orders")
    quotations = table("quotations", "quotes")
    products = table("products")
    suppliers = table("suppliers")
    result = supplier_alternative_coverage.analyse_supplier_alternative_coverage(
        orders, quotations, products, suppliers
    )
    return supplier_alternative_coverage.format_supplier_alternative_coverage(result)

def _supplier_quote_comparison_context(workspace, question):
    """Compare company quotations only when all critical join fields are present."""
    text = str(question or "").casefold()
    if not re.search(r"\b(supplier quote comparison|compare supplier quotes|compare quotations|quotation comparison|bid comparison|compare bids)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Supplier quote comparison requires company quotation records; the shared demo is not used for this assessment."
    if not str(workspace.get("company_id") or "").strip():
        return "Supplier quote comparison is unavailable because an authenticated company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    quotes = next((frame for frame in (
        workspace.get("quotations"), workspace.get("quotes"),
        supplemental.get("quotations"), supplemental.get("quotes"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if not isinstance(quotes, pd.DataFrame) or quotes.empty:
        return "Supplier quote comparison is inconclusive: no company quotation register is available."
    result = supplier_quote_comparison.compare_supplier_quotes(
        quotes, as_of_date=pd.Timestamp.now(tz="Africa/Lagos").date()
    )
    return supplier_quote_comparison.format_supplier_quote_comparison(result)














def _financial_exposure_intelligence_context(workspace, question):
    """Aggregate explicitly recorded potential exposure once per finding and currency."""
    text = str(question or "").casefold()
    if not re.search(r"\b(financial exposure intelligence|potential exposure analysis|aggregate potential exposure|exposure by currency|exposure intelligence)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Potential financial exposure analysis requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Potential financial exposure analysis is unavailable because a company workspace could not be confirmed."
    result = financial_exposure_intelligence.analyse_financial_exposure(workspace.get("findings"))
    return financial_exposure_intelligence.format_financial_exposure_intelligence(result)

def _procurement_alerts_context(workspace, question):
    """Surface read-only review alerts from recorded findings and action due dates."""
    text = str(question or "").casefold()
    if not re.search(r"\b(procurement alerts|alerts centre|alert center|show alerts|review alerts|procurement alert centre)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement alerts require company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Procurement alerts are unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    actions = supplemental.get("management_actions") if isinstance(supplemental, dict) else None
    if not isinstance(actions, pd.DataFrame):
        actions = workspace.get("management_actions")
    result = procurement_alerts.build_procurement_alerts(
        workspace.get("findings"), actions,
        as_of_date=pd.Timestamp.now(tz="Africa/Lagos").date()
    )
    return procurement_alerts.format_procurement_alerts(result)

def _savings_opportunity_tracker_context(workspace, question):
    """Track recorded savings opportunities without treating estimates as realised."""
    text = str(question or "").casefold()
    if not re.search(r"\b(savings opportunity tracker|track savings opportunities|savings pipeline|savings opportunity status)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Savings opportunity tracking requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Savings opportunity tracking is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    candidates = [supplemental.get("savings_opportunities") if isinstance(supplemental, dict) else None,
                  workspace.get("savings_opportunities")]
    frame = next((item for item in candidates if isinstance(item, pd.DataFrame)), None)
    if frame is None:
        return "No company savings_opportunities register is available. The agent will not invent opportunity values or realised savings."
    result = savings_opportunity_tracker.track_savings_opportunities(frame)
    return savings_opportunity_tracker.format_savings_opportunity_tracker(result)

def _procurement_performance_report_context(workspace, question):
    """Build a descriptive KPI report from the explicit company metric register."""
    text = str(question or "").casefold()
    if not re.search(r"\b(procurement performance report|performance summary report|procurement kpi report|procurement performance summary)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement performance reporting requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Procurement performance reporting is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    candidates = [supplemental.get("procurement_performance_metrics") if isinstance(supplemental, dict) else None,
                  workspace.get("procurement_performance_metrics")]
    frame = next((item for item in candidates if isinstance(item, pd.DataFrame)), None)
    if frame is None:
        return "No company procurement_performance_metrics register is available. The report will not infer KPI values from unrelated tables."
    result = procurement_performance_report.build_procurement_performance_report(frame)
    return procurement_performance_report.format_procurement_performance_report(result)

def _investigation_history_context(workspace, question):
    """Read an explicit investigation event log without inferring missing events."""
    text = str(question or "").casefold()
    if not re.search(r"\b(investigation history|investigation timeline|case history|history of investigation|investigation events)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Investigation history requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Investigation history is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    candidates = [supplemental.get("investigation_history") if isinstance(supplemental, dict) else None,
                  workspace.get("investigation_history")]
    frame = next((item for item in candidates if isinstance(item, pd.DataFrame)), None)
    if frame is None:
        return "No company investigation_history event register is available. The agent will not reconstruct events from assumptions."
    result = investigation_history.build_investigation_history(frame)
    return investigation_history.format_investigation_history(result)

def _management_action_tracker_context(workspace, question):
    """Report action status from an explicit company-owned action register."""
    text = str(question or "").casefold()
    if not re.search(r"\b(management action tracker|track management actions|open management actions|overdue actions|action status report)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Management action tracking requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Management action tracking is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    candidates = [supplemental.get("management_actions") if isinstance(supplemental, dict) else None,
                  workspace.get("management_actions")]
    frame = next((item for item in candidates if isinstance(item, pd.DataFrame)), None)
    if frame is None:
        return "No company management_actions register is available. The tracker will not invent actions, owners or due dates."
    result = management_action_tracker.track_management_actions(
        frame, as_of_date=pd.Timestamp.now(tz="Africa/Lagos").date()
    )
    return management_action_tracker.format_management_action_tracker(result)

def _audit_evidence_pack_context(workspace, question):
    """Assemble a source-linked evidence register from company findings."""
    text = str(question or "").casefold()
    if not re.search(r"\b(audit evidence pack|evidence pack|audit pack|evidence bundle)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Audit evidence pack assembly requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Audit evidence pack assembly is unavailable because a company workspace could not be confirmed."
    findings = workspace.get("findings")
    evidence = workspace.get("evidence")
    result = audit_evidence_pack.build_audit_evidence_pack(findings, evidence)
    return audit_evidence_pack.format_audit_evidence_pack(result)

def _procurement_performance_benchmark_context(workspace, question):
    """Compare explicit company metric cohorts on matching units and periods."""
    text = str(question or "").casefold()
    if not re.search(r"\b(procurement performance benchmark|benchmark procurement performance|compare supplier performance|internal supplier benchmark|performance peer comparison)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement performance benchmarking requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Procurement performance benchmarking is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    candidates = [supplemental.get("procurement_performance_metrics") if isinstance(supplemental, dict) else None,
                  workspace.get("procurement_performance_metrics")]
    frame = next((item for item in candidates if isinstance(item, pd.DataFrame) and not item.empty), None)
    if frame is None:
        return "No explicit company procurement_performance_metrics register is available. Supply entity, metric, value, unit and period fields; the agent will not infer benchmarks from unrelated tables."
    result = procurement_performance_benchmark.benchmark_procurement_performance(frame)
    return procurement_performance_benchmark.format_procurement_performance_benchmark(result)

def _intelligence_readiness_context(workspace, question):
    """Score source-data readiness for procurement intelligence in company data."""
    text = str(question or "").casefold()
    if not re.search(r"\b(intelligence readiness|data readiness score|procurement data readiness|readiness for procurement intelligence)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement intelligence readiness scoring requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Procurement intelligence readiness is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    tables = dict(supplemental) if isinstance(supplemental, dict) else {}
    tables.update({key: value for key, value in workspace.items() if isinstance(value, pd.DataFrame)})
    result = intelligence_readiness.assess_intelligence_readiness(tables)
    return intelligence_readiness.format_intelligence_readiness(result)

def _procurement_maturity_context(workspace, question):
    """Assess procurement data-evidence coverage for the authenticated company workspace."""
    text = str(question or "").casefold()
    if not re.search(r"\b(procurement maturity|maturity assessment|procurement maturity assessment|procurement maturity score)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement maturity assessment requires company data; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Procurement maturity assessment is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    tables = dict(supplemental) if isinstance(supplemental, dict) else {}
    tables.update({key: value for key, value in workspace.items() if isinstance(value, pd.DataFrame)})
    result = procurement_maturity.assess_procurement_maturity(tables)
    return procurement_maturity.format_procurement_maturity(result)

def _purchase_consolidation_context(workspace, question):
    """Compare explicit baseline and consolidated order-line scenarios."""
    text = str(question or "").casefold()
    if not re.search(r"\b(purchase consolidation|consolidate purchases|consolidate orders|order consolidation|bulk buying scenario)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Purchase consolidation simulation requires explicit company scenario inputs; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Purchase consolidation simulation is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    orders = next((frame for frame in (
        supplemental.get("purchase_consolidation_scenarios"),
        workspace.get("purchase_consolidation_scenarios"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if orders is None:
        return "Purchase consolidation is inconclusive: provide product ID, scenario (baseline/consolidated), order ID, quantity, unit price, currency and unit. No discount or operational feasibility will be assumed."
    result = purchase_consolidation.simulate_purchase_consolidation(orders)
    return purchase_consolidation.format_purchase_consolidation(result)

def _price_increase_impact_context(workspace, question):
    """Estimate the impact of explicit proposed price changes in company records."""
    text = str(question or "").casefold()
    if not re.search(r"\b(price increase impact|impact of price increase|supplier price increase|price rise impact|price change scenario)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Price increase impact analysis requires explicit company price-change inputs; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Price increase impact analysis is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    changes = next((frame for frame in (
        supplemental.get("price_change_scenarios"), supplemental.get("price_increases"),
        workspace.get("price_change_scenarios"), workspace.get("price_increases"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if changes is None:
        return "Price impact analysis is inconclusive: provide product ID, quantity, current unit price, proposed unit price, currency and unit. No quantity, price or FX rate will be assumed."
    result = price_increase_impact.analyse_price_increase_impact(changes)
    return price_increase_impact.format_price_increase_impact(result)

def _supplier_switch_simulator_context(workspace, question):
    """Compare explicit incumbent and alternative supplier records for company data."""
    text = str(question or "").casefold()
    if not re.search(r"\b(supplier switching|switch supplier|supplier switch simulator|compare switching suppliers|alternative supplier scenario)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Supplier switching simulation requires explicit company supplier options; shared demo records are not used."
    if not str(workspace.get("company_id") or "").strip():
        return "Supplier switching simulation is unavailable because a company workspace could not be confirmed."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    options = next((frame for frame in (
        supplemental.get("supplier_switch_options"), supplemental.get("supplier_options"),
        workspace.get("supplier_switch_options"), workspace.get("supplier_options"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if options is None:
        return "Supplier switching is inconclusive: provide explicit incumbent and alternative supplier rows with product ID, supplier ID, current supplier ID, unit price, currency and unit. Quantity and lead time are compared only when recorded."
    result = supplier_switch_simulator.compare_supplier_switches(options)
    return supplier_switch_simulator.format_supplier_switches(result)

def _supplier_risk_profile_context(workspace, question):
    text = str(question or "").casefold()
    if not re.search(r"\b(supplier risk profile|supplier risk assessment|supplier scorecard|supplier health profile|supplier risk overview)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Supplier risk profiles require company supplier-performance and purchase-order records; the shared demo is not used for this assessment."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    orders = next((f for f in (workspace.get("purchase_orders"), workspace.get("orders"), supplemental.get("purchase_orders"), supplemental.get("orders")) if isinstance(f, pd.DataFrame)), None)
    history = next((f for f in (workspace.get("supplier_month"), workspace.get("monthly_supplier"), supplemental.get("supplier_month"), supplemental.get("monthly_supplier")) if isinstance(f, pd.DataFrame)), None)
    if not isinstance(orders, pd.DataFrame) and not isinstance(history, pd.DataFrame):
        return "Supplier risk profile is inconclusive: company purchase-order or supplier-month evidence is unavailable."
    result = supplier_risk_profile.analyse_supplier_risk_profile(orders, history)
    return supplier_risk_profile.format_supplier_risk_profile(result)


def _supplier_dependency_context(workspace, question):
    text=str(question or "").casefold()
    if not re.search(r"\b(supplier dependency|supplier concentration|spend concentration|supplier reliance|single supplier reliance|supplier dependence)\b",text):
        return ""
    if not isinstance(workspace,dict) or workspace.get("demo_mode") or str(workspace.get("kind","")).casefold()=="demo":
        return "Supplier dependency analysis requires company purchase-order records; the shared demo is not used for this assessment."
    supplemental=workspace.get("supplemental_tables")
    supplemental=supplemental if isinstance(supplemental,dict) else {}
    orders=next((f for f in (workspace.get("purchase_orders"),workspace.get("orders"),supplemental.get("purchase_orders"),supplemental.get("orders")) if isinstance(f,pd.DataFrame)),None)
    if not isinstance(orders,pd.DataFrame):
        return "Supplier dependency analysis is inconclusive: no company purchase-order table is available."
    return supplier_dependency.format_supplier_dependency(supplier_dependency.analyse_supplier_dependency(orders))

def _supplier_cashflow_context(workspace, question):
    text=str(question or "").casefold()
    if not re.search(r"\b(supplier cashflow|supplier cash flow|payment schedule|outstanding invoices|overdue invoices|invoice ageing|invoice aging|payables ageing|payables aging|upcoming payments)\b",text):
        return ""
    if not isinstance(workspace,dict) or workspace.get("demo_mode") or str(workspace.get("kind","")).casefold()=="demo":
        return "Supplier cashflow analysis requires company invoice and payment records; the shared demo is not used for this assessment."
    supplemental=workspace.get("supplemental_tables")
    supplemental=supplemental if isinstance(supplemental,dict) else {}
    invoices=next((f for f in (workspace.get("invoices"),supplemental.get("invoices")) if isinstance(f,pd.DataFrame)),None)
    payments=next((f for f in (workspace.get("payments"),supplemental.get("payments")) if isinstance(f,pd.DataFrame)),None)
    if not isinstance(invoices,pd.DataFrame):
        return "Supplier cashflow analysis is inconclusive: no company invoice register is available."
    return supplier_cashflow.format_supplier_cashflow(supplier_cashflow.analyse_supplier_cashflow(invoices,payments))


def _budget_guard_context(workspace, question):
    text = str(question or "").casefold()
    if not re.search(r"\b(budget guard|budget overrun|budget utilisation|budget utilization|over budget|budget commitment|monitor budget|budget status)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Budget Guard requires company purchase commitments and budget records; the shared demo is not used for this assessment."
    supplemental=workspace.get("supplemental_tables")
    supplemental=supplemental if isinstance(supplemental,dict) else {}
    orders=next((f for f in (workspace.get("orders"),workspace.get("purchase_orders"),supplemental.get("orders"),supplemental.get("purchase_orders")) if isinstance(f,pd.DataFrame)),None)
    budgets=next((f for f in (workspace.get("budgets"),supplemental.get("budgets")) if isinstance(f,pd.DataFrame)),None)
    if not isinstance(orders,pd.DataFrame) or not isinstance(budgets,pd.DataFrame):
        return "Budget Guard is inconclusive: both company purchase-order commitments and budget records are required."
    return budget_guard.format_budget_guard(budget_guard.assess_budget_guard(orders,budgets))


def _spend_categorisation_context(workspace, question):
    """Classify company PO spend using explicit categories and cautious suggestions."""
    text = str(question or "").casefold()
    if not re.search(r"\b(spend categorisation|spend categorization|categorise spend|categorize spend|spend categories|spend classification|classify spend)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Spend categorisation requires company purchase-order records; the shared demo is not used for this assessment."
    supplemental=workspace.get("supplemental_tables")
    supplemental=supplemental if isinstance(supplemental,dict) else {}
    orders=next((f for f in (workspace.get("purchase_orders"),workspace.get("orders"),workspace.get("evidence"),supplemental.get("purchase_orders"),supplemental.get("orders"),supplemental.get("evidence")) if isinstance(f,pd.DataFrame)),None)
    if not isinstance(orders,pd.DataFrame):
        return "Spend categorisation is inconclusive: no company purchase-order table is available."
    return spend_categorisation.format_spend_categories(spend_categorisation.categorise_spend(orders))


def _demand_aggregation_context(workspace, question):
    """Aggregate recorded company requisition lines when explicitly requested."""
    text = str(question or "").casefold()
    if not re.search(r"\b(demand aggregation|aggregate demand|consolidate demand|combine requisitions|combine demand|group requisitions)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Demand aggregation requires company requisition-line records; the shared demo is not used for this assessment."
    supplemental=workspace.get("supplemental_tables")
    supplemental=supplemental if isinstance(supplemental,dict) else {}
    requisitions=next((f for f in (supplemental.get("requisition_lines"),supplemental.get("requisitions"),workspace.get("requisition_lines"),workspace.get("requisitions")) if isinstance(f,pd.DataFrame)),None)
    if not isinstance(requisitions,pd.DataFrame):
        return "Demand aggregation is inconclusive: no company requisition-line table is available."
    period="Weekly" if re.search(r"\b(week|weekly)\b",text) else "Monthly"
    return demand_aggregation.format_requisition_demand(demand_aggregation.aggregate_requisition_demand(requisitions,period=period))


def _requisition_intelligence_context(workspace, question):
    """Assess recorded requisition lifecycle only on explicit requisition intent."""
    text = str(question or "").casefold()
    if not re.search(r"\b(requisitions?|purchase requests?|approval cycle|approved requests|pending requests|rejected requests)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Purchase requisition intelligence requires the active company workspace; shared demo records are not used for this assessment."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    requisitions = next((
        frame for frame in (
            supplemental.get("requisitions"), workspace.get("requisitions"),
            supplemental.get("requisition_lines"), workspace.get("requisition_lines"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if requisitions is None:
        return "Purchase requisition intelligence is inconclusive: no company requisition records are available."
    orders = workspace.get("orders")
    if not isinstance(orders, pd.DataFrame):
        orders = supplemental.get("orders")
    result = requisition_intelligence.analyse_requisitions(
        requisitions, orders if isinstance(orders, pd.DataFrame) else None
    )
    return result["summary"]



def _contract_renewal_context(workspace, question, as_of=None):
    """Raise renewal-window alerts only from explicit contract notice settings."""
    text = str(question or "").casefold()
    if not re.search(r"\b(contract renewals?|renewal alerts?|renewal window|contracts? due for renewal)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Contract renewal monitoring requires the active company contract register; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    contracts = next((
        frame for frame in (
            supplemental.get("contracts"), supplemental.get("contract_register"),
            workspace.get("contracts"), workspace.get("contract_register"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if contracts is None:
        return "Contract renewal monitoring is inconclusive: no company contract register is available."
    result = contract_renewal_alerts.monitor_contract_renewals(contracts, as_of=as_of)
    return contract_renewal_alerts.format_renewal_alerts(result)


def _contract_intelligence_context(workspace, question):
    """Review contract register validity and traceable PO links on explicit intent."""
    text = str(question or "").casefold()
    if not re.search(r"\b(contract intelligence|contract register|contract coverage|contract validity|contract status|review contracts)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Contract intelligence requires the active company contract register; shared demo records are not used for this assessment."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    contracts = next((
        frame for frame in (
            supplemental.get("contracts"), supplemental.get("contract_register"),
            workspace.get("contracts"), workspace.get("contract_register"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    orders = next((
        frame for frame in (
            workspace.get("purchase_orders"), workspace.get("orders"),
            supplemental.get("purchase_orders"), supplemental.get("orders"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if contracts is None:
        return "Contract intelligence is inconclusive: no company contract register is available."
    result = contract_intelligence.analyse_contracts(contracts, orders)
    return contract_intelligence.format_contract_intelligence(result)


def _expiry_intelligence_context(workspace, question):
    """Check lot expiry using recorded expiry dates and company stock quantities."""
    text = str(question or "").casefold()
    if not re.search(r"\b(expiry|expiration|expiring stock|expired stock|near expiry|near expiration|best before)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Expiry intelligence requires stock-lot records from the active company workspace; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    inventory = next((
        frame for frame in (
            supplemental.get("inventory"), supplemental.get("stock_lots"),
            supplemental.get("inventory_lots"), workspace.get("inventory"),
            workspace.get("stock_lots"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if inventory is None:
        return "Expiry intelligence is inconclusive: no company stock-lot table is available."
    result = expiry_intelligence.analyse_expiry(inventory)
    return expiry_intelligence.format_expiry_analysis(result)


def _inventory_ageing_context(workspace, question):
    """Measure stock age from lot receipt dates, never from PO or snapshot dates."""
    text = str(question or "").casefold()
    if not re.search(r"\b(inventory ageing|inventory aging|stock ageing|stock aging|age of inventory|ageing of stock)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Inventory ageing requires dated stock records from the active company workspace; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    inventory = next((
        frame for frame in (
            supplemental.get("inventory"), supplemental.get("stock_lots"),
            supplemental.get("inventory_lots"), workspace.get("inventory"),
            workspace.get("stock_lots"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if inventory is None:
        return "Inventory ageing is inconclusive: no company inventory or stock-lot table is available."
    result = inventory_ageing.analyse_inventory_ageing(inventory)
    return inventory_ageing.format_inventory_ageing(result)



def _excess_stock_context(workspace, question):
    """Detect stock above an explicit company maximum; never infer a threshold."""
    text = str(question or "").casefold()
    if not re.search(r"\b(excess stock|overstock|over stocked|overstocked|stock above maximum|maximum stock level)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Excess-stock intelligence requires inventory records from the active company workspace; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    inventory = next((
        frame for frame in (
            supplemental.get("inventory"), supplemental.get("stock_lots"),
            supplemental.get("inventory_lots"), workspace.get("inventory"),
            workspace.get("stock_lots"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if inventory is None:
        return "Excess-stock analysis is inconclusive: no company inventory table is available."
    result = excess_stock.analyse_excess_stock(inventory)
    return excess_stock.format_excess_stock(result)



def _stockout_risk_context(workspace, question):
    """Estimate stock cover using company stock snapshots and dated consumption."""
    text = str(question or "").casefold()
    if not re.search(r"\b(stockout|stock-out|stock out|stockout risk|run out of stock|stock depletion)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Stockout intelligence requires inventory and usage records from the active company workspace; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    stock = next((frame for frame in (
        supplemental.get("inventory"), supplemental.get("stock"), workspace.get("inventory"),
    ) if isinstance(frame, pd.DataFrame)), None)
    usage = next((frame for frame in (
        supplemental.get("inventory_transactions"), supplemental.get("stock_issues"),
        supplemental.get("usage"), workspace.get("inventory_transactions"),
        workspace.get("stock_issues"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if stock is None or usage is None:
        return "Stockout risk is inconclusive: separate dated current-stock and consumption/issue records are required."
    result = stockout_risk.analyse_stockout_risk(stock, usage)
    return stockout_risk.format_stockout_risk(result)



def _demand_forecasting_context(workspace, question):
    """Project demand from company usage history; do not use shared demo fixtures."""
    text = str(question or "").casefold()
    if not re.search(r"\b(demand forecast|forecast demand|forecast usage|project demand|future demand)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Demand forecasting requires historical usage from the active company workspace; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    usage = next((frame for frame in (
        supplemental.get("inventory_transactions"), supplemental.get("stock_issues"),
        supplemental.get("usage"), supplemental.get("consumption"),
        workspace.get("inventory_transactions"), workspace.get("stock_issues"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if usage is None:
        return "Demand forecasting is inconclusive: no company consumption or stock-issue history is available."
    result = demand_forecasting.forecast_demand(usage)
    return demand_forecasting.format_demand_forecast(result)



def _reorder_optimisation_context(workspace, question):
    """Plan replenishment only from company stock, usage and explicit policy evidence."""
    text = str(question or "").casefold()
    if not re.search(r"\b(reorder optimisation|reorder optimization|reorder recommendation|reorder point|when should we reorder|how much should we reorder|replenishment planning)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Reorder optimisation requires inventory, dated usage and company replenishment-policy records; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    stock = next((frame for frame in (
        supplemental.get("inventory"), supplemental.get("stock"),
        workspace.get("inventory"), workspace.get("stock"),
    ) if isinstance(frame, pd.DataFrame)), None)
    usage = next((frame for frame in (
        supplemental.get("inventory_transactions"), supplemental.get("stock_issues"),
        supplemental.get("usage"), supplemental.get("consumption"),
        workspace.get("inventory_transactions"), workspace.get("stock_issues"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if stock is None or usage is None:
        return "Reorder planning is inconclusive: separate stock and dated consumption records are required."
    result = reorder_optimisation.optimise_reorder(stock, usage)
    return reorder_optimisation.format_reorder_optimisation(result)





def _decision_simulator_context(workspace, question):
    """Compare explicit procurement scenarios without inventing decision inputs."""
    text = str(question or "").casefold()
    if not re.search(r"\b(procurement decision simulation|decision simulator|simulate procurement|compare procurement scenarios|what if scenario)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement decision simulation requires explicit company scenario inputs; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    scenarios = next((frame for frame in (
        supplemental.get("decision_scenarios"), supplemental.get("procurement_scenarios"),
        workspace.get("decision_scenarios"), workspace.get("procurement_scenarios"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if scenarios is None:
        return "Decision simulation is inconclusive: provide an explicit scenario table with a Baseline and named alternatives, product ID, quantity, unit price, currency and unit. The agent will not invent scenario inputs."
    result = decision_simulator.simulate_procurement_decisions(scenarios)
    return decision_simulator.format_procurement_decisions(result)

def _receipt_quality_context(workspace, question):
    """Review goods receipt inspection outcomes from active company records."""
    text = str(question or "").casefold()
    if not re.search(r"\b(receipt quality|goods receipt quality|quality inspection|rejected receipts|poor quality receipts|damaged goods|inspection failures)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Goods receipt quality intelligence requires company receipt inspection records; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    receipts = next((frame for frame in (
        supplemental.get("receipts"), supplemental.get("goods_receipts"),
        workspace.get("receipts"), workspace.get("goods_receipts"),
    ) if isinstance(frame, pd.DataFrame)), None)
    if receipts is None:
        return "Goods receipt quality is inconclusive: no company receipt inspection table is available."
    result = receipt_quality.analyse_receipt_quality(receipts)
    return receipt_quality.format_receipt_quality(result)



def _procurement_cycle_context(workspace, question):
    """Measure observed procurement stage durations without assuming SLA targets."""
    text = str(question or "").casefold()
    if not re.search(r"\b(procurement cycle time|procurement lead time|approval turnaround|approval cycle time|requisition cycle|purchase to receipt time|invoice payment cycle)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement cycle-time analysis requires the active company transaction tables; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    tables = {
        "requisitions": next((f for f in (workspace.get("requisitions"), supplemental.get("requisitions")) if isinstance(f, pd.DataFrame)), None),
        "approvals": next((f for f in (workspace.get("approvals"), supplemental.get("approvals")) if isinstance(f, pd.DataFrame)), None),
        "orders": next((f for f in (workspace.get("purchase_orders"), workspace.get("orders"), supplemental.get("purchase_orders"), supplemental.get("orders")) if isinstance(f, pd.DataFrame)), None),
        "invoices": next((f for f in (workspace.get("invoices"), supplemental.get("invoices")) if isinstance(f, pd.DataFrame)), None),
    }
    result = procurement_cycle_time.analyse_procurement_cycles(tables)
    return procurement_cycle_time.format_procurement_cycles(result)


def _approval_limit_context(workspace, question):
    """Compare recorded approval steps with an explicit company authority matrix."""
    text = str(question or "").casefold()
    if not re.search(r"\b(approval limits?|approval authority|delegation of authority|approver limits?|over.?limit approvals?)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Approval limit monitoring requires the active company approval matrix and company purchase records; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    limits = next((
        frame for frame in (
            supplemental.get("approval_limits"), supplemental.get("approval_matrix"),
            supplemental.get("delegation_of_authority"), workspace.get("approval_limits"),
            workspace.get("approval_matrix"), workspace.get("delegation_of_authority"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    approvals = next((
        frame for frame in (
            supplemental.get("approvals"), workspace.get("approvals"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    orders = next((
        frame for frame in (
            workspace.get("purchase_orders"), workspace.get("orders"),
            supplemental.get("purchase_orders"), supplemental.get("orders"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if limits is None:
        return "No configured company approval authority matrix is available. I cannot infer approval limits from purchase values or approval history."
    result = approval_limit_monitor.monitor_approval_limits(approvals, orders, limits)
    return approval_limit_monitor.format_approval_limit_monitor(result)


def _policy_monitor_context(workspace, question):
    """Evaluate configured company policy rules against company PO records."""
    text = str(question or "").casefold()
    if not re.search(r"\b(procurement policy|policy compliance|policy monitor|policy violation|policy breaches|check.*policy|compliance with.*policy)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Procurement policy monitoring requires configured company policy and purchase records; shared demo records are not used."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    policies = next((
        frame for frame in (
            supplemental.get("policies"), supplemental.get("procurement_policies"),
            supplemental.get("policy_register"), workspace.get("policies"),
            workspace.get("procurement_policies"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    records = next((
        frame for frame in (
            workspace.get("purchase_orders"), workspace.get("orders"),
            supplemental.get("purchase_orders"), supplemental.get("orders"),
        ) if isinstance(frame, pd.DataFrame)
    ), None)
    if policies is None:
        return "No configured company procurement policy register is available. I cannot infer approval limits or policy requirements from purchase history alone."
    result = policy_monitor.monitor_policies(policies, records)
    return policy_monitor.format_policy_monitor(result)


def _purchase_splitting_context(workspace, question):
    """Review clustered sub-threshold orders against explicit approval limits."""
    text = str(question or "").casefold()
    if not re.search(r"\b(purchase splitting|split purchases|split purchase orders|order splitting|threshold avoidance)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Purchase-splitting review requires company purchase-order and approval-policy records; the shared demo is not used for this assessment."
    supplemental=workspace.get("supplemental_tables")
    supplemental=supplemental if isinstance(supplemental,dict) else {}
    frames=[workspace.get(k) for k in ("purchase_orders","orders","evidence")]
    frames += [supplemental.get(k) for k in ("purchase_orders","orders","evidence")]
    orders=next((f for f in frames if isinstance(f,pd.DataFrame) and {"po_id","po_date","supplier_id","currency"}.issubset(f.columns)),None)
    if not isinstance(orders,pd.DataFrame):
        return "Purchase-splitting review is inconclusive: exact PO, date, supplier and currency fields are unavailable."
    return purchase_splitting.format_purchase_splitting(purchase_splitting.detect_purchase_splitting(orders))


def _maverick_spend_context(workspace, question):
    """Review potential policy bypass using explicit company source evidence."""
    text = str(question or "").casefold()
    if not re.search(r"\b(maverick spend|maverick spending|off.?contract spend|off.?contract purchases|unapproved supplier purchases)\b", text):
        return ""
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return "Maverick-spend review requires company procurement and policy records; the shared demo is not used for this assessment."
    supplemental = workspace.get("supplemental_tables")
    supplemental = supplemental if isinstance(supplemental, dict) else {}
    order_frames = [workspace.get(k) for k in ("purchase_orders","orders","evidence")]
    order_frames += [supplemental.get(k) for k in ("purchase_orders","orders","evidence")]
    orders = next((f for f in order_frames if isinstance(f,pd.DataFrame) and {"po_id","supplier_id"}.issubset(f.columns)),None)
    suppliers = next((f for f in (supplemental.get("suppliers"),supplemental.get("supplier_master"),workspace.get("suppliers")) if isinstance(f,pd.DataFrame)),None)
    contracts = next((f for f in (supplemental.get("contracts"),supplemental.get("contract_register"),workspace.get("contracts")) if isinstance(f,pd.DataFrame)),None)
    if not isinstance(orders,pd.DataFrame):
        return "Maverick-spend review is inconclusive: no purchase-order table with exact PO and supplier IDs is available."
    result = maverick_spend.analyse_maverick_spend(
        orders,suppliers,contracts,
        contract_register_complete=workspace.get("contract_register_complete") is True,
    )
    return maverick_spend.format_maverick_spend(result)


def _opportunity_finder_context(workspace, question):
    """Find evidence-backed improvement candidates on explicit opportunity intent."""
    text = str(question or "").casefold()
    if not re.search(r"\b(opportunit|savings opportunity|where can we save|cost reduction|improvement areas)\b", text):
        return ""
    result = opportunity_finder.find_procurement_opportunities(workspace)
    return opportunity_finder.format_opportunities(result)


def _management_report_context(workspace, question):
    """Generate a deterministic report only when management-report intent is explicit."""
    text = str(question or "").casefold()
    if not re.search(r"\b(management report|executive report|procurement report|generate.*report|prepare.*report|board report)\b", text):
        return ""
    report = management_reports.generate_management_report(workspace)
    return management_reports.format_management_report(report)


def _investigate(workspace, question, page_title):
    """Plan the investigation, run deterministic analysis, then optionally reason with authorised AI."""
    plan = agent_orchestrator.build_investigation_plan(question, page_title, workspace)
    plan_validation = agent_orchestrator.validate_investigation_plan(plan)
    plan_context = agent_orchestrator.format_plan_for_context(plan)
    if not plan_validation.get("valid"):
        plan_context = (
            "Agent plan validation failed. Do not execute or rely on planned tool steps. "
            + "; ".join(plan_validation.get("errors") or [])
        )
    verified = ask_engine.answer_question(workspace, question)
    verified_answer = str(verified.get("answer") or "")
    management_report = _management_report_context(workspace, question)
    if management_report:
        verified_answer = management_report
    opportunities = _opportunity_finder_context(workspace, question)
    if opportunities:
        verified_answer = (verified_answer + "\n\n" + opportunities).strip()
    dispersion = _supplier_price_dispersion_context(workspace, question)
    if dispersion:
        verified_answer = (verified_answer + "\n\n" + dispersion).strip()
    maverick = _maverick_spend_context(workspace, question)
    if maverick:
        verified_answer = (verified_answer + "\n\n" + maverick).strip()
    requisition_result = _requisition_intelligence_context(workspace, question)
    renewal_result = _contract_renewal_context(workspace, question)
    if renewal_result:
        verified_answer = (verified_answer + "\n\n" + renewal_result).strip()
    contract_result = _contract_intelligence_context(workspace, question)
    if contract_result:
        verified_answer = (verified_answer + "\n\n" + contract_result).strip()
    expiry_result = _expiry_intelligence_context(workspace, question)
    if expiry_result:
        verified_answer = (verified_answer + "\n\n" + expiry_result).strip()
    inventory_age_result = _inventory_ageing_context(workspace, question)
    if inventory_age_result:
        verified_answer = (verified_answer + "\n\n" + inventory_age_result).strip()
    excess_stock_result = _excess_stock_context(workspace, question)
    if excess_stock_result:
        verified_answer = (verified_answer + "\n\n" + excess_stock_result).strip()
    stockout_result = _stockout_risk_context(workspace, question)
    if stockout_result:
        verified_answer = (verified_answer + "\n\n" + stockout_result).strip()
    demand_forecast_result = _demand_forecasting_context(workspace, question)
    if demand_forecast_result:
        verified_answer = (verified_answer + "\n\n" + demand_forecast_result).strip()
    reorder_result = _reorder_optimisation_context(workspace, question)
    if reorder_result:
        verified_answer = (verified_answer + "\n\n" + reorder_result).strip()
    decision_simulation_result = _decision_simulator_context(workspace, question)
    if decision_simulation_result:
        verified_answer = (verified_answer + "\n\n" + decision_simulation_result).strip()
    receipt_quality_result = _receipt_quality_context(workspace, question)
    if receipt_quality_result:
        verified_answer = (verified_answer + "\n\n" + receipt_quality_result).strip()
    cycle_time_result = _procurement_cycle_context(workspace, question)
    if cycle_time_result:
        verified_answer = (verified_answer + "\n\n" + cycle_time_result).strip()
    approval_limit_result = _approval_limit_context(workspace, question)
    if approval_limit_result:
        verified_answer = (verified_answer + "\n\n" + approval_limit_result).strip()
    policy_result = _policy_monitor_context(workspace, question)
    if policy_result:
        verified_answer = (verified_answer + "\n\n" + policy_result).strip()
    if requisition_result:
        verified_answer = (verified_answer + "\n\n" + requisition_result).strip()
    splitting = _purchase_splitting_context(workspace, question)
    if splitting:
        verified_answer = (verified_answer + "\n\n" + splitting).strip()
    demand = _demand_aggregation_context(workspace, question)
    if demand:
        verified_answer = (verified_answer + "\n\n" + demand).strip()
    categorisation = _spend_categorisation_context(workspace, question)
    if categorisation:
        verified_answer = (verified_answer + "\n\n" + categorisation).strip()
    budget_result = _budget_guard_context(workspace, question)
    if budget_result:
        verified_answer = (verified_answer + "\n\n" + budget_result).strip()
    cashflow_result = _supplier_cashflow_context(workspace, question)
    if cashflow_result:
        verified_answer = (verified_answer + "\n\n" + cashflow_result).strip()
    dependency_result = _supplier_dependency_context(workspace, question)
    if dependency_result:
        verified_answer = (verified_answer + "\n\n" + dependency_result).strip()
    duplicate_supplier_result = _supplier_duplicate_detection_context(workspace, question)
    if duplicate_supplier_result:
        verified_answer = (verified_answer + "\n\n" + duplicate_supplier_result).strip()
    alternative_coverage_result = _supplier_alternative_coverage_context(workspace, question)
    if alternative_coverage_result:
        verified_answer = (verified_answer + "\n\n" + alternative_coverage_result).strip()
    financial_exposure_result = _financial_exposure_intelligence_context(workspace, question)
    if financial_exposure_result:
        verified_answer = (verified_answer + "\n\n" + financial_exposure_result).strip()
    procurement_alerts_result = _procurement_alerts_context(workspace, question)
    if procurement_alerts_result:
        verified_answer = (verified_answer + "\n\n" + procurement_alerts_result).strip()
    savings_opportunity_result = _savings_opportunity_tracker_context(workspace, question)
    if savings_opportunity_result:
        verified_answer = (verified_answer + "\n\n" + savings_opportunity_result).strip()
    performance_report_result = _procurement_performance_report_context(workspace, question)
    if performance_report_result:
        verified_answer = (verified_answer + "\n\n" + performance_report_result).strip()
    investigation_history_result = _investigation_history_context(workspace, question)
    if investigation_history_result:
        verified_answer = (verified_answer + "\n\n" + investigation_history_result).strip()
    management_action_tracker_result = _management_action_tracker_context(workspace, question)
    if management_action_tracker_result:
        verified_answer = (verified_answer + "\n\n" + management_action_tracker_result).strip()
    audit_evidence_pack_result = _audit_evidence_pack_context(workspace, question)
    if audit_evidence_pack_result:
        verified_answer = (verified_answer + "\n\n" + audit_evidence_pack_result).strip()
    performance_benchmark_result = _procurement_performance_benchmark_context(workspace, question)
    if performance_benchmark_result:
        verified_answer = (verified_answer + "\n\n" + performance_benchmark_result).strip()
    intelligence_readiness_result = _intelligence_readiness_context(workspace, question)
    if intelligence_readiness_result:
        verified_answer = (verified_answer + "\n\n" + intelligence_readiness_result).strip()
    procurement_maturity_result = _procurement_maturity_context(workspace, question)
    if procurement_maturity_result:
        verified_answer = (verified_answer + "\n\n" + procurement_maturity_result).strip()
    purchase_consolidation_result = _purchase_consolidation_context(workspace, question)
    if purchase_consolidation_result:
        verified_answer = (verified_answer + "\n\n" + purchase_consolidation_result).strip()
    price_impact_result = _price_increase_impact_context(workspace, question)
    if price_impact_result:
        verified_answer = (verified_answer + "\n\n" + price_impact_result).strip()
    supplier_switch_result = _supplier_switch_simulator_context(workspace, question)
    if supplier_switch_result:
        verified_answer = (verified_answer + "\n\n" + supplier_switch_result).strip()
    quote_comparison_result = _supplier_quote_comparison_context(workspace, question)
    if quote_comparison_result:
        verified_answer = (verified_answer + "\n\n" + quote_comparison_result).strip()
    risk_profile_result = _supplier_risk_profile_context(workspace, question)
    if risk_profile_result:
        verified_answer = (verified_answer + "\n\n" + risk_profile_result).strip()
    finding_explanation = _finding_explanation_context(workspace, question)
    if finding_explanation:
        verified_answer = (verified_answer + "\n\n" + finding_explanation).strip()
    investigation_context = _investigation_assistant_context(workspace, question)
    recommendation_context = _action_recommendation_context(workspace, question)
    if recommendation_context:
        verified_answer = (verified_answer + "\n\n" + recommendation_context).strip()
    if investigation_context:
        verified_answer = (verified_answer + "\n\n" + investigation_context).strip()
    reference_note = _evidence_reference_note(workspace, page_title)
    verified_answer = (verified_answer + "\n\n" + reference_note).strip() if reference_note else verified_answer
    if not plan_validation.get("valid"):
        verified_answer = (
            verified_answer
            + "\n\n**Agent planning safeguard.** "
            + "The proposed tool plan did not pass validation, so no planned tool or external action was executed. "
            + "The deterministic answer above is retained."
        ).strip()
    if plan.get("requires_approval"):
        action_step = next(
            (step for step in plan.get("steps", []) if step.get("execution") == "approval_required"),
            {},
        )
        account = st.session_state.get("seepsight_auth")
        account = account if isinstance(account, dict) else {}
        permission = agent_tool_registry.check_tool_permission(
            action_step.get("tool_name"),
            workspace,
            authenticated_company_id=str(account.get("company_id") or ""),
            authenticated_user_id=str(account.get("uid") or ""),
            approval_granted=False,
        )
        if permission.get("status") == "not_authorised":
            boundary = (
                "**Action blocked by company access controls.** "
                + str(permission.get("reason") or "The action is not authorised.")
            )
        else:
            boundary = (
                "**Approval required before action.** "
                + "This is only a proposed action: no approval request has been submitted, and nothing has been created, assigned, sent, approved or modified."
            )
        verified_answer = (verified_answer + "\n\n" + boundary).strip()
    account = st.session_state.get("seepsight_auth")
    account = account if isinstance(account, dict) else {}
    authenticated_company_id = str(account.get("company_id") or "").strip()
    workspace_company_id = str(workspace.get("company_id") or "").strip()
    uid = str(account.get("uid") or "").strip()

    # Fail closed if the active workspace does not belong to the signed-in
    # company. Never use a workspace-supplied ID as a substitute for auth.
    if (
        workspace.get("demo_mode")
        or not authenticated_company_id
        or not workspace_company_id
        or workspace_company_id != authenticated_company_id
        or not uid
    ):
        return {**verified, "answer": verified_answer}
    company_id = authenticated_company_id
    try:
        authorised = bool(nvidia_authorization.get_authorization(uid, company_id))
    except Exception:
        authorised = False
    if not authorised or not nvidia_nim.is_configured():
        return {**verified, "answer": verified_answer}

    try:
        retrieval_question = (
            f"Current Seepsight page: {page_title}. "
            f"Prioritise evidence relevant to this page. User question: {question} "
            f"Investigation plan: {plan_context}"
        )
        context = hybrid_retrieval.retrieve_workspace_context(
            workspace,
            retrieval_question,
            cases=workspace_module.cases(),
            company_id=company_id,
        )
        context = str(context or "").strip()
        semantic_note = ""
        if context:
            try:
                # Semantic ranking runs only after the authenticated company,
                # matching workspace, owner-consent and API-key gates above.
                context = semantic_retrieval.semantic_rank_context(question, context)
            except Exception:
                # Keep lexical retrieval available when the embedding service
                # is unavailable; deterministic Seepsight calculations remain
                # authoritative and are always included below.
                semantic_note = (
                    "Semantic ranking was unavailable; the agent retained "
                    "company-scoped keyword retrieval and verified calculations."
                )
        # Memory is supplemental context only. It is loaded after the verified
        # company-owner authorisation gate and remains scoped to this dataset.
        try:
            dataset_group_id = str(
                workspace.get("dataset_group_id") or workspace.get("analysis_id") or ""
            ).strip() or None
            memories = procurement_memory.get_company_memory(
                company_id, dataset_group_id=dataset_group_id, limit=40
            )
            memory_context = procurement_memory.format_memory_context(
                memories, max_items=20, max_chars=6000
            )
        except Exception:
            memory_context = ""
        if memory_context:
            context = context + "\n\n" + memory_context
        if semantic_note:
            context = context + "\n\n" + semantic_note
        if not context:
            return {**verified, "answer": verified_answer}
        page_context = _page_evidence_context(workspace, page_title)
        # Reserve space for page rows and deterministic results so a full
        # retrieval context cannot truncate the context that makes this page-aware.
        bounded_context = _compose_agent_context(
            context + "\\n\\n" + plan_context, page_context, verified_answer
        )
        ai_result = nvidia_nim.answer_question(question, bounded_context)
        ai_text = str(ai_result.get("text") or "").strip()
        if not ai_text:
            return {**verified, "answer": verified_answer}
        return {
            "answer": (
                "**AI agent investigation**\n\n"
                + ai_text
                + "\n\n**Seepsight verified result**\n\n"
                + verified_answer
            ),
            "table": verified.get("table"),
        }
    except Exception:
        return {
            "answer": (
                verified_answer
                + "\n\n**AI reasoning was unavailable.** "
                + "The verified Seepsight result is unchanged."
            ),
            "table": verified.get("table"),
        }



def _approval_request_for_question(workspace, question, page_title):
    """Build one explicit, bounded approval request; never execute its action."""
    if not isinstance(workspace, dict):
        return None
    if workspace.get("demo_mode") or str(workspace.get("kind") or "").casefold() == "demo":
        return None
    company_id = str(workspace.get("company_id") or "").strip()
    if not company_id:
        return None
    plan = agent_orchestrator.build_investigation_plan(
        question, page_title, workspace
    )
    validation = agent_orchestrator.validate_investigation_plan(plan)
    if not validation.get("valid"):
        return None
    action_steps = [
        step for step in plan.get("steps", [])
        if step.get("execution") == "approval_required"
    ]
    if len(action_steps) != 1:
        return None
    step = action_steps[0]
    spec = agent_tool_registry.get_tool_spec(step.get("tool_name"))
    if not spec or not spec.get("requires_approval"):
        return None

    evidence_refs = []
    evidence = _page_frames(workspace, page_title).get("evidence")
    if isinstance(evidence, pd.DataFrame) and not evidence.empty:
        id_columns = [
            column for column in (
                "finding_id", "po_id", "order_id", "invoice_id",
                "receipt_id", "supplier_id",
            ) if column in evidence.columns
        ]
        if id_columns:
            for _, row in evidence[id_columns].drop_duplicates().head(25).iterrows():
                for column in id_columns:
                    value = row.get(column)
                    if pd.notna(value) and str(value).strip():
                        reference = f"{column}={str(value).strip()}"[:160]
                        if reference not in evidence_refs:
                            evidence_refs.append(reference)
                        break
    objective = str(question or "").strip()[:1000]
    return {
        "tool_name": str(step["tool_name"]),
        "summary": (
            f"Requested action: {step['tool_name']}. "
            f"Page: {str(page_title or 'Unknown')[:120]}. "
            f"Objective: {objective}"
        )[:1000],
        "objective": objective,
        "evidence_refs": evidence_refs[:25],
    }


def render(workspace, page_title):
    """Render the persistent quick-investigation agent above the selected page."""
    if not isinstance(workspace, dict):
        return
    company_id = str(workspace.get("company_id") or "workspace").strip()
    dataset_id = str(
        workspace.get("dataset_group_id") or workspace.get("analysis_id") or "latest"
    ).strip()
    page_key = re.sub(r"[^a-z0-9]+", "_", str(page_title or "page").casefold()).strip("_")
    state_key = f"global_agent_{company_id}_{dataset_id}_{page_key}"
    answer_key = f"{state_key}_answer"

    with st.container(border=True):
        left, right = st.columns([5, 1])
        with left:
            st.markdown("#### Seepsight AI Agent")
            st.caption(
                f"Current page: {page_title} · Evidence-grounded company-workspace investigation"
            )
            st.caption(
                "Deterministic Seepsight analysis is always used first. External AI reasoning "
                "is available only when the company has explicitly authorised it and the model is configured."
            )
        with right:
            st.page_link("pages/ask.py", label="Full agent", icon=":material/open_in_new:")
        with st.form(f"{state_key}_form", clear_on_submit=True):
            question = st.text_input(
                "Ask about this page or your procurement data",
                placeholder=f"Investigate something on {page_title}…",
                label_visibility="collapsed",
                max_chars=1000,
            )
            submitted = st.form_submit_button(
                "Investigate",
                type="primary",
                use_container_width=True,
            )

    if submitted and str(question or "").strip():
        clean_question = str(question).strip()
        if _is_page_summary(clean_question):
            result = _page_summary(workspace, page_title)
        else:
            result = _investigate(workspace, clean_question, page_title)
        st.session_state[answer_key] = {
            "question": clean_question,
            "answer": result.get("answer", "No answer was returned."),
            "table": result.get("table"),
            "page_title": page_title,
            "approval_request": _approval_request_for_question(
                workspace, clean_question, page_title
            ),
        }

    saved = st.session_state.get(answer_key)
    if isinstance(saved, dict):
        with st.container(border=True):
            st.caption(f"Agent investigation · {saved.get('page_title') or page_title}")
            st.markdown(f"**{saved.get('question', '')}**")
            st.markdown(saved.get("answer", ""))
            table = saved.get("table")
            if isinstance(table, pd.DataFrame) and not table.empty:
                st.dataframe(table, hide_index=True, use_container_width=True)

            approval_request = saved.get("approval_request")
            account = st.session_state.get("seepsight_auth") or {}
            requester_uid = str(account.get("uid") or "").strip()
            is_company_workspace = (
                bool(workspace.get("company_id"))
                and not workspace.get("demo_mode")
                and str(workspace.get("kind") or "").casefold() != "demo"
            )
            if approval_request and is_company_workspace and requester_uid:
                st.divider()
                st.markdown("**Proposed action — owner review required**")
                st.write(approval_request.get("summary", ""))
                st.caption(
                    "Submitting this request records it for the verified company owner. "
                    "It does not create a Jira issue, send a message, modify a record or execute the action."
                )
                request_id = str(saved.get("approval_request_id") or "").strip()
                if request_id:
                    st.success(
                        f"Approval request submitted: {request_id} "
                        f"({saved.get('approval_request_status', 'pending')})."
                    )
                elif st.button(
                    "Request owner approval",
                    key=f"{state_key}_request_approval",
                    type="secondary",
                    use_container_width=True,
                ):
                    try:
                        created = firestore_db.create_agent_approval_request(
                            str(workspace.get("company_id")),
                            approval_request,
                            workspace,
                        )
                        saved["approval_request_id"] = str(created.get("request_id") or "")
                        saved["approval_request_status"] = str(created.get("status") or "pending")
                        st.session_state[answer_key] = saved
                        st.success(
                            "Approval request submitted for owner review. "
                            "No external action was executed."
                        )
                        st.rerun()
                    except Exception as exc:
                        st.error(
                            "Approval request was not submitted. "
                            f"Reason: {type(exc).__name__}."
                        )
