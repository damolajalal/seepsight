"""Evidence-grounded procurement question workspace."""
import streamlit as st

from seepsight import ask_engine, bigquery_enrichment, chart_engine, hybrid_retrieval, nvidia_authorization, nvidia_nim, semantic_retrieval, ui, workspace

w = workspace.current()
company_id = w.get("company_id")
ui.page_header(
    "Ask Seepsight",
    (
        "Ask questions about the illustrative demo findings and evidence. "
        "For Firebase Gemini, open Ask Gemini Hybrid AI."
        if w.get("demo_mode")
        else "Ask questions grounded in your company's saved procurement analysis and evidence."
    ),
)
account = st.session_state.get("seepsight_auth") or {}
uid = str(account.get("uid") or "").strip()
nvidia_authorized = False
if company_id and uid and not w.get("demo_mode"):
    try:
        nvidia_authorized = bool(nvidia_authorization.get_authorization(uid, company_id))
    except Exception:
        # Fail closed: never send evidence when authorization cannot be verified.
        nvidia_authorized = False

if account.get("role") == "owner" and company_id and not w.get("demo_mode"):
    with st.expander("BigQuery connection setup", expanded=False):
        st.caption(
            "Use this company ID in the BigQuery enrichment allowlist in "
            "Streamlit Cloud secrets. It is an identifier, not a password."
        )
        st.code(str(company_id))

# ---------------------------------------------------------
# Grounded question answering
# ---------------------------------------------------------
log = w.get("log") or {}
detectors = log.get("detectors") or {}
skipped = [name for name, status in detectors.items() if str(status).casefold() != "ready"]
if skipped:
    st.warning(
        "This analysis has incomplete detector coverage. Answers will identify that limitation "
        "rather than treating missing checks as clean results."
    )
    st.caption("Checks needing attention: " + ", ".join(skipped))
else:
    st.caption("Answers use your company's latest saved findings, evidence and analysis metrics.")

workspace_key = (
    f"{company_id}:{w.get('dataset_group_id') or w.get('analysis_id') or 'legacy'}"
)
chat_key = f"ask_chat_{workspace_key}"
chat = st.session_state.setdefault(chat_key, [])

suggestions = [
    "Which supplier is the best performing supplier?",
    "Which supplier has the highest potential exposure?",
    "How has purchasing spend changed over time?",
    "Which issue type contributes the most exposure?",
    "How many findings were identified?",
    "Compare commodity buying prices across regions.",
    "Which commodity has the biggest change in buying price?",
    "What should we investigate first?",
]
st.markdown("### Ask a procurement question")
cols = st.columns(2)
picked = None
for index, suggestion in enumerate(suggestions):
    if cols[index % 2].button(suggestion, key=f"ask_suggestion_{index}", use_container_width=True):
        picked = suggestion

last_question = ""
for message in chat:
    if message["role"] == "user":
        last_question = message["content"]
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message.get("table") is not None:
            st.dataframe(message["table"], hide_index=True, use_container_width=True)
            if message["role"] == "assistant":
                figure = chart_engine.build_chart(
                    message["table"], last_question, currency=w.get("cur", "NGN")
                )
                if figure is not None:
                    st.plotly_chart(figure, use_container_width=True)

with st.container(border=True):
    st.markdown("#### Your question")
    with st.form(f"ask_question_form_{workspace_key}", clear_on_submit=True):
        question = st.text_area(
            "Ask Seepsight",
            height=90,
            max_chars=1000,
            placeholder="e.g. Which supplier has the highest potential exposure, and what evidence supports it?",
            label_visibility="collapsed",
        )
        submitted = st.form_submit_button(
            "Ask Seepsight",
            type="primary",
            use_container_width=True,
        )
question = (question or "").strip() if submitted else picked
if question:
    result = ask_engine.answer_question(w, question)
    verified_answer = result["answer"]
    response = verified_answer
    table = result.get("table")

    # NVIDIA runs automatically only after the verified company owner has
    # recorded the one-time company-level disclosure acceptance.
    if not nvidia_authorized:
        if w.get("demo_mode"):
            response += (
                "\n\n**NVIDIA processing is disabled in the public demo workspace.** "
                "This answer was calculated by Seepsight from the sample findings. "
                "Use **Ask Gemini Hybrid AI** to try the Firebase Gemini experience."
            )
        else:
            response += (
                "\n\n**NVIDIA reasoning is not yet authorized for this company.** "
                "Your verified Seepsight answer is shown above. A company owner can "
                "enable automatic NVIDIA processing once in Settings."
            )
    elif not nvidia_nim.is_configured():
        response += (
            "\n\n**NVIDIA AI was not run.** NVIDIA_API_KEY is not configured. "
            "Your verified Seepsight answer is shown below; no evidence was sent."
        )
    else:
        try:
            with st.spinner("Retrieving your company's evidence and asking NVIDIA to reason over it..."):
                if not company_id:
                    raise ValueError(
                        "The authenticated company workspace could not be verified. "
                        "External AI processing was blocked."
                    )
                context = hybrid_retrieval.retrieve_workspace_context(
                    w,
                    question,
                    cases=workspace.cases(),
                    company_id=company_id,
                )
                context = str(context or "").strip()
                if not context:
                    raise ValueError("No relevant verified company evidence was retrieved.")
                semantic_note = ""
                try:
                    context = semantic_retrieval.semantic_rank_context(question, context)
                except Exception:
                    semantic_note = (
                        "\n\n*Semantic ranking was unavailable for this request; "
                        "Nemotron is using Seepsight's existing keyword-retrieved evidence.*"
                    )
                additional_context = (
                    "\n\nDeterministic Seepsight answer (verified calculation and analysis):\n"
                    + verified_answer
                )
                if table is not None:
                    try:
                        table_text = table.to_string(index=False, max_rows=25, max_cols=12)
                    except (AttributeError, TypeError, ValueError):
                        table_text = ""
                    if table_text:
                        additional_context += "\n\nSupporting result table:\n" + table_text[:12000]
                additional_context = additional_context[:39500]
                evidence_budget = max(0, 40000 - len(additional_context))
                if len(context) > evidence_budget:
                    marker = (
                        "\n\n[Some retrieved evidence was omitted to fit the model context. "
                        "Coverage limitations and final retrieval notes are retained.]\n\n"
                    )
                    if evidence_budget <= len(marker):
                        context = context[:evidence_budget]
                    else:
                        tail_budget = min(2500, evidence_budget - len(marker))
                        head_budget = max(0, evidence_budget - len(marker) - tail_budget)
                        tail = context[-tail_budget:] if tail_budget else ""
                        context = context[:head_budget] + marker + tail
                context += additional_context
                ai_result = nvidia_nim.answer_question(question, context)
            response = (
                "**NVIDIA Nemotron analysis**\n\n"
                + ai_result["text"]
                + semantic_note
                + "\n\n**Seepsight's verified result**\n\n"
                + verified_answer
            )
        except Exception as exc:
            response = (
                verified_answer
                + "\n\n**NVIDIA AI could not complete this request.** "
                + str(exc)[:300]
                + " The verified Seepsight answer remains available; no figures were changed."
            )

    # Optional BigQuery context remains supplementary and is not merged into
    # the evidence sent to NVIDIA by this request.
    bigquery_result = (
        {"status": "skipped"}
        if w.get("demo_mode")
        else bigquery_enrichment.enrich_question(question, company_id)
    )
    if bigquery_result.get("status") == "ok":
        response += (
            "\n\n**Additional BigQuery reference** "
            f"`({bigquery_result['project_id']}.{bigquery_result['dataset_id']}."
            f"{bigquery_result['view']})`:\n"
            "The following read-only records come from the separately configured "
            "BigQuery dataset; they are supplementary and are not merged with "
            "the current session upload.\n\n"
            "```json\n"
            + bigquery_result["records_text"]
            + "\n```"
        )
    chat.extend([
        {"role": "user", "content": question},
        {"role": "assistant", "content": response, "table": table},
    ])
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        st.markdown(response)
        if table is not None:
            st.dataframe(table, hide_index=True, use_container_width=True)
            figure = chart_engine.build_chart(
                table, question, currency=w.get("cur", "NGN")
            )
            if figure is not None:
                st.plotly_chart(figure, use_container_width=True)


# NVIDIA semantic retrieval and Nemotron reasoning run automatically after
# one-time company-owner authorization. Gemini remains a separate navigation page.
st.caption(
    "After company-owner authorization, questions are automatically enriched "
    "with NVIDIA semantic retrieval and Nemotron reasoning. Seepsight's verified "
    "calculations remain authoritative. Gemini Hybrid AI is available separately."
)

if chat:
    if st.button("Clear conversation", key=f"clear_{workspace_key}"):
        st.session_state[chat_key] = []
        st.rerun()
