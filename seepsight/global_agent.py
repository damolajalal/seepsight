"""Persistent, page-aware entry point for Seepsight procurement investigations."""
import re

import pandas as pd
import streamlit as st

from seepsight import ask_engine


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
        r"\\b(this page|the page|this screen|what am i looking at|summari[sz]e this|explain this page)\\b",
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
            result = ask_engine.answer_question(workspace, clean_question)
        st.session_state[answer_key] = {
            "question": clean_question,
            "answer": result.get("answer", "No answer was returned."),
            "table": result.get("table"),
            "page_title": page_title,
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
