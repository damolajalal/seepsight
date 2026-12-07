"""Company-scoped, question-aware entry point for Seepsight Hybrid AI."""

import logging
from pathlib import Path

import streamlit as st

from seepsight import ask_engine, hybrid_ai, hybrid_retrieval, ui, workspace

logger = logging.getLogger(__name__)
auth = st.session_state.get("seepsight_auth") or {}
company_workspace = workspace.current(allow_empty=True)
DEMO_ROOT = Path(__file__).resolve().parents[1] / "data" / "demo"
DEMO_OPTIONS = {
    "Company A · Procurement risk demo": ("company_a", "Demo Company A"),
    "Company B · Supplier performance demo": ("company_b", "Demo Company B"),
}

# A demo workspace is session-only and must never be treated as a customer's
# persisted company analysis. Load the selected bundled pack directly.
if company_workspace is not None and not company_workspace.get("demo_mode"):
    data_source = st.radio(
        "Evidence source",
        ["My company workspace", "Synthetic demo dataset"],
        horizontal=True,
        key="hybrid_ai_evidence_source",
    )
else:
    data_source = "Synthetic demo dataset"
    st.info(
        "No saved company analysis is currently loaded. You can still ask Gemini "
        "questions about the read-only synthetic demo datasets."
    )

is_demo = data_source == "Synthetic demo dataset"
if is_demo:
    demo_label = st.selectbox(
        "Choose demo dataset", list(DEMO_OPTIONS), key="hybrid_ai_demo_dataset"
    )
    folder_name, company_name = DEMO_OPTIONS[demo_label]
    w = workspace.load_pack(str(DEMO_ROOT / folder_name), company_name, "demo")
    w["demo_mode"] = True
    w["session_only"] = True
    w["company_id"] = None
else:
    w = company_workspace
    company_name = str(w.get("name") or "Your company")

ui.page_header(
    "Ask Gemini Hybrid AI",
    (
        "Ask Gemini about the demo findings, supplier records, payments, contracts, inventory "
        "and 14 additional sample control checks."
        if w is not None and w.get("demo_mode")
        else "A separate Gemini-powered experience. Ask questions about your company's saved procurement evidence without using the NVIDIA Ask Seepsight conversation."
    ),
)

if is_demo:
    st.info(
        "Gemini runs only after you submit a question. For browsers without supported "
        "on-device Gemini, you can explicitly allow cloud fallback for that request "
        "in the privacy prompt. The demo data is synthetic."
    )
question_key = "hybrid_ai_question"
with st.form("hybrid_ai_question_form", clear_on_submit=False):
    question = st.text_area(
        "Ask a question",
        key=question_key,
        height=100,
        max_chars=500,
        placeholder="e.g. Which suppliers have the highest exposure, and what evidence supports that?",
    )
    submitted = st.form_submit_button("Continue to Hybrid AI", type="primary", use_container_width=True)

if submitted:
    st.session_state.pop("hybrid_ai_pending_request", None)
    if not question.strip():
        st.warning("Enter a question first.")
    else:
        try:
            # Demo records and case changes are session-local. Never request
            # company cases or Firestore evidence for a synthetic demo question.
            company_cases = None if is_demo else workspace.cases()
            active_company_id = None if is_demo else auth.get("company_id")
            context = hybrid_retrieval.retrieve_workspace_context(
                w, question.strip(), cases=company_cases,
                company_id=active_company_id,
            )
            if w.get("demo_mode"):
                context = (
                    "DEMO DATA NOTICE: The following records are synthetic "
                    "illustrative procurement data, not real company transactions. "
                    "Treat findings as review signals, not proof of misconduct, "
                    "confirmed loss, or recovered savings.\n\n" + context
                )
            # Add the same deterministic, workspace-verified calculations used by Ask Seepsight.
            try:
                verified = ask_engine.answer_question(w, question.strip())
            except Exception:
                verified = {
                    "answer": "A verified analytical summary could not be prepared. Gemini should disclose any missing analysis and rely only on retrieved company evidence.",
                    "table": None,
                }
            verified_answer = str(verified.get("answer") or "").strip()
            verified_context = ""
            if verified_answer:
                verified_context += "\n\nVerified Seepsight analytical result for this question:\n" + verified_answer
            verified_table = verified.get("table")
            if verified_table is not None:
                try:
                    table_text = verified_table.to_string(index=False, max_rows=40, max_cols=14)
                except (AttributeError, TypeError, ValueError):
                    table_text = ""
                if table_text:
                    verified_context += "\n\nVerified Seepsight result table:\n" + table_text[:12000]
            context = context[:max(0, 40000 - len(verified_context))] + verified_context
            st.session_state["hybrid_ai_pending_request"] = {
                "company_name": company_name,
                "question": question.strip(),
                "context": context,
            }
        except Exception:
            logger.exception("Ask Hybrid AI failed to prepare evidence for the selected source.")
            st.error(
                "Could not prepare evidence from the selected workspace. "
                "No procurement data has been changed. Please retry."
            )

pending = st.session_state.get("hybrid_ai_pending_request")
if isinstance(pending, dict):
    st.caption("The question-specific evidence has been prepared from the active company's saved workspace.")
    with st.expander("See which evidence context will be used", expanded=False):
        st.text(pending.get("context", ""))
    st.info(
        "Choose your privacy setting in the Hybrid AI panel below. "
        "Unchecked means on-device inference only. Checked allows Google cloud fallback "
        "for this request if on-device inference is unavailable."
    )
    hybrid_ai.render_workspace_assistant(
        pending["company_name"],
        pending["context"],
        question=pending["question"],
    )
else:
    st.caption(
        "Ask a question to retrieve matching findings, evidence, supplier exposure, "
        "delivery and order risks, explanations, scorecards, and case activity. "
        "Only relevant saved records are sent to the Hybrid AI panel."
    )
