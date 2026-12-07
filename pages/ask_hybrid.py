"""Company-scoped, question-aware entry point for Seepsight Hybrid AI."""

import logging

import streamlit as st

from seepsight import hybrid_ai, hybrid_retrieval, ui, workspace

logger = logging.getLogger(__name__)

w = workspace.current(allow_empty=True)
ui.page_header(
    "Ask Hybrid AI",
    "Ask one question. Hybrid AI retrieves the relevant saved records from your company's workspace.",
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
auth = st.session_state.get("seepsight_auth") or {}
company_id = auth.get("company_id")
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
        "Continue to Hybrid AI",
        type="primary",
        use_container_width=True,
    )

if submitted:
    st.session_state.pop("hybrid_ai_pending_request", None)
    if not question.strip():
        st.warning("Enter a question first.")
    else:
        # Case activity is an optional evidence source. A temporary case-store
        # outage must not prevent analysis of the company's saved workspace.
        company_cases = None
        case_warning = None
        try:
            company_cases = workspace.cases()
        except Exception:
            logger.exception(
                "Ask Hybrid AI could not load cases for the authenticated company."
            )
            case_warning = (
                "Saved case activity is temporarily unavailable. "
                "The answer will use the available procurement analysis and dataset evidence."
            )

        try:
            try:
                context = hybrid_retrieval.retrieve_workspace_context(
                    w,
                    question.strip(),
                    cases=company_cases,
                    company_id=company_id,
                )
            except Exception:
                # Preserve useful analysis-pack evidence if the separate
                # normalized-dataset lookup is temporarily unavailable.
                logger.exception(
                    "Ask Hybrid AI could not retrieve all saved dataset evidence; "
                    "retrying with the active analysis workspace only."
                )
                context = hybrid_retrieval.retrieve_workspace_context(
                    w,
                    question.strip(),
                    cases=company_cases,
                    company_id=None,
                )
                case_warning = (
                    (case_warning + " ") if case_warning else ""
                ) + (
                    "Some separately stored procurement records could not be reached. "
                    "This answer uses the active saved analysis only; reconnect or retry "
                    "to include the additional normalized records."
                )

            st.session_state["hybrid_ai_pending_request"] = {
                "company_name": company_name,
                "question": question.strip(),
                "context": context,
                "evidence_warning": case_warning,
            }
        except Exception:
            logger.exception(
                "Ask Hybrid AI failed to prepare evidence for the authenticated company."
            )
            st.error(
                "We couldn't prepare evidence from this company's saved analysis. "
                "Your data has not been changed. Please retry; if the problem continues, "
                "check the company's saved analysis connection."
            )

pending = st.session_state.get("hybrid_ai_pending_request")
if isinstance(pending, dict):
    if pending.get("evidence_warning"):
        st.warning(pending["evidence_warning"])
    st.caption(
        "The question-specific evidence has been prepared from the active company's saved workspace."
    )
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
