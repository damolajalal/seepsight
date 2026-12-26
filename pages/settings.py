"""Company settings, session controls and owner-managed data deletion."""

import streamlit as st

from seepsight import firestore_db, nvidia_authorization, procurement_memory, ui, workspace

ui.page_header(
    "Settings",
    "Manage your session, saved procurement analyses and company data.",
)

account = st.session_state.get("seepsight_auth", {})
account = account if isinstance(account, dict) else {}
company_id = account.get("company_id")
is_owner = account.get("role") == "owner"

st.markdown("### Clear this session")
st.write(
    "Clear the active analysis and temporary upload data from this browser session. "
    "This does not delete saved company data."
)
if st.button("Clear this session only", key="clear_seepsight_session"):
    for key in (
        "mine", "seepsight_demo_workspace", "cases", "chat", "raw", "check",
        "_done", "selected", "connect_raw", "connect_source_file_bytes",
        "connect_upload_fingerprint", "connect_check", "connect_check_signature",
        "connect_dataset_types", "connect_dataset_group_signature",
        "connect_dataset_group_id", "connect_load_errors",
        "connect_file_normalized_tables", "_connect_derived_cache",
        "_connect_saved_group_cache", "_show_saved_analysis_picker",
    ):
        st.session_state.pop(key, None)
    st.session_state["ws_key"] = "A"
    workspace._invalidate_workspace_list_cache(company_id)
    workspace._invalidate_workspace_restore_cache(company_id)
    st.success("This session has been cleared. Saved company data is unchanged.")

st.divider()

uid = str(account.get("uid") or "").strip()
nvidia_authorization_record = None
if company_id and uid:
    try:
        nvidia_authorization_record = nvidia_authorization.get_authorization(uid, company_id)
    except Exception:
        st.warning("NVIDIA authorization status could not be verified. External AI processing remains blocked.")

if company_id:
    st.divider()
    st.markdown("### Ask Seepsight — NVIDIA processing")
    st.write(
        "Ask Seepsight can automatically use NVIDIA semantic retrieval and Nemotron "
        "reasoning after the company owner authorizes this external processing once. "
        "For each question, the question and relevant company-scoped procurement evidence "
        "may be sent to NVIDIA's hosted service. NVIDIA's own service terms and request "
        "handling apply. Seepsight does not persist the generated embeddings. The "
        "deterministic Seepsight result remains the source of truth for figures."
    )
    if nvidia_authorization_record:
        st.success("This company has authorized automatic NVIDIA processing for Ask Seepsight.")
        st.caption("The authorization is recorded against this company workspace and the accepting owner.")
    elif is_owner and uid:
        accept_nvidia = st.checkbox(
            "I am the company owner and authorize Seepsight to send relevant company evidence "
            "and questions to NVIDIA for semantic retrieval and Nemotron reasoning.",
            key="settings_nvidia_processing_accept",
        )
        if st.button(
            "Authorize automatic NVIDIA processing",
            disabled=not accept_nvidia,
            key="settings_nvidia_processing_authorize",
        ):
            try:
                nvidia_authorization.authorize(uid, company_id)
                st.success("NVIDIA processing authorization has been recorded for this company.")
                st.rerun()
            except Exception as exc:
                st.error(
                    "Authorization could not be recorded. External AI processing remains blocked. "
                    f"Reason: {type(exc).__name__}."
                )
    else:
        st.info(
            "Automatic NVIDIA processing is not yet authorized. Ask your verified company "
            "owner to review and accept this disclosure in Settings."
        )

if company_id and is_owner:
    st.markdown("### Delete a saved analysis")
    st.write(
        "Delete one saved analysis and its revision data. Original uploaded datasets "
        "are retained. Case history is removed only when no other saved analysis "
        "uses the same dataset group."
    )
    try:
        saved_analyses = firestore_db.get_company_analysis_workspaces(company_id)
    except Exception:
        saved_analyses = None
        st.warning("Saved analyses could not be loaded. Check the database connection and try again.")

    if saved_analyses:
        options = {
            item["analysis_id"]: (
                f"{item.get('company_name') or 'Procurement analysis'} · "
                f"{item['analysis_id'][:10]}"
            )
            for item in saved_analyses
            if item.get("analysis_id")
        }
        if options:
            selected_analysis = st.selectbox(
                "Choose an analysis",
                list(options),
                format_func=lambda value: options[value],
                key="settings_delete_analysis_choice",
            )
            confirm_analysis_delete = st.checkbox(
                "I understand this saved analysis will be permanently deleted.",
                key="settings_confirm_analysis_delete",
            )
            if st.button(
                "Delete selected analysis",
                disabled=not confirm_analysis_delete,
                key="settings_delete_analysis",
            ):
                try:
                    deleted = firestore_db.delete_company_analysis_workspace(
                        company_id, selected_analysis
                    )
                    if deleted:
                        active = st.session_state.get("mine")
                        if isinstance(active, dict) and active.get("analysis_id") == selected_analysis:
                            st.session_state.pop("mine", None)
                            st.session_state.pop("cases", None)
                        workspace._invalidate_workspace_list_cache(company_id)
                        workspace._invalidate_workspace_restore_cache(company_id)
                        st.success("The selected analysis was deleted. Original uploaded datasets were retained.")
                        st.rerun()
                    else:
                        st.info("That analysis no longer exists.")
                except Exception as exc:
                    st.error(f"Deletion was not confirmed: {type(exc).__name__}.")
    elif saved_analyses == []:
        st.caption("There are no saved analyses to delete.")

    st.divider()
    st.markdown("### Clear all company procurement data")
    st.warning(
        "This permanently deletes saved procurement datasets, uploaded file chunks, "
        "analysis workspaces, cases and case history, and database connection profiles. "
        "Your company login, owner/membership records and append-only audit history are preserved."
    )
    confirmation_text = st.text_input(
        "Type CLEAR ALL COMPANY DATA to confirm",
        key="settings_clear_all_company_data_text",
    )
    confirm_all = st.checkbox(
        "I understand that all stored company procurement data will be permanently deleted.",
        key="settings_confirm_clear_all_company_data",
    )
    if st.button(
        "Permanently clear all company data",
        disabled=(
            confirmation_text != "CLEAR ALL COMPANY DATA"
            or not confirm_all
        ),
        key="settings_clear_all_company_data",
    ):
        try:
            result = firestore_db.clear_company_workspace_data(company_id)
            if result.get("cleared"):
                for key in (
                    "mine", "seepsight_demo_workspace", "cases", "chat", "raw",
                    "check", "_done", "connect_raw", "connect_source_file_bytes",
                    "connect_upload_fingerprint", "connect_check",
                    "connect_check_signature", "connect_dataset_types",
                    "connect_load_errors", "connect_file_normalized_tables",
                    "_connect_derived_cache", "_connect_saved_group_cache",
                    "_show_saved_analysis_picker",
                ):
                    st.session_state.pop(key, None)
                workspace._invalidate_workspace_list_cache(company_id)
                workspace._invalidate_workspace_restore_cache(company_id)
                st.success(
                    "All stored company procurement data was cleared. "
                    "Your company account and audit history remain active."
                )
                st.rerun()
        except Exception as exc:
            st.error(
                "The full clearing operation was not confirmed. "
                f"Error type: {type(exc).__name__}. "
                "Some records may already have been removed; retry only after checking the workspace."
            )
elif company_id:
    st.info(
        "Saved-data deletion is available only to the verified company owner. "
        "You can still clear your current session."
    )

if company_id and is_owner and uid:
    st.divider()
    st.markdown("### Procurement knowledge memory review")
    st.write(
        "Review source-backed procurement knowledge proposals before they become "
        "active context for the AI agent. Only confirmed memories are used by the agent."
    )
    try:
        pending_memories = procurement_memory.get_pending_company_memory(company_id)
    except Exception as exc:
        pending_memories = None
        st.warning(
            "Pending procurement memory could not be loaded. "
            f"Reason: {type(exc).__name__}."
        )
    if pending_memories == []:
        st.caption("There are no procurement knowledge proposals awaiting review.")
    elif pending_memories:
        for memory in pending_memories:
            memory_id = str(memory.get("memory_id") or "").strip()
            if not memory_id:
                continue
            with st.container(border=True):
                st.markdown(f"**{memory.get('category', 'Uncategorised')}**")
                st.write(memory.get("statement") or "No statement recorded.")
                if memory.get("evidence_summary"):
                    st.caption(f"Evidence note: {memory['evidence_summary']}")
                st.caption(
                    "Source IDs: " + ", ".join(
                        str(value) for value in memory.get("source_ids", [])[:30]
                    )
                )
                st.caption(
                    f"Confidence: {memory.get('confidence', 'not recorded')} · "
                    f"Source type: {memory.get('source_type', 'not recorded')}"
                )
                review_note = st.text_input(
                    "Review note (optional)",
                    key=f"memory_review_note_{memory_id}",
                    max_chars=1000,
                )
                confirm_col, reject_col = st.columns(2)
                with confirm_col:
                    if st.button(
                        "Confirm memory",
                        key=f"memory_confirm_{memory_id}",
                        use_container_width=True,
                    ):
                        try:
                            procurement_memory.review_company_memory(
                                company_id, memory_id, uid, "confirm", review_note
                            )
                            st.success("Memory confirmed and made available to the agent.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Memory confirmation failed: {type(exc).__name__}.")
                with reject_col:
                    if st.button(
                        "Reject proposal",
                        key=f"memory_reject_{memory_id}",
                        use_container_width=True,
                    ):
                        try:
                            procurement_memory.review_company_memory(
                                company_id, memory_id, uid, "reject", review_note
                            )
                            st.success("Memory proposal rejected.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Memory rejection failed: {type(exc).__name__}.")

if company_id and is_owner and uid:
    st.divider()
    st.markdown("### Agent action approval requests")
    st.write(
        "Review requests for external or write actions. Approving a request records "
        "the decision only; it does not execute the action. Execution remains a separate "
        "step with fresh permission and authority checks."
    )
    try:
        verified_membership = firestore_db.verify_company_access(company_id)
        if verified_membership.get("role") != "owner":
            st.info("Only the verified company owner can review agent action requests.")
        else:
            approval_requests = firestore_db.get_company_agent_approval_requests(
                company_id, limit=50
            )
            pending_requests = [
                item for item in approval_requests
                if item.get("status") == "pending"
            ]
            if not pending_requests:
                st.caption("There are no pending agent action requests.")
            for approval_request in pending_requests:
                request_id = str(approval_request.get("request_id") or "").strip()
                if not request_id:
                    continue
                with st.container(border=True):
                    st.write(approval_request.get("summary") or "Action summary not recorded.")
                    st.caption(
                        f"Tool: {approval_request.get('tool_name', 'not recorded')} · "
                        f"Requester: {approval_request.get('requester_uid', 'not recorded')}"
                    )
                    st.write(approval_request.get("objective") or "No objective recorded.")
                    refs = approval_request.get("evidence_refs")
                    if isinstance(refs, list) and refs:
                        st.caption("Evidence references: " + ", ".join(str(ref) for ref in refs[:25]))
                    note = st.text_input(
                        "Owner review note (optional)",
                        key=f"agent_approval_note_{request_id}",
                        max_chars=1000,
                    )
                    approve_col, reject_col = st.columns(2)
                    with approve_col:
                        if st.button("Approve request", key=f"agent_approval_yes_{request_id}"):
                            try:
                                reviewed = firestore_db.review_agent_approval_request(
                                    company_id, request_id, "approve", note
                                )
                                st.info(
                                    f"Request marked {reviewed['status']}. "
                                    "No external action was executed."
                                )
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Approval review failed: {type(exc).__name__}.")
                    with reject_col:
                        if st.button("Reject request", key=f"agent_approval_no_{request_id}"):
                            try:
                                reviewed = firestore_db.review_agent_approval_request(
                                    company_id, request_id, "reject", note
                                )
                                st.success(f"Request marked {reviewed['status']}.")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Rejection failed: {type(exc).__name__}.")
    except Exception as exc:
        st.warning(
            "Agent approval requests could not be verified or loaded. "
            f"Reason: {type(exc).__name__}."
        )

if company_id and is_owner:
    st.divider()
    st.markdown("### Agent execution audit history")
    st.write(
        "Review recent outcomes from the procurement agent. This history records "
        "completed, failed, evidence-insufficient and blocked steps; it does not "
        "mean an external action was approved or completed unless the event says so."
    )
    try:
        verified_membership = firestore_db.verify_company_access(company_id)
        if verified_membership.get("role") != "owner":
            st.info("Audit history is available only to the verified company owner.")
        else:
            audit_events = firestore_db.get_company_audit_events(company_id, limit=50)
            if not audit_events:
                st.caption("No agent execution events have been recorded yet.")
            else:
                for event in audit_events:
                    details = event.get("details")
                    details = details if isinstance(details, dict) else {}
                    event_type = str(event.get("event_type") or "event")
                    status = str(details.get("status") or "not recorded")
                    tool_name = str(details.get("tool_name") or "not recorded")
                    created_at = event.get("created_at")
                    if hasattr(created_at, "strftime"):
                        timestamp_label = created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
                    else:
                        timestamp_label = str(created_at or "Time not recorded")
                    evidence_refs = details.get("evidence_refs")
                    evidence_count = len(evidence_refs) if isinstance(evidence_refs, list) else 0
                    approval = "Yes" if details.get("approval_granted") is True else "No"
                    with st.container(border=True):
                        st.write(event_type, "·", status)
                        st.caption(f"{timestamp_label} · Tool: {tool_name}")
                        st.caption(
                            f"Evidence references: {evidence_count} · "
                            f"Approval recorded: {approval}"
                        )
    except Exception as exc:
        st.warning(
            "Agent execution audit history could not be verified or loaded. "
            f"Reason: {type(exc).__name__}."
        )

st.divider()
st.markdown("### About")
st.write("Seepsight · See the gaps. Show the impact. Act with confidence.")
st.caption("Version 0.1 (early preview).")
