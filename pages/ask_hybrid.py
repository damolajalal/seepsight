"""Workspace-scoped, question-aware entry point for Seepsight Hybrid AI."""

import logging
import uuid
from pathlib import Path

import streamlit as st

from seepsight import ask_engine, hybrid_ai, hybrid_retrieval, ui, workspace

logger = logging.getLogger(__name__)

company_workspace = workspace.current(allow_empty=True)
auth = st.session_state.get("seepsight_auth") or {}
DEMO_ROOT = Path(__file__).resolve().parents[1] / "data" / "demo"
DEMO_OPTIONS = {
    "Company A · Procurement risk demo": ("company_a", "Demo Company A"),
    "Company B · Supplier performance demo": ("company_b", "Demo Company B"),
}

# Ask Gemini can work with either the signed-in company's own workspace or
# an explicitly selected, repository-owned synthetic demo pack.
if company_workspace is not None:
    data_source = st.radio(
        "Evidence source",
        ["My company workspace", "Synthetic demo dataset"],
        horizontal=True,
        key="hybrid_ai_evidence_source",
    )
else:
    data_source = "Synthetic demo dataset"
    st.info("No company analysis is currently loaded. You can still test Ask Gemini with the read-only demo data.")

is_demo = data_source == "Synthetic demo dataset"
if is_demo:
    demo_label = st.selectbox("Choose demo dataset", list(DEMO_OPTIONS), key="hybrid_ai_demo_dataset")
    folder_name, company_name = DEMO_OPTIONS[demo_label]
    w = workspace.load_pack(str(DEMO_ROOT / folder_name), company_name, "demo")
    w["session_only"] = True
    w["company_id"] = None
    company_id = None
else:
    w = company_workspace
    company_name = str(w.get("name") or "Your company")
    company_id = auth.get("company_id")

ui.page_header(
    "Ask Gemini Hybrid AI",
    (
        "Ask questions about the synthetic demo findings, supplier records, payments, "
        "contracts, inventory and supplemental sample controls."
        if is_demo
        else "Ask one question. Hybrid AI retrieves relevant saved records from your company's workspace."
    ),
)

# Keep questions, evidence and Gemini responses isolated to the selected dataset.
workspace_scope = (
    f"demo:{folder_name}"
    if is_demo
    else f"company:{company_id}:{w.get('dataset_group_id') or w.get('analysis_id') or 'active'}"
)
pending_key = f"hybrid_ai_pending_request:{workspace_scope}"
native_pending_key = f"hybrid_ai_native_pending:{workspace_scope}"
native_response_key = f"hybrid_ai_native_response:{workspace_scope}"
question_key = f"hybrid_ai_question:{workspace_scope}"

with st.form("hybrid_ai_question_form", clear_on_submit=False):
    question = st.text_area(
        "Ask a question",
        key=question_key,
        height=100,
        max_chars=500,
        placeholder="e.g. Which suppliers have the highest exposure, and what evidence supports that?",
    )
    submitted = st.form_submit_button(
        "Ask Gemini",
        type="primary",
        use_container_width=True,
    )

if submitted:
    st.session_state.pop(pending_key, None)
    st.session_state.pop(native_pending_key, None)
    st.session_state.pop(native_response_key, None)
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
            # Match the working Ask Seepsight and judge-demo pipeline:
            # deterministic analysis plus question-aware retrieval from the same
            # selected workspace, then pass that combined evidence to Gemini.
            deterministic = ask_engine.answer_question(w, question.strip())
            context = hybrid_retrieval.retrieve_workspace_context(
                w,
                question.strip(),
                cases=company_cases,
                company_id=company_id,
            )
            context = str(context or "")
            if is_demo:
                context = context.replace(
                    "Authenticated company workspace:", "Selected synthetic demo dataset:"
                ).replace(
                    "current active company workspace", "selected synthetic demo dataset"
                )
            answer = str(deterministic.get("answer") or "").strip()
            if answer:
                context += "\n\nDeterministic Seepsight answer:\n" + answer
            table = deterministic.get("table")
            if table is not None:
                try:
                    table_text = table.to_string(index=False, max_rows=25, max_cols=12)
                except (AttributeError, TypeError, ValueError):
                    table_text = ""
                if table_text:
                    context += "\n\nSupporting result table displayed by Seepsight:\n"
                    context += table_text[:12000]
            context = context[:40000]
            st.session_state[pending_key] = {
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

pending = st.session_state.get(pending_key)
if isinstance(pending, dict):
    if pending.get("evidence_warning"):
        st.warning(pending["evidence_warning"])
    st.caption(
        "Question-specific evidence has been prepared from the selected "
        + ("synthetic judge demo dataset." if pending.get("demo") else "active company workspace.")
    )
    with st.expander("Review evidence context sent to Hybrid AI", expanded=False):
        st.text(pending.get("context", ""))
    st.caption(
        "Gemini receives the retrieved evidence shown above. Your selected company or demo dataset "
        "remains the only evidence source for this request."
    )
    with st.form(f"hybrid_ai_native_consent_form:{workspace_scope}"):
        allow_cloud = st.checkbox(
            "I consent to Google cloud fallback for this request if on-device Gemini is unavailable.",
            value=False,
            key=f"hybrid_ai_allow_cloud:{workspace_scope}",
        )
        send_to_gemini = st.form_submit_button(
            "Send reviewed evidence to Gemini",
            type="primary",
            use_container_width=True,
        )
    if send_to_gemini:
        try:
            native_prompt = hybrid_ai.build_native_prompt(
                pending.get("question", ""),
                pending.get("context", ""),
            )
            st.session_state[native_pending_key] = {
                "request_id": uuid.uuid4().hex,
                "prompt": native_prompt,
                "allow_cloud": bool(allow_cloud),
            }
            st.session_state.pop(native_response_key, None)
        except ValueError as exc:
            st.warning(str(exc))

    native_pending = st.session_state.get(native_pending_key)
    if isinstance(native_pending, dict):
        native_result = hybrid_ai.render_native_ai_request(
            native_pending,
            key=f"hybrid_ai_native_component:{workspace_scope}",
        )
        component_response = (
            getattr(native_result, "response", None)
            if native_result is not None
            else None
        )
        if (
            isinstance(component_response, dict)
            and component_response.get("requestId") == native_pending.get("request_id")
        ):
            st.session_state[native_response_key] = component_response

        native_response = st.session_state.get(native_response_key)
        if (
            isinstance(native_response, dict)
            and native_response.get("requestId") == native_pending.get("request_id")
        ):
            st.markdown("### Gemini response")
            if native_response.get("status") == "success":
                st.markdown(native_response.get("text", ""))
                route = native_response.get("inferenceSource")
                if route == "on_device":
                    st.caption("Firebase AI Logic confirmed on-device Gemini inference.")
                elif route == "in_cloud":
                    st.caption("Firebase AI Logic confirmed cloud Gemini inference after your consent.")
            else:
                st.warning("Gemini could not complete this request. The selected dataset and its records remain unchanged.")
                if native_response.get("message"):
                    st.caption(native_response.get("message"))
else:
    st.caption(
        "Ask a question to retrieve matching findings, evidence, supplier exposure, delivery and "
        "order risks, explanations, scorecards, and case activity. Only relevant records from "
        "the selected workspace are sent to Hybrid AI."
    )
