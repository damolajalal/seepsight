
"""Company-aware workspaces for Seepsight.

Customer workspaces contain only data uploaded or connected by
the authenticated company. Demonstration datasets are not loaded here.
"""

import json
import os
import tempfile
import time

import pandas as pd
import streamlit as st

from seepsight import case_store, engine, firestore_db


# =========================================================
# 1. ANALYSIS DATA LOADING
# =========================================================

def _read(folder, name):
    """Read an analysis CSV when it exists."""

    path = os.path.join(folder, name)

    if not os.path.exists(path):
        return None

    return pd.read_csv(path)


def load_pack(folder, name, kind):
    """Load a Seepsight analysis data pack."""

    with open(
        os.path.join(folder, "run_log.json"),
        encoding="utf-8",
    ) as fh:
        log = json.load(fh)

    return {
        "name": name,
        "kind": kind,
        "cur": log.get("currency", "NGN"),
        "log": log,
        "findings": _read(folder, "findings.csv"),
        "evidence": _read(folder, "evidence.csv"),
        "exposure": _read(folder, "exposure_by_supplier.csv"),
        "monthly": _read(folder, "monthly_trend.csv"),
        "supplier_month": _read(folder, "supplier_month.csv"),
        "risk": _read(folder, "risk_orders.csv"),
        "explanations": _read(folder, "explanations.csv"),
        "scorecard": _read(folder, "scorecard.csv"),
    }


# =========================================================
# 2. BUILD A COMPANY WORKSPACE
# =========================================================

def from_result(result, company, company_id):
    """
    Build an analysis workspace for the authenticated company.

    Generated analysis files are temporary. DataFrames are loaded
    into the current Streamlit session.
    """

    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError(
            "Your authenticated company ID is missing. "
            "Please sign in again."
        )

    company_id = company_id.strip()
    company = (company or "").strip()

    if not company:
        raise ValueError("Please provide a company name.")

    with tempfile.TemporaryDirectory() as folder:

        engine.build_data_pack(
            result,
            company,
            "connected company data",
            out_dir=folder,
            zip_it=False,
        )

        pack = load_pack(
            folder,
            company,
            "company",
        )

    pack["company_id"] = company_id

    return pack




# =========================================================
# 3. DURABLE WORKSPACE RESTORATION
# =========================================================

_WORKSPACE_LIST_CACHE_TTL_SECONDS = 15


def _invalidate_workspace_list_cache(company_id=None):
    """Invalidate only the current session's workspace-list cache."""
    cache = st.session_state.get("_workspace_list_cache", {})
    if not isinstance(cache, dict):
        st.session_state.pop("_workspace_list_cache", None)
        return
    if company_id is None:
        st.session_state.pop("_workspace_list_cache", None)
    else:
        cache.pop(str(company_id).strip(), None)


def _company_workspace_list(company_id):
    """Return a briefly cached, company-scoped list of saved analyses.

    The cache is session-local and keyed by company ID, so it cannot share
    workspace labels or IDs between company accounts. Successful saves
    invalidate it immediately; the short TTL also bounds staleness when
    another session changes the company's analyses.
    """
    company_id = str(company_id).strip()
    cache = st.session_state.setdefault("_workspace_list_cache", {})
    now = time.monotonic()
    entry = cache.get(company_id)
    if (
        isinstance(entry, dict)
        and isinstance(entry.get("items"), list)
        and now - float(entry.get("fetched_at", 0)) < _WORKSPACE_LIST_CACHE_TTL_SECONDS
    ):
        return entry["items"]

    items = firestore_db.get_company_analysis_workspaces(company_id)
    cache[company_id] = {"fetched_at": now, "items": items}
    return items


def persist(pack, analysis_id):
    """Persist normally, or retain the pack in session-only demo mode."""
    if st.session_state.get("seepsight_demo_mode"):
        st.session_state["mine"] = pack
        st.session_state["seepsight_demo_workspace"] = pack
        return True
    if not isinstance(pack, dict):
        raise TypeError("A valid company workspace is required.")
    company_id = pack.get("company_id")
    table_names = ("findings", "evidence", "exposure", "monthly", "supplier_month", "risk", "explanations", "scorecard")
    tables = {}
    for name in table_names:
        frame = pack.get(name)
        if frame is None:
            tables[name] = []
        elif isinstance(frame, pd.DataFrame):
            tables[name] = frame.astype(object).where(pd.notna(frame), None).to_dict("records")
        else:
            raise TypeError(f"Workspace table '{name}' is not a DataFrame.")
    summary = {
        "company_name": pack.get("name", ""),
        "currency": pack.get("cur", "NGN"),
        "run_log": pack.get("log", {}),
        "kind": pack.get("kind", "company"),
        # Metadata only: original spreadsheet bytes and raw rows are not
        # uploaded to Firestore by the fast persistence path.
        "source_files": list(pack.get("source_files", [])),
        "source_rows": pack.get("source_rows", {}),
        "normalized_rows": pack.get("normalized_rows", {}),
    }
    dataset_group_id = pack.get("dataset_group_id")
    saved = firestore_db.save_analysis_workspace(
        company_id, analysis_id, summary, tables,
        dataset_group_id=dataset_group_id,
    )
    if saved:
        _invalidate_workspace_list_cache(company_id)
        _invalidate_workspace_restore_cache(company_id)
    return saved


_WORKSPACE_RESTORE_CACHE_TTL_SECONDS = 15


def _invalidate_workspace_restore_cache(company_id=None):
    """Invalidate restored workspace data for this session."""
    cache = st.session_state.get("_workspace_restore_cache", {})
    if not isinstance(cache, dict):
        st.session_state.pop("_workspace_restore_cache", None)
        return
    if company_id is None:
        st.session_state.pop("_workspace_restore_cache", None)
        return
    company_id = str(company_id).strip()
    for key in list(cache):
        if isinstance(key, tuple) and key and key[0] == company_id:
            cache.pop(key, None)


def restore_latest(company_id, analysis_id=None):
    """Restore a company workspace, reusing a short-lived session-local result."""
    company_id = str(company_id or "").strip()
    if not company_id:
        raise ValueError("An authenticated company ID is required.")

    cache = st.session_state.setdefault("_workspace_restore_cache", {})
    cache_key = (company_id, str(analysis_id or "__latest__"))
    now = time.monotonic()
    entry = cache.get(cache_key)
    if (
        isinstance(entry, dict)
        and isinstance(entry.get("pack"), dict)
        and now - float(entry.get("fetched_at", 0)) < _WORKSPACE_RESTORE_CACHE_TTL_SECONDS
    ):
        return entry["pack"]

    saved = firestore_db.get_latest_analysis_workspace(
        company_id, analysis_id=analysis_id
    )
    if not saved:
        # Do not cache missing results; a newly saved workspace should appear
        # immediately on the next attempt.
        cache.pop(cache_key, None)
        return None

    summary, tables = saved["summary"], saved["tables"]
    # Historical demonstration workspaces must never appear as customer data.
    if str(summary.get("kind", "company")).strip().lower() == "demo":
        cache.pop(cache_key, None)
        return None

    pack = {
        "name": summary.get("company_name", "Your company"),
        "kind": summary.get("kind", "company"),
        "cur": summary.get("currency", "NGN"),
        "log": summary.get("run_log", {}),\n        "source_files": summary.get("source_files", []),\n        "source_rows": summary.get("source_rows", {}),\n        "normalized_rows": summary.get("normalized_rows", {}),
        "company_id": company_id,
        "analysis_id": saved["analysis_id"],
        "dataset_group_id": summary.get("dataset_group_id"),
    }
    for name in (
        "findings", "evidence", "exposure", "monthly",
        "supplier_month", "risk", "explanations", "scorecard",
    ):
        pack[name] = pd.DataFrame(tables.get(name, []))

    cache[cache_key] = {"fetched_at": now, "pack": pack}
    return pack

# =========================================================
# 4. AUTHENTICATED COMPANY ACCESS
# =========================================================

def _authenticated_company():
    """Return the authenticated company identity."""

    account = st.session_state.get("seepsight_auth", {})

    if not isinstance(account, dict):
        return None, None

    company_id = account.get("company_id")
    company_name = account.get("company_name")

    if not company_id:
        return None, company_name

    return str(company_id).strip(), company_name


def has_company_data():
    """Check whether this company has an active analysis workspace."""

    company_id, _ = _authenticated_company()
    mine = st.session_state.get("mine")

    if st.session_state.get("seepsight_demo_mode"):
        return bool(isinstance(mine, dict) and mine.get("session_only"))

    # Demo workspaces are deliberately ephemeral. Never count one as
    # durable company data after Demo Mode has been switched off.
    if isinstance(mine, dict) and (
        mine.get("session_only")
        or str(mine.get("kind", "company")).strip().lower() == "demo"
    ):
        mine = None
        st.session_state.pop("mine", None)
        st.session_state.pop("seepsight_demo_workspace", None)

    if company_id and not isinstance(mine, dict):
        try:
            mine = restore_latest(company_id)
        except Exception:
            # A Firestore outage must not crash the workspace shell.
            mine = None
            st.session_state["_workspace_restore_unavailable"] = True
        if mine is not None:
            st.session_state["mine"] = mine

    return bool(
        company_id
        and isinstance(mine, dict)
        and mine.get("company_id") == company_id
    )


# =========================================================
# 4. CUSTOMER WORKSPACE DISPLAY
# =========================================================

def workspace_picker():
    """
    Show the company identity without querying every saved analysis on startup.

    The saved-analysis list is fetched only when the user explicitly opens it.
    """
    company_id, company_name = _authenticated_company()
    if not company_id:
        st.caption("Company workspace unavailable.")
        return

    st.caption("COMPANY WORKSPACE")
    st.write(company_name or "Your company")

    mine = st.session_state.get("mine")
    if (
        isinstance(mine, dict)
        and mine.get("company_id") == company_id
        and not mine.get("session_only")
        and str(mine.get("kind", "company")).strip().lower() != "demo"
    ):
        st.caption(f"ACTIVE ANALYSIS · {mine.get('name') or company_name or 'Company data'}")
    else:
        st.caption("No procurement analysis loaded in this session.")

    # Avoid scanning the company's datasets and analyses on every page load.
    # This can be a costly Firestore query for organisations with long histories.
    if st.button("Browse saved analyses", key=f"show_saved_analyses_{company_id}"):
        st.session_state["_show_saved_analysis_picker"] = True

    if not st.session_state.get("_show_saved_analysis_picker"):
        return

    if st.button("Hide saved analyses", key=f"hide_saved_analyses_{company_id}"):
        st.session_state["_show_saved_analysis_picker"] = False
        return

    try:
        saved_workspaces = _company_workspace_list(company_id)
    except Exception:
        # Do not cache failures: a transient Firestore issue should be retried.
        st.warning("Saved analyses could not be loaded. Please try again.")
        return

    if not saved_workspaces:
        st.caption("No saved analyses are available for this company.")
        return

    labels = {}
    for item in saved_workspaces:
        analysis_id = item.get("analysis_id")
        if not analysis_id:
            continue
        updated = item.get("updated_at")
        stamp = (
            updated.strftime("%Y-%m-%d %H:%M")
            if hasattr(updated, "strftime")
            else analysis_id[:8]
        )
        labels[analysis_id] = (
            f"{item.get('company_name') or company_name or 'Dataset'} · {stamp}"
        )

    ids = list(labels)
    if not ids:
        st.caption("No selectable saved analyses were found.")
        return

    active_id = (
        mine.get("analysis_id")
        if isinstance(mine, dict)
        and mine.get("company_id") == company_id
        and not mine.get("session_only")
        else None
    )
    selected_default = active_id if active_id in ids else ids[0]
    selected = st.selectbox(
        "Active dataset",
        ids,
        index=ids.index(selected_default),
        format_func=lambda value: labels.get(value, value),
        key=f"company_dataset_selector_{company_id}_{selected_default}",
    )
    if selected != active_id:
        # Clear dataset-bound AI review state before switching evidence sources.
        for key in list(st.session_state.keys()):
            if not isinstance(key, str):
                continue
            if key.startswith((
                f"ask_hybrid_pending_{company_id}",
                f"ask_hybrid_review_{company_id}",
                f"ask_hybrid_response_{company_id}",
            )):
                st.session_state.pop(key, None)
        restored = restore_latest(company_id, selected)
        if restored is not None:
            st.session_state["mine"] = restored
            st.session_state.pop("cases", None)
            st.rerun()
    st.caption("Switching changes the active procurement analysis for this company.")


# =========================================================
# 5. GET THE CURRENT COMPANY WORKSPACE
# =========================================================

def current(allow_empty=False):
    """
    Return the active company's analysis workspace.

    If no data has been connected:
    - allow_empty=True returns None.
    - allow_empty=False shows a friendly connection message
      and stops the current page.

    A workspace belonging to another company is never returned.
    """

    company_id, _ = _authenticated_company()

    if not company_id:
        raise PermissionError(
            "Please sign in to access your company workspace."
        )

    mine = st.session_state.get("mine")

    if st.session_state.get("seepsight_demo_mode"):
        if isinstance(mine, dict) and mine.get("session_only") and mine.get("company_id") == company_id:
            return mine
        if allow_empty:
            return None
        st.info("No session-only analysis is loaded. Connect your data to begin.")
        st.page_link("pages/connect.py", label="Connect your data", icon=":material/upload_file:")
        st.stop()

    if not isinstance(mine, dict) or mine.get("session_only"):
        # Do not let a session-only demo pack masquerade as a persisted
        # company workspace when the user switches back to persistent mode.
        mine = None
        st.session_state.pop("mine", None)

    if mine is not None:
        if mine.get("company_id") != company_id:
            raise PermissionError(
                "This workspace does not belong to your company."
            )

    if mine is None:
        # Restore only the latest workspace belonging to this authenticated company.
        try:
            mine = restore_latest(company_id)
        except Exception:
            mine = None
            st.session_state["_workspace_restore_unavailable"] = True
        if mine is not None:
            st.session_state["mine"] = mine

    if mine is None:
        if allow_empty:
            return None

        if st.session_state.get("_workspace_restore_unavailable"):
            st.warning(
                "Saved history is temporarily unavailable. You can still upload and analyse "
                "procurement data in this session; saving and restoring history will resume "
                "when the database connection is available."
            )
        else:
            st.info(
                "Your procurement workspace is ready. "
                "Connect your company's data to start analysing "
                "purchasing activity, identifying risks and "
                "monitoring supplier performance."
            )

        st.page_link(
            "pages/connect.py",
            label="Connect your data",
            icon=":material/upload_file:",
        )

        st.stop()

    # Never use a simulated or fallback workspace.
    return mine


# =========================================================
# 6. COMPANY-SPECIFIC CASES
# =========================================================

def cases():
    """Return cases belonging only to the authenticated company."""

    company_id, _ = _authenticated_company()

    if not company_id:
        raise PermissionError(
            "A company login is required to access these cases."
        )

    mine = current()
    dataset_group_id = mine.get("dataset_group_id") or mine.get("analysis_id")
    cache_key = f"{company_id}:{dataset_group_id}"
    all_cases = st.session_state.setdefault("cases", {})

    if cache_key not in all_cases:
        if st.session_state.get("seepsight_demo_mode"):
            all_cases[cache_key] = {}
        else:
            try:
                all_cases[cache_key] = case_store.get_company_cases(
                    company_id, dataset_group_id=dataset_group_id
                )
            except Exception:
                all_cases[cache_key] = {}
                st.warning(
                    "Saved case history is temporarily unavailable. "
                    "You can still review the procurement findings."
                )

    return all_cases[cache_key]


def save_case(finding_id, case):
    """Persist a case update for the authenticated company."""
    company_id, _ = _authenticated_company()
    if not company_id:
        raise PermissionError(
            "A company login is required to update cases."
        )
    mine = current()
    dataset_group_id = mine.get("dataset_group_id") or mine.get("analysis_id")
    cache_key = f"{company_id}:{dataset_group_id}"
    if st.session_state.get("seepsight_demo_mode"):
        st.session_state.setdefault("cases", {}).setdefault(cache_key, {})[finding_id] = case
        return True
    try:
        case_store.save_company_case(
            company_id, finding_id, case, dataset_group_id=dataset_group_id
        )
    except Exception:
        # Keep the current session responsive if the separate persistence
        # service is unavailable. The user is told this change is not durable.
        st.warning(
            "This case update is available in the current session but could not "
            "be saved to the company history."
        )
    st.session_state.setdefault("cases", {}).setdefault(
        cache_key, {}
    )[finding_id] = case
    return True
