"""Company-scoped, question-aware entry point for Seepsight Hybrid AI."""

import streamlit as st

from seepsight import ask_engine, hybrid_ai, hybrid_retrieval, ui, workspace

w = workspace.current(allow_empty=True)
ui.page_header(
    "Ask Gemini Hybrid AI",
    "A separate Gemini-powered experience. Ask questions about your company's saved procurement evidence without using the NVIDIA Ask Seepsight conversation.",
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
question_key = "hybrid_ai_question"
with st.form("hybrid_ai_question_form", clear_on_submit=False):
    question = st.text_area(
        "Ask a question",
        key=question_key,
        height=100,
        max_chars=500,
        placeholder="e.g. When do suppliers fail to deliver most? Which commodity is riskiest? Is there a seasonal pattern in shortages?",
    )
    submitted = st.form_submit_button("Continue to Hybrid AI", type="primary", use_container_width=True)

if submitted:
    st.session_state.pop("hybrid_ai_pending_request", None)
    if not question.strip():
        st.warning("Enter a question first.")
    else:
        try:
            company_cases = workspace.cases()
            context = hybrid_retrieval.retrieve_workspace_context(
                w, question.strip(), cases=company_cases,
                company_id=(st.session_state.get("seepsight_auth") or {}).get("company_id"),
            )
            # Give Gemini the same verified calculations and tables used by Ask Seepsight.
            # This is additive context; Gemini does not replace or recalculate the source result.
            try:
                verified = ask_engine.answer_question(w, question.strip())
            except Exception:
                # Keep Gemini available if an optional deterministic summary cannot be built.
                verified = {
                    "answer": "The deterministic summary could not be prepared for this request. Gemini will use the retrieved company evidence and must disclose any missing analysis.",
                    "table": None,
                }
            verified_answer = str(verified.get("answer") or "").strip()
            verified_context = ""
            if verified_answer:
                verified_context += "\\n\\nVerified Seepsight analytical result for this exact question:\\n" + verified_answer
            verified_table = verified.get("table")
            if verified_table is not None:
                try:
                    table_text = verified_table.to_string(index=False, max_rows=40, max_cols=14)
                except (AttributeError, TypeError, ValueError):
                    table_text = ""
                if table_text:
                    verified_context += "\\n\\nVerified Seepsight result table:\\n" + table_text[:12000]
            # Preserve the verified calculation at the end of the bounded context.
            context = context[:max(0, 40000 - len(verified_context))] + verified_context
            st.session_state["hybrid_ai_pending_request"] = {
                "company_name": company_name,
                "question": question.strip(),
                "context": context,
            }
        except Exception as exc:
            st.error("Could not prepare company evidence for this question. Check that your company workspace is available, then refresh and try again.")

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
