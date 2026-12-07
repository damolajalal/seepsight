"""Temporary public judge demo using the existing Seepsight demo datasets and AI integrations.

This page deliberately loads only repository-owned synthetic demo packs. It never
reads or writes an authenticated company's Firestore workspace.
"""

from pathlib import Path
import uuid

import streamlit as st

from seepsight import ask_engine, hybrid_ai, hybrid_retrieval, nvidia_nim, ui, workspace

ui.page_header(
    "Explore the Seepsight demo",
    "Ask questions across the prepared procurement datasets. Demo records stay separate from company workspaces.",
)

DEMO_ROOT = Path(__file__).resolve().parents[1] / "data" / "demo"
DEMO_OPTIONS = {
    "Company A · Procurement risk demo": ("company_a", "Demo Company A"),
    "Company B · Supplier performance demo": ("company_b", "Demo Company B"),
}

st.info(
    "Judge demo · Synthetic demonstration records only. "
    "Questions and answers here do not access or change a signed-in company's data."
)

selected_label = st.selectbox(
    "Choose a demo dataset",
    list(DEMO_OPTIONS),
    key="seepsight_judge_demo_dataset",
)
folder_name, company_name = DEMO_OPTIONS[selected_label]
demo_workspace = workspace.load_pack(
    str(DEMO_ROOT / folder_name),
    company_name,
    "demo",
)
demo_workspace["session_only"] = True
demo_workspace["company_id"] = None

log = demo_workspace.get("log") or {}
findings = demo_workspace.get("findings")
finding_count = len(findings) if findings is not None else 0
currency = demo_workspace.get("cur") or "NGN"
summary_cols = st.columns(3)
summary_cols[0].metric("Findings in demo pack", finding_count)
summary_cols[1].metric("Currency", currency)
summary_cols[2].metric("Dataset", "Company A" if folder_name == "company_a" else "Company B")

detectors = log.get("detectors") or {}
if detectors:
    unavailable = [name for name, status in detectors.items() if str(status).casefold() != "ready"]
    if unavailable:
        st.warning(
            "Some detector outputs are marked incomplete in this demo pack: "
            + ", ".join(unavailable)
            + ". AI answers will be limited to the evidence available."
        )

workspace_key = f"judge-demo:{folder_name}"
pending_key = f"{workspace_key}:pending"
response_key = f"{workspace_key}:deterministic"
nvidia_review_key = f"{workspace_key}:nvidia_review"
nvidia_response_key = f"{workspace_key}:nvidia_response"

suggestions = [
    "Summarise the most important procurement risks in this dataset.",
    "Which suppliers have the highest potential exposure, and what supports that?",
    "What delivery or order discrepancies should be investigated?",
    "What does the evidence establish, and what still needs verification?",
]
st.markdown("### Ask the demo data")
suggestion_cols = st.columns(2)
picked_question = None
for index, suggestion in enumerate(suggestions):
    if suggestion_cols[index % 2].button(
        suggestion,
        key=f"{workspace_key}:suggestion:{index}",
        use_container_width=True,
    ):
        picked_question = suggestion

with st.form(f"{workspace_key}:question_form", clear_on_submit=False):
    question = st.text_area(
        "Your procurement question",
        max_chars=1000,
        height=95,
        placeholder="Ask about suppliers, findings, exposure, evidence, orders, delivery risks or trends.",
    )
    submitted = st.form_submit_button(
        "Ask Seepsight",
        type="primary",
        use_container_width=True,
    )

question_text = (question or "").strip() if submitted else picked_question
if question_text:
    try:
        # This deterministic answer and the AI context are both derived from
        # the same selected, repository-owned demo workspace.
        deterministic = ask_engine.answer_question(demo_workspace, question_text)
        context = hybrid_retrieval.retrieve_workspace_context(
            demo_workspace,
            question_text,
            cases={},
            company_id=None,
        )
        context = str(context or "").replace(
            "Authenticated company workspace:", "Temporary judge demo dataset:"
        ).replace(
            "current active company workspace", "selected temporary judge demo dataset"
        )
        st.session_state[pending_key] = {
            "question": question_text,
            "context": str(context or "")[:40000],
            "answer": str(deterministic.get("answer") or ""),
            "table": deterministic.get("table"),
        }
        st.session_state.pop(nvidia_review_key, None)
        st.session_state.pop(nvidia_response_key, None)
    except Exception as exc:
        st.error(
            "The demo could not prepare an answer from this dataset. "
            "The source demo files have not been changed."
        )
        st.caption(f"{type(exc).__name__}: {exc}")

pending = st.session_state.get(pending_key)
if isinstance(pending, dict):
    st.divider()
    st.markdown("### Seepsight's verified analysis")
    st.markdown(pending.get("answer") or "No deterministic answer was returned.")
    table = pending.get("table")
    if table is not None:
        st.dataframe(table, hide_index=True, use_container_width=True)

    st.markdown("### Gemini Hybrid AI")
    st.caption(
        "The existing Firebase AI Logic companion receives the same question-specific demo evidence. "
        "It attempts on-device Gemini Nano where supported; cloud fallback remains off unless the user consents."
    )
    with st.expander("Review evidence available to Gemini", expanded=False):
        st.text(pending.get("context", ""))
    hybrid_ai.render_workspace_assistant(
        company_name,
        pending.get("context", ""),
        question=pending.get("question", ""),
        demo=True,
    )


    st.divider()
    st.markdown("### Gemini · Firebase AI Logic")
    st.caption(
        "Direct Firebase AI Logic inference using the same retrieved demo evidence. "
        "On-device inference is preferred; cloud fallback is disabled unless you consent."
    )
    native_review_key = f"{workspace_key}:native_review"
    native_pending_key = f"{workspace_key}:native_pending"
    native_response_key = f"{workspace_key}:native_response"
    if st.button(
        "Prepare this question for Gemini",
        key=f"{workspace_key}:native_prepare",
        use_container_width=True,
    ):
        st.session_state[native_review_key] = {
            "question": pending.get("question", ""),
            "context": pending.get("context", ""),
        }
        st.session_state.pop(native_pending_key, None)
        st.session_state.pop(native_response_key, None)

    native_review = st.session_state.get(native_review_key)
    if isinstance(native_review, dict):
        with st.expander("Review evidence for direct Gemini inference", expanded=True):
            st.text_area(
                "Evidence supplied to Gemini",
                value=native_review.get("context", ""),
                height=220,
                disabled=True,
                key=f"{workspace_key}:native_evidence_preview",
            )
            with st.form(f"{workspace_key}:native_consent_form"):
                native_allow_cloud = st.checkbox(
                    "I consent to cloud fallback for this request if on-device inference is unavailable.",
                    value=False,
                )
                native_send = st.form_submit_button(
                    "Send reviewed demo evidence to Gemini",
                    type="primary",
                    use_container_width=True,
                )
            if native_send:
                try:
                    native_prompt = hybrid_ai.build_native_prompt(
                        native_review.get("question", ""),
                        native_review.get("context", ""),
                    )
                    st.session_state[native_pending_key] = {
                        "request_id": uuid.uuid4().hex,
                        "prompt": native_prompt,
                        "allow_cloud": bool(native_allow_cloud),
                    }
                    st.session_state.pop(native_review_key, None)
                    st.session_state.pop(native_response_key, None)
                    st.rerun()
                except ValueError as exc:
                    st.warning(str(exc))

    native_pending = st.session_state.get(native_pending_key)
    if isinstance(native_pending, dict):
        native_result = hybrid_ai.render_native_ai_request(
            native_pending,
            key=f"{workspace_key}:native_component",
        )
        native_component_response = (
            getattr(native_result, "response", None)
            if native_result is not None
            else None
        )
        if (
            isinstance(native_component_response, dict)
            and native_component_response.get("requestId") == native_pending.get("request_id")
        ):
            st.session_state[native_response_key] = native_component_response
        native_response = st.session_state.get(native_response_key)
        if (
            isinstance(native_response, dict)
            and native_response.get("requestId") == native_pending.get("request_id")
        ):
            st.markdown("#### Gemini response")
            if native_response.get("status") == "success":
                st.markdown(native_response.get("text", ""))
                route = native_response.get("inferenceSource")
                if route == "on_device":
                    st.caption("Firebase AI Logic confirmed on-device inference.")
                elif route == "in_cloud":
                    st.caption("Firebase AI Logic confirmed cloud inference after consent.")
            else:
                st.warning("Gemini could not complete this request. The demo evidence remains unchanged.")
                if native_response.get("message"):
                    st.caption(native_response.get("message"))

    st.divider()
    st.markdown("### NVIDIA NIM specialist review")
    if nvidia_nim.is_configured():
        st.caption("NVIDIA NIM is configured. It can review the same retrieved demo evidence.")
        with st.form(f"{workspace_key}:nvidia_form", clear_on_submit=False):
            nvidia_consent = st.checkbox(
                "I consent to sending this synthetic demo evidence to NVIDIA NIM for this request.",
                value=False,
            )
            nvidia_submitted = st.form_submit_button(
                "Review demo evidence with NVIDIA NIM",
                use_container_width=True,
            )
        if nvidia_submitted:
            if not nvidia_consent:
                st.warning("Consent is required before sending evidence to NVIDIA NIM.")
            else:
                try:
                    result = nvidia_nim.answer_question(
                        pending.get("question", ""),
                        pending.get("context", ""),
                    )
                    st.session_state[nvidia_response_key] = result
                except Exception as exc:
                    st.session_state[nvidia_response_key] = {"error": str(exc)[:500]}
        nvidia_response = st.session_state.get(nvidia_response_key)
        if isinstance(nvidia_response, dict):
            if nvidia_response.get("error"):
                st.warning("NVIDIA NIM could not complete this review.")
                st.caption(nvidia_response["error"])
            elif nvidia_response.get("text"):
                st.markdown(nvidia_response["text"])
                st.caption(f"Generated by NVIDIA NIM · {nvidia_response.get('model', 'configured model')}")
    else:
        st.info(
            "NVIDIA NIM is not currently configured in Streamlit Secrets. "
            "Gemini Hybrid AI and Seepsight's verified analysis remain available; "
            "NVIDIA can be enabled by adding NVIDIA_API_KEY without changing this demo code."
        )

    with st.expander("Full retrieved demo evidence", expanded=False):
        st.text(pending.get("context", ""))

st.caption(
    "Temporary judge demo. The original Company A and Company B files are read-only. "
    "This page does not persist demo records to Firestore or mix them with customer workspaces."
)
