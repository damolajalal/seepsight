"""Seepsight company data onboarding.

The page supports the registered procurement dataset schemas exposed by the
engine. Dataset ingestion, mapping and relationship checks are distinct from
detector coverage: only implemented deterministic checks with sufficient
mapped evidence can generate procurement findings.
"""

import hashlib
import logging
import os
import tempfile
import time
import uuid

import pandas as pd
import streamlit as st

from seepsight import connection_ui, engine, firestore_db, plain, price_intelligence, ui, workspace
from seepsight.firestore_db import (
    save_company_dataset,
    save_company_mapping,
    save_dataset_records,
    save_original_file,
)


ui.page_header(
    "Connect your data",
    "Bring your company's procurement records into Seepsight. Preview the data, "
    "confirm its structure, map the registered procurement dataset types and review data quality before analysis.",
)

account = st.session_state.get("seepsight_auth", {})
account = account if isinstance(account, dict) else {}
company_id = account.get("company_id")
company_name = str(account.get("company_name") or "").strip()
if not company_id or not company_name:
    st.error("Your company identity could not be confirmed. Please sign in again before connecting data.")
    st.stop()

# Authenticated company persistence is enabled. Upload parsing, mapping and
# analysis remain session-cached for speed; durable records are written to the
# signed-in company's isolated Firestore workspace.
DEMO_MODE = False
st.caption(
    "Your uploads are analysed in this session and saved to your company's private workspace. "
    "Only authorised members of this company can access its procurement records."
)

saved_groups = []
extendable_groups = []

CURRENCIES = ["NGN", "KES", "GHS", "ZAR", "USD", "EUR", "GBP", "TZS", "UGX", "INR"]
NOT_MAPPED = "— Not present in this file —"
MAX_UPLOAD_FILE_BYTES = 50 * 1024 * 1024
MAX_UPLOAD_BATCH_BYTES = 100 * 1024 * 1024

# All registered procurement dataset schemas can be uploaded, mapped,
# normalised and quality-checked by engine.onboard_tables(). Ingestion is not
# detector coverage: each implemented check has its own required evidence.
CORE_DATASETS = {key: value["label"] for key, value in engine.DATASET_REGISTRY.items()}
DATASET_LABELS = {
    key: value["label"] for key, value in engine.DATASET_REGISTRY.items()
}
LABEL_TO_DATASET = {label: key for key, label in DATASET_LABELS.items()}


def _account():
    value = st.session_state.get("seepsight_auth")
    return value if isinstance(value, dict) else {}


def _read_bytes(filename, payload):
    suffix = os.path.splitext(filename)[1].lower()
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(payload)
        path = tmp.name
    try:
        return engine.read_any(path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _read_upload(upload):
    return _read_bytes(upload.name, upload.getvalue())


def _upload_size(upload):
    size = getattr(upload, "size", None)
    return int(size if size is not None else len(upload.getvalue()))


def _fingerprint(uploaded_files):
    """Identify the current Streamlit upload without re-hashing large files on every rerun."""
    digest = hashlib.sha256()
    for item in sorted(uploaded_files, key=lambda x: x.name.lower()):
        file_id = getattr(item, "file_id", None)
        digest.update(item.name.encode("utf-8", errors="replace"))
        digest.update(str(getattr(item, "size", 0)).encode("ascii"))
        digest.update(str(getattr(item, "type", "") or "").encode("utf-8"))
        if file_id:
            # Streamlit assigns a stable upload ID for the lifetime of this
            # uploaded object. This avoids reading up to 100 MB just to decide
            # whether the same upload needs to be parsed again after a rerun.
            digest.update(str(file_id).encode("utf-8"))
        else:
            # Compatibility fallback for upload objects without a file ID.
            digest.update(hashlib.sha256(item.getvalue()).digest())
    return digest.hexdigest()


def _template_csv():
    """Return a genuinely blank template containing headers only."""
    columns = [plain.FIELD_LABELS.get(field, field) for field in engine.FLAT_FIELDS]
    return pd.DataFrame(columns=columns).to_csv(index=False)


def _derived_cache():
    """Keep pure upload-derived calculations for this Streamlit session."""
    cache = st.session_state.get("_connect_derived_cache")
    if not isinstance(cache, dict):
        cache = {}
        st.session_state["_connect_derived_cache"] = cache
    return cache


def _dataset_guess(df, filename):
    cache_key = (
        "dataset_guess",
        st.session_state.get("connect_upload_fingerprint"),
        filename,
        len(df),
        tuple(map(str, df.columns)),
    )
    cache = _derived_cache()
    if cache_key in cache:
        return cache[cache_key]

    ranked = engine.detect_dataset_type(df, filename)
    if not ranked:
        ranked = []

    # A flat order export can contain a supplier/vendor column, which may
    # otherwise make the generic registry score it as a supplier master.
    # Require the five core order fields before preferring the order dataset.
    order_map, _, _ = engine.suggest_mapping(
        df,
        engine.DEFAULT_CONFIG["accept_score"],
        ["po_id", "supplier", "supplier_id", "po_date", "ordered_qty", "po_unit_price", "po_total_amount"],
    )
    order_identity = (
        all(field in order_map for field in ("po_id", "po_date", "ordered_qty"))
        and any(field in order_map for field in ("supplier", "supplier_id"))
    )
    order_value = any(field in order_map for field in ("po_unit_price", "po_total_amount"))
    if order_identity and order_value:
        confidence_fields = [
            field for field in ("po_id", "supplier", "supplier_id", "po_date", "ordered_qty", "po_unit_price", "po_total_amount")
            if field in order_map
        ]
        best_score = min(float(order_map[field]["confidence"]) for field in confidence_fields)
        ranked = [item for item in ranked if item["dataset"] != "orders"]
        ranked.insert(0, {
            "dataset": "orders",
            "label": DATASET_LABELS["orders"],
            "confidence": round(best_score, 3),
            "header_hits": len(confidence_fields),
            "filename_hits": 0,
        })
        result = ("orders", round(best_score, 3), ranked)
    elif not ranked:
        result = ("universal", 0.0, [{
            "dataset": "universal", "label": DATASET_LABELS["universal"],
            "confidence": 0.0, "header_hits": 0, "filename_hits": 0,
        }])
    elif ranked[0]["dataset"] == "orders":
        best_score = float(ranked[0]["confidence"])
        ranked = [item for item in ranked if item["dataset"] != "universal"]
        ranked.insert(0, {
            "dataset": "universal",
            "label": DATASET_LABELS["universal"],
            "confidence": best_score,
            "header_hits": int(ranked[0].get("header_hits", 0)),
            "filename_hits": int(ranked[0].get("filename_hits", 0)),
        })
        result = ("universal", best_score, ranked)
    else:
        result = (ranked[0]["dataset"], ranked[0]["confidence"], ranked)

    cache[cache_key] = result
    return result


def _mapping_editor(df, fields, key_prefix, required_fields=None, saved_mapping=None):
    """Show ranked suggestions and let the user confirm or correct each field."""
    required_fields = set(required_fields if required_fields is not None else engine.REQUIRED)
    saved_mapping = saved_mapping if isinstance(saved_mapping, dict) else {}
    cache_key = (
        "mapping_suggestions",
        st.session_state.get("connect_upload_fingerprint"),
        key_prefix,
        tuple(fields),
        len(df),
        tuple(map(str, df.columns)),
    )
    cache = _derived_cache()
    cached = cache.get(cache_key)
    if cached is None:
        suggested, _, _ = engine.suggest_mapping(
            df,
            engine.DEFAULT_CONFIG["accept_score"],
            fields,
        )
        candidates = engine.mapping_candidates(df, fields=fields, top_n=4)
        cache[cache_key] = (suggested, candidates)
    else:
        suggested, candidates = cached
    overrides = {}
    selected = {}
    columns = list(df.columns)

    # Keep the first view compact: required fields and fields with an actual
    # suggested/saved match are shown. Unmapped optional fields remain available
    # on demand instead of creating dozens of empty dropdowns on every rerun.
    visible_fields = [
        field for field in fields
        if field in required_fields
        or field in saved_mapping
        or suggested.get(field)
    ]
    show_all_optional = st.checkbox(
        "Show all optional mapping fields",
        value=False,
        key=f"{key_prefix}_show_all_optional",
        help="Reveal optional fields that have no suggested source-column match.",
    )
    if show_all_optional:
        visible_fields = list(fields)

    for field in visible_fields:
        info = suggested.get(field)
        saved_choice = saved_mapping.get(field)
        if saved_choice in columns or saved_choice == NOT_MAPPED:
            default = saved_choice
        else:
            default = info["column"] if info else NOT_MAPPED
        ranked = candidates.get(field, [])
        ranked_names = [item["column"] for item in ranked]
        options = [NOT_MAPPED] + list(dict.fromkeys(ranked_names + columns))
        if default not in options:
            default = NOT_MAPPED
        label = plain.FIELD_LABELS.get(field, field.replace("_", " ").title())
        if field in required_fields:
            label += " (required)"

        choice = st.selectbox(
            label,
            options,
            index=options.index(default),
            key=f"{key_prefix}_{field}",
            help=(
                "Ranked suggestions appear first. Choose the correct source "
                "column, or select Not present if this file does not contain it."
            ),
        )
        selected[field] = choice
        if choice == NOT_MAPPED:
            if info:
                overrides[field] = None
        elif not info or choice != info["column"]:
            overrides[field] = choice

        if ranked:
            best = ranked[0]
            if choice == best["column"]:
                st.caption(
                    f"Suggested match confidence: {best['confidence']:.0%}. "
                    f"Content compatibility: {best['content_fit']:.0%}."
                )
            elif choice != NOT_MAPPED:
                st.caption("Manual selection — please verify that the values match this field.")
        elif choice != NOT_MAPPED:
            st.caption("No strong automatic match was found. This is a manual selection.")

    return overrides, selected


def _preview(name, df):
    with st.expander(f"Preview: {name} · {len(df):,} rows × {len(df.columns):,} columns", expanded=False):
        st.dataframe(df.head(10), hide_index=True, width="stretch")
        st.caption("Showing the first 10 rows. Original uploaded values are not changed in this preview.")


account = _account()
company_id = account.get("company_id")
company_name = str(account.get("company_name") or "").strip()
if not company_id or not company_name:
    st.error("Your company identity could not be confirmed. Please sign in again before connecting data.")
    st.stop()

# Keep company database connectivity available to the authenticated workspace.
st.markdown("### Database connections")
connection_ui.render_company_database_connections(company_id, account)

if not DEMO_MODE:
    with st.expander("Firestore write/read/cleanup verification", expanded=False):
        if st.button("Run Firestore read/write/cleanup test", key="connect_firestore_full_test"):
            try:
                with st.spinner("Testing Firestore write, read and temporary-document cleanup..."):
                    diagnostic = firestore_db.test_firestore_connection(company_id)
                latency = diagnostic.get("latency_ms") if isinstance(diagnostic, dict) else None
                if latency is not None:
                    st.success(
                        f"Firestore write, read and cleanup test passed. "
                        f"End-to-end latency: {latency:,} ms. Temporary test document deleted."
                    )
                else:
                    st.success("Firestore write, read and cleanup test passed. The temporary test document was deleted.")
            except Exception as exc:
                support_id = uuid.uuid4().hex[:12].upper()
                logging.getLogger(__name__).exception(
                    "Firestore company-dataset diagnostic failed; support_id=%s",
                    support_id,
                )
                st.error(
                    "Firestore verification failed. "
                    f"{str(exc)} "
                    f"Support reference: {support_id}. "
                    "No credential values are displayed."
                )

    st.markdown("### Company workspace")
    st.write(f"**{company_name}**")
    st.caption("Your upload will be associated with the signed-in company account.")

    st.markdown("### Saved procurement datasets")
    try:
        saved_groups = firestore_db.get_company_dataset_groups(company_id)
    except Exception:
        saved_groups = []
        st.warning("Saved datasets could not be loaded right now. Refresh the page and try again.")

    if saved_groups:
        seen_source_hashes = {}
        for group in saved_groups:
            files_label = ", ".join(group.get("files", [])[:4])
            if len(group.get("files", [])) > 4:
                files_label += f" and {len(group['files']) - 4} more"
            group_id = str(group.get("dataset_group_id") or "")
            st.write(f"**{group.get('company_name') or 'Procurement dataset'}**")
            st.caption(
                f"{group.get('file_count', 0)} file(s) · "
                f"{group.get('record_count', 0):,} normalized rows · "
                f"{group.get('source_record_count', 0):,} source rows · "
                f"Dataset reference {group_id[:8] or 'not available'} · "
                f"{group.get('analysis_count', 0):,} saved analysis version(s)"
            )
            if files_label:
                st.caption(files_label)
            exact_duplicate_sources = []
            for file_item in group.get("file_items", []):
                fingerprint = str(file_item.get("source_sha256") or "").strip().lower()
                if not fingerprint:
                    continue
                previous_group = seen_source_hashes.get(fingerprint)
                if previous_group and previous_group != group_id:
                    exact_duplicate_sources.append(
                        (file_item.get("filename") or "Uploaded file", previous_group[:8])
                    )
                else:
                    seen_source_hashes[fingerprint] = group_id
            if exact_duplicate_sources:
                duplicate_names = ", ".join(
                    f"{filename} (also in {previous_id})"
                    for filename, previous_id in exact_duplicate_sources[:3]
                )
                st.warning(
                    "An exact source-file copy is saved in another dataset group: "
                    f"{duplicate_names}. These are separate uploads; Seepsight has not "
                    "merged or deleted either dataset. Compare the dataset references "
                    "before deciding whether one should be removed."
                )
        if account.get("role") == "owner":
            safe_groups = saved_groups
            used_groups = [item for item in saved_groups if item.get("used")]
            pending_groups = [
                item for item in saved_groups if item.get("pending_workspace")
            ]
            protected_groups = [
                item for item in saved_groups
                if not item.get("deletion_safe")
                and not item.get("used")
                and not item.get("pending_workspace")
            ]
            with st.expander("Delete a saved dataset", expanded=False):
                if safe_groups:
                    group_options = {
                        item["dataset_group_id"]: (
                            f"{item.get('company_name') or 'Dataset'} · "
                            f"{item.get('file_count', 0)} file(s) · {item['dataset_group_id'][:8]}"
                        )
                        for item in safe_groups
                    }
                    delete_group_id = st.selectbox(
                        "Choose a dataset to permanently delete",
                        list(group_options),
                        format_func=lambda value: group_options[value],
                        key="delete_dataset_group_choice",
                    )
                    st.warning(
                        "This permanently deletes the selected dataset, its uploaded files, "
                        "source and normalized records, saved analysis and revisions, findings "
                        "and linked case history. Your company account and other datasets remain."
                    )
                    confirm_delete = st.checkbox(
                        "I understand this dataset and its complete analysis history will be permanently deleted.",
                        key="confirm_delete_dataset_group",
                    )
                    if st.button(
                        "Permanently delete selected dataset",
                        type="secondary",
                        disabled=not confirm_delete,
                        key="delete_selected_dataset_group",
                    ):
                        try:
                            deleted = firestore_db.delete_company_dataset_group(company_id, delete_group_id)
                            if deleted:
                                mine = st.session_state.get("mine")
                                mine_is_deleted = (
                                    isinstance(mine, dict)
                                    and mine.get("dataset_group_id") == delete_group_id
                                )
                                connect_is_deleted = (
                                    st.session_state.get("connect_dataset_group_id")
                                    == delete_group_id
                                )
                                if mine_is_deleted:
                                    for key in ("mine", "cases", "chat", "raw", "check", "_done"):
                                        st.session_state.pop(key, None)
                                if connect_is_deleted:
                                    for key in (
                                        "connect_raw", "connect_source_file_bytes",
                                        "connect_upload_fingerprint", "connect_check",
                                        "connect_check_signature", "connect_dataset_types",
                                        "connect_dataset_group_signature",
                                        "connect_dataset_group_id", "_connect_derived_cache",
                                        "_connect_saved_group_cache",
                                    ):
                                        st.session_state.pop(key, None)
                                workspace._invalidate_workspace_list_cache(company_id)
                                workspace._invalidate_workspace_restore_cache(company_id)
                                st.success("The selected dataset and its analysis history were deleted.")
                                st.rerun()
                            else:
                                st.info("That dataset no longer exists.")
                        except PermissionError:
                            st.error("Only the company owner can delete a dataset.")
                        except Exception as exc:
                            st.error(f"Deletion was not completed: {exc}")
                else:
                    st.caption("There are no saved datasets in this company workspace.")
                if used_groups:
                    st.caption("Datasets with saved analysis history:")
                    for item in used_groups:
                        st.write(
                            f"• {item.get('company_name') or 'Dataset'} — "
                            f"{item.get('file_count', 0)} file(s), "
                            f"{int(item.get('analysis_count', 1) or 1)} saved analysis(es)"
                        )
                    st.info(
                        "These datasets have been analysed. You can still delete them above; deletion also removes their linked analysis and case history."
                    )
                if pending_groups:
                    st.caption("Datasets with an unfinished analysis save:")
                    for item in pending_groups:
                        st.write(
                            f"• {item.get('company_name') or 'Dataset'} — "
                            f"{item.get('file_count', 0)} file(s), "
                            f"{item['dataset_group_id'][:8]}"
                        )
                    st.info(
                        "An unfinished save may contain partial records. You can still delete the selected dataset group above if you no longer need it."
                    )
                if protected_groups:
                    st.caption("Older datasets with incomplete links:")
                    for item in protected_groups:
                        st.write(
                            f"• {item.get('company_name') or 'Dataset'} — "
                            f"{item.get('file_count', 0)} file(s), "
                            f"{item['dataset_group_id'][:8]}"
                        )
                    st.info(
                        "Some older records may have incomplete links. Deletion removes all records that can be matched to this dataset group."
                    )

    extendable_groups = [
        item for item in saved_groups
        if item.get("extendable") and item.get("file_items")
    ]

upload_modes = ["Create a separate dataset"]
if extendable_groups:
    upload_modes.append("Merge new data into an existing dataset")
upload_mode = st.radio(
    "How should this upload be handled?",
    upload_modes,
    horizontal=True,
    key="connect_upload_mode",
    disabled=False,
    help="Create a separate dataset, or append new procurement files and records to an existing dataset and rerun analysis on the combined data.",
)
target_group_id = None
if not DEMO_MODE and upload_mode == "Merge new data into an existing dataset" and extendable_groups:
    group_labels = {
        item["dataset_group_id"]: (
            f"{item.get('company_name') or 'Dataset'} · "
            f"{item.get('file_count', 0)} file(s) · {item['dataset_group_id'][:8]}"
        )
        for item in extendable_groups
    }
    target_group_id = st.selectbox(
        "Choose the dataset to extend",
        list(group_labels),
        format_func=lambda value: group_labels[value],
        key="connect_extend_dataset_group",
    )
    st.info("Seepsight will reload the existing dataset, append your new file(s), combine records of matching procurement types, and rerun analysis on the complete dataset. Existing records are retained.")
elif not DEMO_MODE and not extendable_groups:
    st.caption("Create a separate dataset for now. To merge into an existing dataset, its original files must be restorable and verified.")

st.divider()

st.markdown("### Step 1. Choose your data")
left, right = st.columns([1, 1])
with left:
    currency = st.selectbox("Currency used in your procurement records", CURRENCIES, index=0, key="connect_currency")
with right:
    st.download_button(
        "Download a blank procurement template",
        data=_template_csv(),
        file_name="seepsight_procurement_template.csv",
        mime="text/csv",
        use_container_width=True,
    )

uploaded = st.file_uploader(
    "Upload procurement files",
    type=["csv", "tsv", "xlsx", "xls", "json"],
    accept_multiple_files=True,
    help="Supported file types in this version: CSV, TSV, XLSX, XLS and JSON.",
    key="connect_file_uploader",
)

if uploaded:
    oversized = [
        item.name for item in uploaded
        if _upload_size(item) > MAX_UPLOAD_FILE_BYTES
    ]
    total_upload_bytes = sum(_upload_size(item) for item in uploaded)
    if oversized or total_upload_bytes > MAX_UPLOAD_BATCH_BYTES:
        if oversized:
            st.error(
                "Each uploaded file must be 50 MB or smaller: "
                + ", ".join(oversized)
            )
        if total_upload_bytes > MAX_UPLOAD_BATCH_BYTES:
            st.error("The combined upload size must be 100 MB or smaller.")
        st.stop()

    current_fingerprint = _fingerprint(uploaded)
    if st.session_state.get("connect_upload_fingerprint") != current_fingerprint:
        loaded = {}
        source_file_bytes = {}
        errors = []
        for item in uploaded:
            try:
                payload = item.getvalue()
                frame = _read_bytes(item.name, payload)
                if frame.empty or len(frame.columns) == 0:
                    errors.append(f"{item.name}: no usable rows or columns were found.")
                else:
                    loaded[item.name] = frame
                    source_file_bytes[item.name] = payload
            except Exception:
                errors.append(f"{item.name}: could not be read. Check the file format and try again.")
        st.session_state["connect_raw"] = loaded
        st.session_state["connect_source_file_bytes"] = source_file_bytes
        st.session_state["connect_upload_fingerprint"] = current_fingerprint
        # Any upload change invalidates all derived detection/mapping results.
        st.session_state.pop("_connect_derived_cache", None)
        st.session_state.pop("connect_check", None)
        st.session_state.pop("_done", None)
        st.session_state["connect_load_errors"] = errors

if st.button("Clear uploaded files and start again", key="clear_connect_uploads"):
    for key in ("connect_raw", "connect_source_file_bytes", "connect_upload_fingerprint", "connect_check", "connect_check_signature", "connect_dataset_types", "connect_load_errors", "connect_dataset_group_signature", "connect_dataset_group_id", "_connect_derived_cache"):
        st.session_state.pop(key, None)
    st.session_state.pop("_done", None)
    st.rerun()

for message in st.session_state.get("connect_load_errors", []):
    st.error(message)

if target_group_id and not st.session_state.get("connect_raw"):
    st.info("Upload at least one new file or set of records before merging into this saved dataset.")
    st.stop()

raw = dict(st.session_state.get("connect_raw", {}))
source_file_bytes = dict(st.session_state.get("connect_source_file_bytes", {}))
saved_file_kinds = {}
saved_file_mappings = {}

if target_group_id:
    selected_group = next(
        (item for item in extendable_groups if item.get("dataset_group_id") == target_group_id),
        None,
    )
    if not selected_group:
        st.error("The selected saved dataset is no longer available. Refresh and choose it again.")
        st.stop()

    # Original files and mappings are immutable for a saved dataset group.
    # Reuse their parsed session copy on Streamlit reruns instead of repeating
    # one Firestore file read, one mapping read and one file parse per item.
    file_items = selected_group.get("file_items", [])
    saved_group_cache_key = (
        str(company_id),
        str(target_group_id),
        tuple(sorted(str(item.get("dataset_id") or "") for item in file_items)),
    )
    saved_group_cache = st.session_state.setdefault("_connect_saved_group_cache", {})
    cached_group = saved_group_cache.get(saved_group_cache_key)
    cache_is_fresh = (
        isinstance(cached_group, dict)
        and time.monotonic() - float(cached_group.get("fetched_at", 0)) < 300
    )

    try:
        if cache_is_fresh:
            restored = cached_group["restored"]
        else:
            restored = {
                "raw": {},
                "source_file_bytes": {},
                "saved_file_kinds": {},
                "saved_file_mappings": {},
            }
            for file_item in file_items:
                dataset_id = file_item["dataset_id"]
                saved = firestore_db.get_original_file(company_id, dataset_id)
                filename = saved.get("filename") or file_item.get("filename")
                restored["raw"][filename] = _read_bytes(filename, saved["data"])
                restored["source_file_bytes"][filename] = saved["data"]
                restored["saved_file_kinds"][filename] = file_item.get("dataset_type")
                saved_mapping = firestore_db.get_company_mapping(company_id, dataset_id) or {}
                restored["saved_file_mappings"][filename] = saved_mapping.get("mapping", saved_mapping)
            saved_group_cache[saved_group_cache_key] = {
                "fetched_at": time.monotonic(),
                "restored": restored,
            }

        # Preserve both versions when daily uploads reuse a filename. The
        # new file receives a stable, human-readable suffix before it is saved.
        conflicts = sorted(set(restored["raw"]).intersection(raw))
        for original_name in conflicts:
            stem, suffix = os.path.splitext(original_name)
            candidate = original_name
            counter = 2
            while candidate in restored["raw"] or candidate in raw:
                candidate = f"{stem} ({counter}){suffix}"
                counter += 1
            raw[candidate] = raw.pop(original_name)
            if original_name in source_file_bytes:
                source_file_bytes[candidate] = source_file_bytes.pop(original_name)
        raw.update(restored["raw"])
        source_file_bytes.update(restored["source_file_bytes"])
        saved_file_kinds.update(restored["saved_file_kinds"])
        saved_file_mappings.update(restored["saved_file_mappings"])
    except Exception:
        st.error("The saved dataset's original files could not all be restored and verified. No combined analysis was started.")
        st.stop()

if not raw:
    st.info("Upload one or more procurement files to begin. You can also download the blank template to see the expected fields.")
    st.stop()

st.markdown("### Step 2. Preview and identify each dataset")
for filename, frame in raw.items():
    _preview(filename, frame)

st.caption(
    "Seepsight checks file names and column headers to suggest a dataset type. "
    "Confirm the classification before continuing."
)

kinds = {}
rankings = {}
for filename, frame in raw.items():
    guessed, confidence, ranked = _dataset_guess(frame, filename)
    rankings[filename] = ranked
    labels = list(DATASET_LABELS.values())
    guessed_label = DATASET_LABELS.get(guessed, DATASET_LABELS["orders"])
    with st.container(border=True):
        st.write(f"**{filename}**")
        confidence_value = pd.to_numeric(pd.Series([confidence]), errors="coerce").iloc[0]
        confidence_value = 0.0 if pd.isna(confidence_value) else max(0.0, min(1.0, float(confidence_value)))
        st.caption(
            f"{len(frame):,} rows · {len(frame.columns):,} columns · "
            f"suggested: {guessed_label} ({confidence_value:.0%} recognition signal)"
        )
        saved_kind = saved_file_kinds.get(filename)
        if saved_kind in DATASET_LABELS:
            chosen_label = st.selectbox(
                "Saved procurement information type",
                labels,
                index=labels.index(DATASET_LABELS[saved_kind]),
                key=f"dataset_type_{target_group_id or 'new'}_{hashlib.sha1(filename.encode()).hexdigest()[:10]}",
                disabled=True,
            )
        else:
            chosen_label = st.selectbox(
                "What kind of procurement information is this?",
                labels,
                index=labels.index(guessed_label),
                key=f"dataset_type_{hashlib.sha1(filename.encode()).hexdigest()[:10]}",
            )
        kinds[filename] = saved_kind if saved_kind in DATASET_LABELS else LABEL_TO_DATASET[chosen_label]
        # A comprehensive export is still an order-ledger source even when it
        # also contains receipt, invoice, supplier, payment or contract columns.
        # Classify it by the information present, not by filename or one dataset
        # label selected from a mixed set of headers.
        candidate_mapping, _, _ = engine.suggest_mapping(
            frame, fields=engine.FLAT_FIELDS
        )
        has_order_identity = (
            "po_id" in candidate_mapping
            and ("supplier" in candidate_mapping or "supplier_id" in candidate_mapping)
            and "po_date" in candidate_mapping
            and "ordered_qty" in candidate_mapping
        )
        has_order_value = any(
            field in candidate_mapping
            for field in ("po_unit_price", "po_total_amount")
        )
        if has_order_identity and has_order_value:
            kinds[filename] = "orders"
            st.caption(
                "Seepsight recognised this as a purchase-order ledger, including "
                "any receipt, invoice, supplier, payment or contract fields in it."
            )
        if len(ranked) > 1:
            alternatives = ", ".join(
                f"{DATASET_LABELS[item['dataset']]} "
                f"{max(0.0, min(1.0, float(item.get('confidence', 0) or 0))):.0%}"
                for item in ranked[:3]
            )
            st.caption(f"Other recognition signals: {alternatives}")

# Every recognised procurement dataset can be analysed independently.
# Order-ledger detectors activate only when mapped PO evidence is supplied.
core_files = dict(kinds)

if not core_files:
    st.error("Upload at least one procurement dataset to continue.")
    st.stop()

# Multiple files of the same type are mapped individually and merged under
# explicit engine rules before the combined analysis is run.

st.markdown("### Step 3. Confirm column mappings")
if any(list(core_files.values()).count(kind) > 1 for kind in set(core_files.values())):
    st.info(
        "Files of the same procurement type can be combined. Map each file separately. "
        "Exact duplicate rows are removed; conflicting purchase-order rows with the same PO number "
        "are blocked for review instead of choosing one version automatically."
    )
multiple_tables = len(core_files) > 1
single_file = len(raw) == 1 and len(core_files) == 1 and next(iter(core_files.values())) == "orders"
mapping_overrides = {}
selected_mappings = {}
file_mapping_overrides = {}

if single_file:
    filename = next(iter(core_files))
    frame = raw[filename]
    fields = engine.FLAT_FIELDS
    with st.expander(f"Map columns in {filename}", expanded=True):
        one_overrides, one_selected = _mapping_editor(
            frame, fields, f"connect_single_map_{target_group_id or 'new'}", engine.REQUIRED,
            saved_file_mappings.get(filename),
        )
    mapping_overrides = one_overrides
    selected_mappings["orders"] = one_selected
else:
    for filename, kind in core_files.items():
        frame = raw[filename]
        fields = engine.TABLE_FIELDS[kind]
        with st.expander(f"{CORE_DATASETS[kind]} · {filename}", expanded=(kind == "orders")):
            required_fields = engine.REQUIRED if kind == "orders" else engine.DATASET_REGISTRY[kind].get("mapping_required", engine.DATASET_REGISTRY[kind].get("required", []))
            overrides, selected = _mapping_editor(
                frame, fields, f"map_{kind}_{target_group_id or 'new'}_{hashlib.sha1(filename.encode()).hexdigest()[:8]}", required_fields,
                saved_file_mappings.get(filename),
            )
        file_mapping_overrides[filename] = overrides
        selected_mappings[filename] = selected

# Date interpretation must be explicit when a source uses ambiguous numeric dates.
date_format_label = st.selectbox(
    "Date format in your files",
    [
        "Automatic (day-first when ambiguous)",
        "Day/month/year (DMY)",
        "Month/day/year (MDY)",
    ],
    index=0,
    help="For dates such as 03/04/2026, choose DMY or MDY to avoid interpreting the date incorrectly.",
    key=f"connect_date_format_{target_group_id or 'new'}",
)
date_format = {"Automatic (day-first when ambiguous)": "auto",
               "Day/month/year (DMY)": "DMY",
               "Month/day/year (MDY)": "MDY"}[date_format_label]

# Build a deterministic signature from every input that can change the result.
# This prevents a previous check from being processed after edits to data,
# dataset classification, company, currency or mapping selections.
signature_payload = {
    "fingerprint": st.session_state.get("connect_upload_fingerprint"),
    "company_id": str(company_id),
    "company_name": company_name,
    "target_group_id": target_group_id,
    "currency": currency,
    "date_format": date_format,
    "kinds": sorted(kinds.items()),
    "mappings": selected_mappings,
}
check_signature = hashlib.sha256(repr(signature_payload).encode("utf-8")).hexdigest()
if st.session_state.get("connect_check_signature") != check_signature:
    st.session_state.pop("connect_check", None)
    st.session_state.pop("_done", None)

# Keep one stable dataset identity for this exact upload + mapping configuration.
# Generating a fresh UUID on every Streamlit rerun invalidates the workspace and
# can repeatedly rebuild the same analysis.
previous_signature = st.session_state.get("connect_dataset_group_signature")
previous_group_id = st.session_state.get("connect_dataset_group_id")
if target_group_id:
    dataset_group_id = target_group_id
elif previous_signature == check_signature and previous_group_id:
    dataset_group_id = previous_group_id
else:
    dataset_group_id = uuid.uuid4().hex
st.session_state["connect_dataset_group_signature"] = check_signature
st.session_state["connect_dataset_group_id"] = dataset_group_id

st.markdown("### Step 4. Validate your procurement records")
st.caption("The check uses the mappings shown above. Review uncertain matches before proceeding.")

if st.button("Validate, analyse and open session workspace", type="primary", use_container_width=True, key="run_connect_check"):
    config = {"currency": currency, "date_format": date_format}
    try:
        with st.spinner("Recognising fields, validating records and running available checks..."):
            if single_file:
                filename = next(iter(core_files))
                result = engine.onboard(
                    df=raw[filename],
                    overrides=mapping_overrides,
                    config=config,
                    verbose=False,
                )
            else:
                mapped_files = {}
                grouped_frames = {}
                ambiguous_source_dates = []
                for filename, kind in core_files.items():
                    choices = selected_mappings.get(filename, {})
                    file_map = {
                        field: {"column": column}
                        for field, column in choices.items()
                        if column != NOT_MAPPED and column in raw[filename].columns
                    }
                    if date_format == "auto":
                        for field, info in file_map.items():
                            if engine.CONTRACT[field]["kind"] == "date":
                                count = engine.ambiguous_numeric_date_count(raw[filename][info["column"]])
                                if count:
                                    ambiguous_source_dates.append(f"{filename} · {field}: {count}")
                    mapped = engine.apply_mapping(raw[filename], file_map, date_format=date_format)
                    mapped_files[filename] = mapped
                    grouped_frames.setdefault(kind, []).append(mapped)

                tables = {}
                table_overrides = {}
                merge_report = {}
                for kind, frames in grouped_frames.items():
                    combined, details = engine.combine_dataset_frames(kind, frames)
                    tables[kind] = combined
                    table_overrides[kind] = {
                        field: field for field in combined.columns
                    }
                    merge_report[kind] = details

                result = engine.onboard_tables(
                    tables,
                    overrides=table_overrides,
                    config=config,
                    verbose=False,
                )
                result["dataset_merge"] = merge_report
                if ambiguous_source_dates:
                    result.setdefault("quality", {}).setdefault("warnings", []).append(
                        "Ambiguous numeric dates were interpreted day-first by default. "
                        "Select DMY or MDY above to match the source file. "
                        "Affected fields: " + ", ".join(ambiguous_source_dates) + "."
                    )
                st.session_state["connect_file_normalized_tables"] = mapped_files
            if single_file:
                filename = next(iter(core_files))
                st.session_state["connect_file_normalized_tables"] = {
                    filename: result.get("normalized_tables", {}).get("orders", raw[filename])
                }
        st.session_state["connect_check"] = result
        st.session_state["connect_check_signature"] = check_signature
        st.session_state.pop("_done", None)
    except ValueError as exc:
        st.error(str(exc))
        st.stop()
    except Exception:
        st.error("We could not validate these records. Check the file structure and mappings, then try again.")
        st.stop()

result = st.session_state.get("connect_check")
if result and st.session_state.get("connect_check_signature") == check_signature:
    quality = result.get("quality", {})
    merge_report = result.get("dataset_merge", {})
    if merge_report:
        with st.expander("Review multi-file merge results"):
            for dataset_name, details in merge_report.items():
                st.write(f"**{DATASET_LABELS.get(dataset_name, dataset_name)}**")
                st.caption(
                    f"{details.get('files_combined', 0)} files · "
                    f"{details.get('rows_before_deduplication', 0):,} input rows · "
                    f"{details.get('exact_duplicate_rows_removed', 0):,} exact duplicate rows removed · "
                    f"{details.get('duplicate_order_ids_removed', 0):,} equivalent PO IDs consolidated · "
                    f"{details.get('rows_after_deduplication', 0):,} rows retained"
                )
    st.markdown("### Step 5. Review validation results")

    if result.get("stopped"):
        st.error(result["stopped"])
        missing = result.get("needs_choice", [])
        if missing:
            st.write("Fields still requiring a match: " + ", ".join(plain.FIELD_LABELS.get(field, field) for field in missing))
    else:
        rows_in = int(quality.get("rows_in_file", 0) or 0)
        rows_used = int(quality.get("rows_used", 0) or 0)
        if result.get("universal_analysis"):
            st.success(
                f"Validation completed: {rows_used:,} of {rows_in:,} procurement records "
                f"across {result['universal_analysis'].get('dataset_count', 0)} dataset type(s) are available for analysis."
            )
        else:
            st.success(f"Validation completed: {rows_used:,} of {rows_in:,} order rows are available for analysis.")

        dropped = quality.get("dropped", {})
        if isinstance(dropped, dict) and dropped:
            for reason, count in dropped.items():
                if count:
                    # Quality summaries can contain numeric counts as well as
                    # explanatory values from different dataset validators.
                    # Format numeric values with separators, but never let a
                    # non-numeric value crash the entire upload workflow.
                    try:
                        numeric_count = float(count)
                        display_count = (
                            f"{int(numeric_count):,}"
                            if numeric_count.is_integer()
                            else f"{numeric_count:,}"
                        )
                    except (TypeError, ValueError, OverflowError):
                        display_count = str(count)
                    st.write(
                        f"• {str(reason).replace('_', ' ').capitalize()}: "
                        f"{display_count}"
                    )

        warnings = quality.get("warnings", [])
        if warnings:
            st.markdown("**Items to review**")
            for warning in warnings:
                st.warning(warning)
        else:
            st.write("No additional data-quality warnings were returned by the current checks.")

        # Show the parsed dates behind date-sequence warnings so users can
        # verify the affected source records before changing date interpretation.
        date_findings = result.get("findings")
        date_ledger = result.get("ledger")
        if (
            isinstance(date_findings, pd.DataFrame)
            and not date_findings.empty
            and isinstance(date_ledger, pd.DataFrame)
            and {"po_id", "po_date", "received_date"}.issubset(date_ledger.columns)
        ):
            invalid_dates = date_findings[
                date_findings["finding_type"].eq("Invalid delivery date sequence")
            ]
            affected_ids = set()
            for _, finding in invalid_dates.iterrows():
                ids = finding.get("po_ids")
                if isinstance(ids, (list, tuple, set)):
                    affected_ids.update(str(value) for value in ids if value is not None)
                elif pd.notna(finding.get("po_id")):
                    affected_ids.add(str(finding.get("po_id")))
            if affected_ids:
                affected = date_ledger[
                    date_ledger["po_id"].astype(str).isin(affected_ids)
                ]
                columns = [
                    name for name in ("po_id", "supplier", "product", "po_date", "received_date")
                    if name in affected.columns
                ]
                with st.expander("Inspect purchase orders with date-sequence warnings"):
                    st.dataframe(affected[columns], hide_index=True, use_container_width=True)
                    st.caption(
                        "These are dates after the selected date format was applied. "
                        "Compare them with the original source cells before changing DMY/MDY "
                        "and rerunning the analysis."
                    )

        st.markdown("**Available procurement checks**")
        for detector, status in quality.get("detectors", {}).items():
            label = plain.CHECK_LABELS.get(detector, detector)
            if status == "ready":
                st.write(f"✓ {label} — ready to run (required fields mapped)")
            else:
                reason = str(status).strip()
                if reason.lower().startswith("skipped"):
                    reason = reason.split("-", 1)[-1].strip()
                st.write(f"• {label} — skipped; required evidence missing: {reason}")

        with st.expander("Review confirmed column mappings"):
            mapping_rows = []
            for field, info in result.get("mapping", {}).items():
                mapping_rows.append({
                    "Seepsight field": plain.FIELD_LABELS.get(field.split(".")[-1], field),
                    "Source column": info.get("column"),
                    "Confidence": (
                        f"{max(0.0, min(1.0, float(info.get('confidence', 0) or 0))):.0%}"
                    ),
                    "Mapping source": info.get("source", "automatic"),
                })
            if mapping_rows:
                st.dataframe(pd.DataFrame(mapping_rows), hide_index=True, width="stretch")
            else:
                st.info("No column mappings were returned.")

        dataset_quality = result.get("dataset_quality", {})
        if dataset_quality:
            st.markdown("**Dataset-level quality review**")
            quality_rows = []
            for dataset_name, details in dataset_quality.items():
                quality_rows.append({
                    "Dataset": DATASET_LABELS.get(dataset_name, dataset_name),
                    "Rows received": details.get("rows_in_file", 0),
                    "Rows normalised": details.get("rows_normalised", 0),
                    "Duplicate rows": details.get("duplicate_rows", 0),
                    "Duplicate key rows": details.get("duplicate_key_rows", 0),
                    "Readiness": details.get("readiness", "not assessed"),
                })
            st.dataframe(pd.DataFrame(quality_rows), hide_index=True, width="stretch")
            with st.expander("Review dataset field and key details"):
                for dataset_name, details in dataset_quality.items():
                    st.write(f"**{DATASET_LABELS.get(dataset_name, dataset_name)}**")
                    st.caption(f"Key field: {details.get('key_field') or 'No recognised key'}")
                    missing = details.get("missing_required_fields", [])
                    if missing:
                        st.warning("Required fields missing: " + ", ".join(plain.FIELD_LABELS.get(field, field) for field in missing))
                    unmapped_columns = details.get("unmapped_columns", [])
                    if unmapped_columns:
                        st.caption("Unmapped source columns: " + ", ".join(map(str, unmapped_columns)))
                    numeric_gaps = {field: count for field, count in details.get("missing_numeric_values", {}).items() if count}
                    if numeric_gaps:
                        st.caption("Missing or non-numeric values: " + ", ".join(f"{field}: {count}" for field, count in numeric_gaps.items()))

        relationships = result.get("relationships", {})
        if relationships:
            st.markdown("**Cross-dataset relationship checks**")
            relationship_rows = []
            for relationship, details in relationships.items():
                relationship_rows.append({
                    "Relationship": relationship.replace("_", " "),
                    "Matched keys": details.get("matched_keys", 0),
                    "Unmatched keys": details.get("orphan_keys", max(details.get("source_keys", 0) - details.get("matched_keys", 0), 0)),
                    "Source keys": details.get("source_keys", 0),
                    "Coverage": f"{details.get('coverage', 0):.0%}",
                })
            st.dataframe(pd.DataFrame(relationship_rows), hide_index=True, width="stretch")
        else:
            st.caption("No cross-dataset key relationships could be assessed from the mapped fields supplied.")

        st.markdown("**Detector coverage**")
        st.caption(
            "The checks above show which implemented controls have the required mapped fields "
            "for this upload and which are skipped because evidence is missing. Only checks marked "
            "ready are eligible to run. A ready check may produce no finding; a skipped check has "
            "not passed and must not be interpreted as a clean result."
        )

        st.markdown("### Step 6. Open your company workspace")
        st.caption("Your results are saved to the company workspace. The owner can later delete this dataset or clear all company procurement data.")
        if not st.session_state.get("_done"):
                try:
                    status_message = "Saving original files and preparing your company workspace..."
                    stage = "Starting company workspace persistence"
                    stage_started_at = time.perf_counter()
                    support_id = uuid.uuid4().hex[:12].upper()
                    saved_upload_ids = []
                    upload_started_at = time.perf_counter()
                    stage_started_at = upload_started_at
                    with st.status(status_message, expanded=True) as status:
                        for source_filename, source_frame in raw.items():
                            source_bytes = source_file_bytes[source_filename]
                            source_sha256 = hashlib.sha256(source_bytes).hexdigest()
                            upload_id = hashlib.sha256(
                                (dataset_group_id + ":" + source_filename + ":" + source_sha256).encode("utf-8")
                            ).hexdigest()[:32]
                            dataset_kind = kinds[source_filename]
                            dataset_metadata = {
                                "dataset_type": dataset_kind,
                                "filename": source_filename,
                                "status": "saving",
                                "record_count": int(len(source_frame)),
                                "source_sha256": source_sha256,
                                "dataset_group_id": dataset_group_id,
                                "company_name": company_name,
                                "currency": str(currency).upper(),
                            }
                            normalized_tables = st.session_state.get("connect_file_normalized_tables", {})
                            normalized_frame = normalized_tables.get(source_filename)
                            source_frame = raw[source_filename]
                            if not isinstance(normalized_frame, pd.DataFrame) or not isinstance(source_frame, pd.DataFrame):
                                raise RuntimeError(
                                    f"Validated source and normalized records for {DATASET_LABELS.get(dataset_kind, dataset_kind)} "
                                    "were not returned by the ingestion engine."
                                )
                            dataset_metadata["source_record_count"] = int(len(source_frame))
                            dataset_metadata["normalized_record_count"] = int(len(normalized_frame))
                            dataset_metadata["schema_version"] = "1"
                            stage = "Saving dataset metadata"
                            stage_started_at = time.perf_counter()
                            status.write("Saving dataset metadata")
                            save_company_dataset(company_id, upload_id, dataset_metadata)
                            stage = "Saving original file chunks"
                            stage_started_at = time.perf_counter()
                            status.write("Saving original file")
                            save_original_file(company_id, upload_id, source_filename, source_bytes)
                            stage = "Saving confirmed column mapping"
                            stage_started_at = time.perf_counter()
                            save_company_mapping(company_id, upload_id, selected_mappings.get(source_filename, selected_mappings.get(dataset_kind, {})))
                            source_records = source_frame.astype(object).where(
                                pd.notna(source_frame), None
                            ).to_dict("records")
                            # Preserve Excel numeric source cells as their displayed
                            # string representation; CSV and JSON retain their source
                            # text/Decimal representation from engine.read_any().
                            for source_record in source_records:
                                for field, value in list(source_record.items()):
                                    if isinstance(value, float):
                                        source_record[field] = str(value)
                            stage = "Saving original source rows in compact chunks"
                            stage_started_at = time.perf_counter()
                            status.write(f"Saving {len(source_records):,} original source rows")
                            save_dataset_records(
                                company_id, upload_id, source_records,
                                collection_name="source_records",
                            )
                            saved_records = normalized_frame.astype(object).where(
                                pd.notna(normalized_frame), None
                            ).to_dict("records")
                            stage = "Saving normalized procurement rows in compact chunks"
                            stage_started_at = time.perf_counter()
                            status.write(f"Saving {len(saved_records):,} normalized rows")
                            save_dataset_records(company_id, upload_id, saved_records)
                            # All durable components for this file are now confirmed:
                            # original bytes, mapping, source rows and normalized rows.
                            # Promote the metadata only after every write succeeds so
                            # interrupted uploads remain visibly incomplete and recoverable.
                            dataset_metadata["status"] = "complete"
                            dataset_metadata["original_file_saved"] = True
                            dataset_metadata["source_records_saved"] = True
                            dataset_metadata["records_saved"] = True
                            dataset_metadata["mapping_saved"] = True
                            stage = "Confirming dataset persistence"
                            stage_started_at = time.perf_counter()
                            save_company_dataset(company_id, upload_id, dataset_metadata)
                            saved_upload_ids.append(upload_id)
                        st.write(f"Saved {len(saved_upload_ids)} original file(s), source rows and normalized records to the company's Firestore workspace.")
                        stage = "Building findings and supporting evidence"
                        stage_started_at = time.perf_counter()
                        status.write("Preparing findings and supporting evidence")
                        pack = workspace.from_result(result, company_name, company_id)
                        analysis_id = dataset_group_id
                        pack["dataset_group_id"] = dataset_group_id
                        stage = "Saving the analysis workspace"
                        stage_started_at = time.perf_counter()
                        status.write("Saving analysis workspace")
                        saved_analysis_id = workspace.persist(pack, analysis_id)
                        if not saved_analysis_id:
                            raise RuntimeError("The analysis workspace was not confirmed as saved.")
                        pack["analysis_id"] = analysis_id
                        st.session_state["mine"] = pack
                        # Seed historical price intelligence from validated PO rows.
                        # Stable record keys make retries and re-analysis idempotent.
                        price_records_saved = 0
                        price_records_failed = 0
                        price_records = []
                        try:
                            price_records = price_intelligence.build_purchase_order_price_records(
                                result.get("ledger"),
                                result.get("config", {}).get("currency"),
                                source_dataset_id=dataset_group_id,
                            )
                            price_records_saved = firestore_db.save_company_price_records(
                                company_id, price_records
                            )
                        except Exception:
                            price_records_failed = max(len(price_records), 1)
                            logging.exception(
                                "Could not import uploaded PO price observations "
                                "for company dataset group %s",
                                dataset_group_id,
                            )
                        if price_records_saved:
                            st.caption(
                                f"{price_records_saved:,} purchase-order price observations "
                                "are available to Best Price Check and Price Trends."
                            )
                        elif not price_records_failed:
                            st.caption(
                                "No automatic purchase-order price history was added. "
                                "Map item/product, unit of measure, PO unit price and PO date, "
                                "and confirm the workspace currency during upload to enable it."
                            )
                        if price_records_failed:
                            st.warning(
                                f"{price_records_failed:,} price observations could not be saved. "
                                "Your procurement analysis is saved; verify the price history "
                                "before relying on a complete benchmark."
                            )
                        status.update(label="Your procurement review is ready", state="complete")
                    st.session_state["_ws_next"] = "mine"
                    st.session_state["_done"] = True
                    st.rerun()
                except Exception as exc:
                    logging.exception(
                        "Company workspace persistence failed at stage=%s support_id=%s "
                        "stage_duration_seconds=%.2f total_duration_seconds=%.2f",
                        stage,
                        support_id,
                        time.perf_counter() - stage_started_at,
                        time.perf_counter() - upload_started_at,
                    )
                    st.error(
                        "Company workspace setup did not finish. "
                        f"Failed stage: {stage}. "
                        f"Error type: {type(exc).__name__}. "
                        f"Support reference: {support_id}."
                    )
                    if saved_upload_ids:
                        st.warning(
                            f"{len(saved_upload_ids)} file(s) reached the saved-record stage before this failure. "
                            "The incomplete workspace has not been activated. Do not delete the saved dataset; "
                            "share the support reference so the failure can be diagnosed safely."
                        )
                    else:
                        st.caption("No complete file upload was confirmed before the failure. Your original upload remains available in this session.")

if st.session_state.get("_done"):
    st.success("Your review is ready. Open Overview in the navigation menu to view your procurement intelligence.")
