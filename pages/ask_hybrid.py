"""Company-scoped, question-aware entry point for Seepsight Hybrid AI."""

import logging

import streamlit as st

from seepsight import ask_engine, hybrid_ai, hybrid_retrieval, ui, workspace

logger = logging.getLogger(__name__)

w = workspace.current(allow_empty=True)
ui.page_header(
    "Ask Gemini Hybrid AI",
    (
        "Ask Gemini about the demo findings, supplier records, payments, contracts, inventory "
        "and 14 additional sample control checks."
        if w is not None and w.get("demo_mode")
        else "A separate Gemini-powered experience. Ask questions about your company's saved procurement evidence without using the NVIDIA Ask Seepsight conversation."
    ),
)

if w is None:
    st.info("Connect your company's procurement data before asking Hybrid AI to analyse it.")
    st.page_link(
        "pages/connect.py",
        label="Connect your data",
        icon=":material/database_upload:",
    )
    st.stop()

company_name = str(w.get("name") or "Your company")
if w.get("demo_mode"):
    st.info(
        "Gemini runs only after you submit a question. For browsers without supported "
        "on-device Gemini, you can explicitly allow cloud fallback for that request "
        "in the privacy prompt. The demo data is synthetic."
    )
question_key = "hybrid_ai_question"
with st.form("hybrid_ai_question_form", clear_on_submit=False):
    answer_mode = st.radio(
        "What should Gemini use?",
        ["Workspace evidence", "General procurement knowledge"],
        horizontal=True,
        help="Workspace evidence uses the active demo or company records. General knowledge answers independently without sending workspace records.",
    )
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
            context_mode = "general" if answer_mode == "General procurement knowledge" else "workspace"
            if context_mode == "general":
                context = (
                    "GENERAL PROCUREMENT KNOWLEDGE MODE: No company or demo evidence "
                    "was requested or supplied. Answer from general procurement knowledge. "
                    "Do not claim to have reviewed Seepsight records or make company-specific "
                    "assertions. Distinguish general guidance from verified facts."
                )
            else:
                company_cases = workspace.cases()
                active_company_id = (
                    None if w.get("demo_mode")
                    else (st.session_state.get("seepsight_auth") or {}).get("company_id")
                )
                if w.get("demo_mode"):
                    context = hybrid_retrieval.retrieve_demo_workspace_context(
                        w, question.strip(), cases=company_cases
                    )
                else:
                    context = hybrid_retrieval.retrieve_workspace_context(
                        w, question.strip(), cases=company_cases,
                        company_id=active_company_id,
                    )
                try:
                    verified = ask_engine.answer_question(w, question.strip())
                except Exception:
                    logger.exception("Ask Hybrid deterministic analysis unavailable")
                    verified = {"answer": "", "table": None}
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
                "context_mode": context_mode,
            }
        except Exception:
            logger.exception("Ask Hybrid evidence preparation failed")
            st.error("Could not prepare the selected answer context. Your workspace data has not been changed. Refresh and try again; if it continues, share the time of the error with support.")
pending = st.session_state.get("hybrid_ai_pending_request")
if isinstance(pending, dict):
    if pending.get("context_mode") == "general":
        st.caption("Independent procurement knowledge mode: no company or demo records are sent with this question.")
    elif w.get("demo_mode"):
        st.caption("Synthetic demo evidence has been prepared from the active demo workspace.")
    else:
        st.caption("Question-specific evidence has been prepared from the active company's saved workspace.")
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
        context_mode=pending.get("context_mode", "workspace"),
    )
else:
    st.caption(
        "Ask a question to retrieve matching findings, evidence, supplier exposure, "
        "delivery and order risks, explanations, scorecards, and case activity. "
        "Only relevant saved records are sent to the Hybrid AI panel."
    )
