"""Workspace-scoped, question-aware entry point for Seepsight Hybrid AI."""

import logging

import streamlit as st

from seepsight import hybrid_ai, hybrid_retrieval, ui, workspace

logger = logging.getLogger(__name__)

w = workspace.current(allow_empty=True)
if w is None:
    ui.page_header(
        "Ask Hybrid AI",
        "Ask one question. Hybrid AI retrieves relevant saved procurement records.",
    )
    st.info("Connect your procurement data before asking Hybrid AI to analyse it.")
    st.page_link(
        "pages/connect.py",
        label="Connect your data",
        icon=":material/database_upload:",
    )
    st.stop()

company_name = str(w.get("name") or "Your company")
# Demo packs are temporary/read-only. Never send their retrieval request to
# Firestore under the signed-in user's company ID.
is_demo = (
    str(w.get("kind") or "").strip().lower() == "demo"
    or bool(w.get("session_only"))
    or bool(st.session_state.get("seepsight_demo_mode"))
    or "demo workspace" in company_name.casefold()
)
auth = st.session_state.get("seepsight_auth") or {}
company_id = None if is_demo else auth.get("company_id")

ui.page_header(
    "Ask Gemini Hybrid AI",
    (
        "Ask questions about the synthetic demo findings, supplier records, payments, "
        "contracts, inventory and supplemental sample controls."
        if is_demo
        else "Ask one question. Hybrid AI retrieves relevant saved records from your company's workspace."
    ),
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
    submitted = st.form_submit_button(
        "Ask Gemini" if is_demo else "Continue to Hybrid AI",
        type="primary",
        use_container_width=True,
    )

if submitted:
    st.session_state.pop("hybrid_ai_pending_request", None)
    if not question.strip():
        st.warning("Enter a question first.")
    else:
        company_cases = None
        case_warning = None
        # Case-store lookups are company-only. Demo case activity stays local.
        if not is_demo:
            try:
                company_cases = workspace.cases()
            except Exception:
                logger.exception("Ask Hybrid AI could not load company case activity.")
                case_warning = (
                    "Saved case activity is temporarily unavailable. "
                    "The answer will use the available procurement analysis and evidence."
                )

        try:
            context = hybrid_retrieval.retrieve_workspace_context(
                w,
                question.strip(),
                cases=company_cases,
                company_id=company_id,
            )
            st.session_state["hybrid_ai_pending_request"] = {
                "company_name": company_name,
                "question": question.strip(),
                "context": context,
                "evidence_warning": case_warning,
                "demo": is_demo,
            }
        except Exception:
            logger.exception("Ask Hybrid AI failed to prepare workspace evidence.")
            st.error(
                "Could not prepare evidence from this workspace. "
                "The data has not been changed. Please retry."
            )

pending = st.session_state.get("hybrid_ai_pending_request")
if isinstance(pending, dict):
    if pending.get("evidence_warning"):
        st.warning(pending["evidence_warning"])
    st.caption(
        "Question-specific evidence has been prepared from the selected "
        + ("synthetic judge demo dataset." if pending.get("demo") else "active company workspace.")
    )
    with st.expander("Review evidence context sent to Hybrid AI", expanded=False):
        st.text(pending.get("context", ""))
    st.info(
        "Unchecked means on-device inference only. You may explicitly allow Google cloud fallback "
        "for this request if on-device inference is unavailable."
    )
    hybrid_ai.render_workspace_assistant(
        pending["company_name"],
        pending["context"],
        question=pending["question"],
        demo=bool(pending.get("demo")),
    )
else:
    st.caption(
        "Ask a question to retrieve matching findings, evidence, supplier exposure, delivery and "
        "order risks, explanations, scorecards, and case activity. Only relevant records from "
        "the selected workspace are sent to Hybrid AI."
    )
