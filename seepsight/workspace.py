
"""Company-aware workspaces for Seepsight.

Customer workspaces contain only data uploaded or connected by the
authenticated company. New or empty accounts may explore an isolated,
read-only synthetic demo pack without persisting it as customer data.
"""

import json
import math
import os
import tempfile
import time

import pandas as pd
import streamlit as st

from seepsight import case_store, demo_controls, engine, firestore_db


# =========================================================
# 1. ANALYSIS DATA LOADING
# =========================================================


# Legacy personal/demo workspace labels reported in the current company session.
# Hide these from the active workspace and picker; do not delete their stored records.
_LEGACY_WORKSPACE_LABELS = {"damola jalal", "zamana"}


def _is_legacy_or_demo_summary(summary):
    summary = summary if isinstance(summary, dict) else {}
    label = " ".join(str(summary.get("company_name") or "").casefold().split())
    return (
        str(summary.get("kind", "company")).strip().lower() == "demo"
        or not str(summary.get("dataset_group_id") or "").strip()
        or label in _LEGACY_WORKSPACE_LABELS
    )

def _read(folder, name):
    """Read an analysis CSV when it exists."""

    path = os.path.join(folder, name)

    if not os.path.exists(path):
        return None

    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        # Universal procurement workspaces may not have PO findings or trends.
        return pd.DataFrame()


def _read_supplemental_tables(folder):
    """Load bundled supplemental demo tables without requiring user uploads."""
    directory = os.path.join(folder, "supplemental_tables")
    tables = {}
    if not os.path.isdir(directory):
        return tables
    for filename in sorted(os.listdir(directory)):
        if not filename.lower().endswith(".csv"):
            continue
        name = os.path.splitext(filename)[0]
        try:
            frame = pd.read_csv(os.path.join(directory, filename))
        except (OSError, UnicodeError, pd.errors.ParserError, ValueError):
            continue
        if not frame.empty:
            tables[name] = frame
    return tables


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
        "commodity_month": _read(folder, "commodity_month.csv"),
        "risk": _read(folder, "risk_orders.csv"),
        "explanations": _read(folder, "explanations.csv"),
        "scorecard": _read(folder, "scorecard.csv"),
        "supplemental_tables": _read_supplemental_tables(folder),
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
    supplemental = result.get("supplemental_tables", {})
    pack["supplemental_tables"] = {
        str(name): frame.copy()
        for name, frame in supplemental.items()
        if isinstance(name, str) and isinstance(frame, pd.DataFrame)
    } if isinstance(supplemental, dict) else {}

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
    """Return saved analyses belonging to the authenticated company."""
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
    """Persist a customer workspace; the shared demo is always read-only."""
    if not isinstance(pack, dict):
        raise TypeError("A valid company workspace is required.")
    if pack.get("demo_mode") or str(pack.get("kind", "")).strip().lower() == "demo":
        raise PermissionError("The Seepsight Demo Workspace is read-only and cannot be saved as company data.")
    company_id = pack.get("company_id")
    table_names = ("findings", "evidence", "exposure", "monthly", "supplier_month", "commodity_month", "risk", "explanations", "scorecard")
    supplemental = pack.get("supplemental_tables", {})
    if isinstance(supplemental, dict):
        for dataset_name, frame in supplemental.items():
            if (
                isinstance(dataset_name, str)
                and dataset_name.replace("_", "").isalnum()
                and isinstance(frame, pd.DataFrame)
            ):
                table_names += (f"supplemental__{dataset_name}",)
    tables = {}
    for name in table_names:
        if name.startswith("supplemental__"):
            frame = supplemental.get(name.split("__", 1)[1]) if isinstance(supplemental, dict) else None
        else:
            frame = pack.get(name)
        if frame is None:
            tables[name] = []
        elif isinstance(frame, pd.DataFrame):
            tables[name] = frame.astype(object).where(pd.notna(frame), None).to_dict("records")
        else:
            raise TypeError(f"Workspace table '{name}' is not a DataFrame.")
    summary = {"company_name": pack.get("name", ""), "currency": pack.get("cur", "NGN"), "run_log": pack.get("log", {}), "kind": pack.get("kind", "company")}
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


def _workspace_cache_is_fresh(entry, now, ttl_seconds):
    """Reject malformed cache timestamps rather than breaking workspace loading."""
    if not isinstance(entry, dict) or not isinstance(entry.get("pack"), dict):
        return False
    try:
        fetched_at = float(entry.get("fetched_at"))
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(fetched_at) and 0 <= now - fetched_at < ttl_seconds


def _valid_saved_workspace(saved):
    """Validate the Firestore workspace envelope before building DataFrames."""
    if not isinstance(saved, dict):
        return False
    summary = saved.get("summary")
    tables = saved.get("tables")
    analysis_key = saved.get("analysis_id")
    if not isinstance(summary, dict) or not isinstance(tables, dict):
        return False
    if not isinstance(analysis_key, str) or not analysis_key.strip():
        return False
    if not isinstance(summary.get("run_log", {}), dict):
        return False
    return all(
        isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
        for rows in tables.values()
    )


def restore_latest(company_id, analysis_id=None):
    """Restore a company workspace only when persistent mode is active."""
    company_id = str(company_id or "").strip()
    if not company_id:
        raise ValueError("An authenticated company ID is required.")

    cache = st.session_state.setdefault("_workspace_restore_cache", {})
    if not isinstance(cache, dict):
        cache = {}
        st.session_state["_workspace_restore_cache"] = cache
    cache_key = (company_id, str(analysis_id or "__latest__"))
    now = time.monotonic()
    entry = cache.get(cache_key)
    if _workspace_cache_is_fresh(entry, now, _WORKSPACE_RESTORE_CACHE_TTL_SECONDS):
        return entry["pack"]
    cache.pop(cache_key, None)

    saved = firestore_db.get_latest_analysis_workspace(
        company_id, analysis_id=analysis_id
    )
    if saved and not _valid_saved_workspace(saved):
        saved = None
    # Older deployments could leave a demo or an unlinked legacy analysis as
    # the company's latest pointer. Only restore analyses linked to a saved
    # company dataset group; keep unverified legacy records in Firestore.
    if saved:
        summary_check = saved.get("summary") or {}
        if _is_legacy_or_demo_summary(summary_check):
            saved = None
    if analysis_id is None and not saved:
        saved = None
        candidates = firestore_db.get_company_analysis_workspaces(company_id)
        for candidate in candidates if isinstance(candidates, list) else []:
            if not isinstance(candidate, dict):
                continue
            candidate_id = candidate.get("analysis_id")
            if not isinstance(candidate_id, str) or not candidate_id.strip():
                continue
            candidate_saved = firestore_db.get_latest_analysis_workspace(
                company_id, analysis_id=candidate_id
            )
            if (
                _valid_saved_workspace(candidate_saved)
                and not _is_legacy_or_demo_summary(candidate_saved.get("summary") or {})
            ):
                saved = candidate_saved
                break
    if not saved:
        # Do not cache missing results; a newly saved workspace should appear
        # immediately on the next attempt.
        cache.pop(cache_key, None)
        return None

    if not _valid_saved_workspace(saved):
        cache.pop(cache_key, None)
        return None

    summary, tables = saved["summary"], saved["tables"]
    # Historical demo or unlinked legacy workspaces are not customer data.
    # They remain stored for safe review; no Firestore records are deleted here.
    if _is_legacy_or_demo_summary(summary):
        cache.pop(cache_key, None)
        return None

    pack = {
        "name": summary.get("company_name", "Your company"),
        "kind": summary.get("kind", "company"),
        "cur": summary.get("currency", "NGN"),
        "log": summary.get("run_log", {}),
        "company_id": company_id,
        "analysis_id": saved["analysis_id"],
        "dataset_group_id": summary.get("dataset_group_id"),
    }
    for name in (
        "findings", "evidence", "exposure", "monthly",
        "supplier_month", "commodity_month", "risk", "explanations", "scorecard",
    ):
        pack[name] = pd.DataFrame(tables.get(name, []))
    pack["supplemental_tables"] = {
        table_name.split("__", 1)[1]: pd.DataFrame(rows)
        for table_name, rows in tables.items()
        if isinstance(table_name, str) and table_name.startswith("supplemental__")
    }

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

    if isinstance(mine, dict) and mine.get("demo_mode") and mine.get("company_id") == company_id:
        return True

    # A Streamlit session can outlive a sign-out/sign-in transition.
    # Never leave the previous company's pack active after the identity changes.
    if (
        isinstance(mine, dict)
        and not mine.get("demo_mode")
        and mine.get("company_id") != company_id
    ):
        mine = None
        st.session_state.pop("mine", None)

    # Discard only untrusted legacy session-only workspaces.
    if isinstance(mine, dict) and (
        mine.get("session_only")
        or str(mine.get("kind", "company")).strip().lower() == "demo"
    ):
        mine = None
        st.session_state.pop("mine", None)
        st.session_state.pop("seepsight_demo_workspace", None)

    if company_id and not isinstance(mine, dict):
        mine = restore_latest(company_id)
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
    if isinstance(mine, dict) and mine.get("demo_mode") and mine.get("company_id") == company_id:
        st.caption("SEEPSIGHT DEMO WORKSPACE · illustrative procurement records")
        st.info("You are exploring sample data. Your company's real records are kept separate.")
        return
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

    If no company analysis has been saved, attach the bundled read-only
    demo workspace to this authenticated session. Existing company data
    always takes precedence. A workspace belonging to another company
    is never returned.
    """

    company_id, _ = _authenticated_company()

    if not company_id:
        raise PermissionError(
            "Please sign in to access your company workspace."
        )

    mine = st.session_state.get("mine")
    force_demo = (
        str(st.session_state.get("seepsight_force_demo_workspace") or "")
        == str(company_id)
    )
    if force_demo and not (
        isinstance(mine, dict)
        and mine.get("demo_mode")
        and mine.get("company_id") == company_id
    ):
        # Switching to the demo is session-only. Keep no customer data in the
        # active demo state; the saved company analysis remains in Firestore.
        st.session_state.pop("mine", None)
        st.session_state.pop("cases", None)
        mine = None

    # Only the explicitly marked demo workspace created for this authenticated
    # company may be used as a non-persistent workspace.
    if isinstance(mine, dict) and mine.get("demo_mode"):
        if mine.get("company_id") != company_id:
            raise PermissionError("This demo workspace belongs to another account.")
        return mine

    if (
        not isinstance(mine, dict)
        or mine.get("session_only")
        or str(mine.get("kind", "company")).strip().lower() == "demo"
    ):
        mine = None
        st.session_state.pop("mine", None)

    if mine is not None and mine.get("company_id") != company_id:
        raise PermissionError(
            "This workspace does not belong to your company."
        )

    if mine is None:
        # Restore customer data first. If none exists, attach the bundled
        # read-only demo pack to this authenticated session without writing it
        # to Firestore or changing the company's stored records.
        restore_error = False
        try:
            mine = None if force_demo else restore_latest(company_id)
        except Exception:
            # A temporary Firestore read failure must not prevent exploration
            # of the bundled demo. Customer records are not modified.
            mine = None
            restore_error = True
        if mine is not None:
            st.session_state["mine"] = mine
        else:
            demo_folder = os.path.join(
                os.path.dirname(os.path.dirname(__file__)),
                "data", "demo", "company_a",
            )
            if not os.path.isfile(os.path.join(demo_folder, "run_log.json")):
                raise FileNotFoundError("The bundled Seepsight demo dataset is unavailable.")
            mine = load_pack(demo_folder, "Seepsight Demo Workspace", "demo")
            mine["name"] = "Seepsight Demo Workspace"
            mine["kind"] = "demo"
            mine["demo_mode"] = True
            mine["session_only"] = True
            mine["company_id"] = company_id
            mine["analysis_id"] = "seepsight-demo-v1"
            mine["dataset_group_id"] = "seepsight-demo-v1"
            mine["log"] = dict(mine.get("log") or {})
            mine["log"]["demo_mode"] = True
            mine["log"]["source_file"] = "Bundled illustrative procurement dataset"
            mine["log"]["note"] = (
                "Synthetic demonstration records. Findings are review signals, "
                "not proof of misconduct, confirmed loss, or recovered savings."
            )
            # Do not display legacy generated prose from the old demo export;
            # Gemini can produce a fresh explanation from the verified rows.
            mine["explanations"] = None
            mine["demo_control_results"] = demo_controls.run(
                mine.get("supplemental_tables") or {}
            )
            mine["demo_profile"] = {
                "purchase_orders": 2400,
                "evidence_rows": 467,
                "seeded_scenarios": 4,
                "supplemental_dataset_count": len(mine.get("supplemental_tables") or {}),
                "supplemental_rows": sum(
                    len(frame) for frame in (mine.get("supplemental_tables") or {}).values()
                    if isinstance(frame, pd.DataFrame)
                ),
                "ready_detectors": [
                    "Short delivery",
                    "Invoice price above PO price",
                    "Slow approvals",
                    "Supplier performance decline",
                ],
            }
            if restore_error:
                mine["demo_fallback_notice"] = True
            st.session_state["mine"] = mine
            st.session_state["seepsight_demo_workspace"] = True

    if mine is None:
        if allow_empty:
            return None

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

    # Demo data is available for exploration, but is never persisted as a customer's analysis.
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
        if mine.get("demo_mode"):
            findings = mine.get("findings")
            ids = (
                findings["finding_id"].dropna().astype(str).tolist()
                if isinstance(findings, pd.DataFrame) and "finding_id" in findings.columns
                else []
            )
            all_cases[cache_key] = {
                finding_id: {
                    "status": "Open", "owner": "", "note": "",
                    "due_date": "", "resolution_outcome": "", "history": [],
                }
                for finding_id in ids
            }
        else:
            all_cases[cache_key] = case_store.get_company_cases(
                company_id, dataset_group_id=dataset_group_id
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
    if mine.get("demo_mode"):
        # Demo case changes are session-local and disappear when the session ends.
        st.session_state.setdefault("cases", {}).setdefault(cache_key, {})[finding_id] = case
        return True
    case_store.save_company_case(company_id, finding_id, case, dataset_group_id=dataset_group_id)
    st.session_state.setdefault("cases", {}).setdefault(
        cache_key, {}
    )[finding_id] = case
    return True
