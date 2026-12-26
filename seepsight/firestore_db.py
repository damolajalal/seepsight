
"""
Seepsight Firestore Database Module
-----------------------------------
Secure server-side Firebase Admin connection and
tenant-isolated Firestore persistence.

Responsibilities:
- Initialize Firebase Admin securely.
- Connect to Cloud Firestore.
- Test read/write/delete permissions.
- Save and retrieve company datasets.
- Save and retrieve procurement records.
- Save and retrieve dataset mappings.
- Save and retrieve analysis results.
"""

import uuid
import hashlib
import math
import json
import re
import logging
import zlib
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation

import streamlit as st


# ============================================================
# 1. FIREBASE INITIALIZATION
# ============================================================

def get_firestore_client():
    """
    Return an authenticated Firestore client.

    Uses Firebase Admin credentials stored in Streamlit Secrets.
    Reuses an existing Firebase Admin application when available.
    """

    try:
        import firebase_admin
        from firebase_admin import credentials, firestore

    except ImportError as exc:
        raise RuntimeError(
            "Firebase Admin SDK is missing. "
            "Add firebase-admin to requirements.txt."
        ) from exc

    try:
        app = firebase_admin.get_app()

    except ValueError:

        if "firebase_admin" not in st.secrets:
            raise RuntimeError(
                "Firebase Admin credentials are missing. "
                "Configure [firebase_admin] in Streamlit Secrets."
            )

        service_account_info = dict(
            st.secrets["firebase_admin"]
        )

        required_fields = [
            "project_id",
            "private_key",
            "client_email",
        ]

        missing = [
            field
            for field in required_fields
            if not service_account_info.get(field)
        ]

        if missing:
            raise RuntimeError(
                "Firebase credentials are incomplete. "
                f"Missing fields: {', '.join(missing)}"
            )

        # Correct escaped newlines in service-account keys.
        service_account_info["private_key"] = (
            service_account_info["private_key"].replace(
                "\\n", "\n"
            )
        )

        try:
            credential = credentials.Certificate(
                service_account_info
            )

            app = firebase_admin.initialize_app(
                credential,
                options={
                    "projectId": service_account_info["project_id"]
                },
            )

        except Exception as exc:
            raise RuntimeError(
                "Firebase Admin initialization failed. "
                "Check your service-account credentials "
                "and Firebase project configuration."
            ) from exc

    try:
        return firestore.client(app=app)

    except Exception as exc:
        raise RuntimeError(
            "Could not create the Firestore client. "
            "Check that Cloud Firestore is enabled."
        ) from exc


# ============================================================
# 2. CONNECTION DIAGNOSTICS
# ============================================================

def test_firestore_connection(company_id):
    """Verify write/read/delete on the same company dataset path used by uploads."""
    import time
    from google.api_core.retry import Retry

    company = _company_ref(company_id)
    test_id = f"_diagnostic_{uuid.uuid4().hex}"
    test_ref = company.collection("datasets").document(test_id)
    operation_error = None
    cleanup_error = None
    stage = "write"
    started_at = time.perf_counter()
    retry = Retry(deadline=8)

    try:
        test_ref.set({
            "dataset_id": test_id,
            "status": "diagnostic",
            "purpose": "temporary_firestore_write_read_test",
            "created_at": datetime.now(timezone.utc),
        }, retry=retry, timeout=10)
        stage = "read"
        snapshot = test_ref.get(retry=retry, timeout=10)
        if not snapshot.exists:
            raise RuntimeError("Temporary dataset metadata document was not found after writing.")
        data = snapshot.to_dict() or {}
        if data.get("status") != "diagnostic":
            raise RuntimeError("Firestore returned unexpected diagnostic data.")
    except Exception as exc:
        operation_error = exc
    finally:
        try:
            stage_for_cleanup = stage
            test_ref.delete(retry=retry, timeout=10)
        except Exception as exc:
            cleanup_error = exc

    def _safe_error_detail(exc):
        cause = exc
        while getattr(cause, "__cause__", None) is not None:
            cause = cause.__cause__
        code = getattr(cause, "code", None)
        try:
            code = code() if callable(code) else code
        except Exception:
            code = None
        code_text = getattr(code, "name", None) or (str(code) if code is not None else "unavailable")
        return f"{type(cause).__name__}; service_code={code_text}"

    if operation_error is not None:
        raise RuntimeError(
            f"Firestore company-dataset {stage} check failed "
            f"({_safe_error_detail(operation_error)})."
        ) from operation_error
    if cleanup_error is not None:
        raise RuntimeError(
            f"Firestore diagnostic cleanup failed "
            f"({_safe_error_detail(cleanup_error)})."
        ) from cleanup_error
    return {
        "connected": True,
        "latency_ms": round((time.perf_counter() - started_at) * 1000),
    }

# ============================================================
# 3. INPUT VALIDATION AND NORMALISATION
# ============================================================

def _validate_id(value, field_name):
    """Validate Firestore document identifiers."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name} must be a non-empty string."
        )

    value = value.strip()

    if "/" in value:
        raise ValueError(
            f"{field_name} cannot contain '/'."
        )
    if len(value.encode("utf-8")) > 128:
        raise ValueError(f"{field_name} cannot exceed 128 UTF-8 bytes.")

    return value


def _normalise(value):
    """
    Convert common Python values into Firestore-compatible values.
    """

    if value is None:
        return None

    if isinstance(value, dict):
        cleaned = {
            str(key): _normalise(item)
            for key, item in value.items()
        }
        if set(cleaned) in ({_DECIMAL_MARKER}, {_ESCAPED_MAP_MARKER}):
            return {
                _ESCAPED_MAP_MARKER: {
                    "entries": [[key, item] for key, item in cleaned.items()]
                }
            }
        return cleaned

    if isinstance(value, (list, tuple)):
        return [
            _normalise(item)
            for item in value
        ]

    if isinstance(value, datetime):
        return value

    if isinstance(value, date):
        return datetime.combine(
            value,
            datetime.min.time(),
            tzinfo=timezone.utc,
        )

    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        return {_DECIMAL_MARKER: format(value, "f")}

    if isinstance(value, float):
        return value if math.isfinite(value) else None

    if isinstance(value, (str, int, bool)):
        return value

    # Handle common Pandas and NumPy scalar values.
    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime()

    if hasattr(value, "item"):
        try:
            return _normalise(value.item())
        except (ValueError, TypeError):
            pass

    # Handle pandas missing values where available.
    try:
        import pandas as pd

        missing = pd.isna(value)

        if missing is True or type(missing).__name__ == "bool_" and bool(missing):
            return None

    except (ImportError, TypeError, ValueError):
        pass

    raise TypeError(
        f"Unsupported Firestore data type: {type(value).__name__}"
    )


_DECIMAL_MARKER = "__seepsight_decimal__"
_ESCAPED_MAP_MARKER = "__seepsight_escaped_map__"


def _normalise_workspace_value(value):
    """Preserve Decimal values exactly in durable analysis workspaces."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        return {_DECIMAL_MARKER: format(value, "f")}
    if isinstance(value, dict):
        cleaned = {
            str(key): _normalise_workspace_value(item)
            for key, item in value.items()
        }
        # Escape user dictionaries that would otherwise be mistaken for our
        # internal Decimal marker during restoration.
        if set(cleaned) in ({_DECIMAL_MARKER}, {_ESCAPED_MAP_MARKER}):
            return {
                _ESCAPED_MAP_MARKER: {
                    "entries": [[key, item] for key, item in cleaned.items()]
                }
            }
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_normalise_workspace_value(item) for item in value]
    return _normalise(value)


def _denormalise_workspace_value(value):
    """Restore exact Decimal values encoded in durable Firestore payloads."""
    if isinstance(value, dict):
        if set(value) == {_ESCAPED_MAP_MARKER} and isinstance(value[_ESCAPED_MAP_MARKER], dict):
            payload = value[_ESCAPED_MAP_MARKER]
            if set(payload) == {"entries"} and isinstance(payload["entries"], list):
                return {
                    key: _denormalise_workspace_value(item)
                    for key, item in payload["entries"]
                }
        if (
            set(value) == {_DECIMAL_MARKER}
            and isinstance(value[_DECIMAL_MARKER], str)
        ):
            try:
                return Decimal(value[_DECIMAL_MARKER])
            except InvalidOperation:
                return dict(value)
        return {
            key: _denormalise_workspace_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_denormalise_workspace_value(item) for item in value]
    return value


def verify_company_access(company_id):
    """
    Verify the current Firebase identity and active membership.

    A company ID from session state is only a requested resource. Access
    is granted only when Firebase verifies the ID token and Firestore
    membership records resolve that same company for the verified UID.
    """
    company_id = _validate_id(company_id, "company_id")

    account = st.session_state.get("seepsight_auth")
    if not isinstance(account, dict):
        raise PermissionError("Please sign in before accessing company data.")

    id_token = account.get("id_token")
    session_uid = account.get("uid")
    if not id_token or not session_uid:
        raise PermissionError("Your sign-in session is incomplete. Please sign in again.")

    try:
        import firebase_admin
        from firebase_admin import auth as firebase_auth

        app = firebase_admin.get_app()
        decoded_token = firebase_auth.verify_id_token(
            id_token,
            app=app,
            check_revoked=True,
        )
    except Exception as exc:
        raise PermissionError(
            "Your sign-in session could not be verified. Please sign in again."
        ) from exc

    verified_uid = decoded_token.get("uid")
    verified_email = str(decoded_token.get("email") or "").strip().lower()
    session_email = str(account.get("email") or "").strip().lower()
    if not verified_uid or verified_uid != session_uid:
        raise PermissionError("The signed-in identity could not be verified.")
    if not decoded_token.get("email_verified", False):
        raise PermissionError("Please verify your email address before accessing company data.")
    if not verified_email or verified_email != session_email:
        raise PermissionError("Your sign-in identity has changed. Please sign in again.")

    # Import locally to avoid the company_store/firestore_db import cycle.
    from seepsight import company_store

    membership = company_store.get_company_for_user(verified_uid)
    if membership.get("company_id") != company_id:
        raise PermissionError("You do not have access to this company workspace.")
    if str(membership.get("email") or "").strip().lower() != verified_email:
        raise PermissionError("Your company membership email does not match your verified account.")

    return membership


def _company_ref(company_id):
    """Return a tenant-scoped company reference after membership verification."""
    membership = verify_company_access(company_id)
    client = get_firestore_client()
    return client.collection("companies").document(membership["company_id"])


def _company_owner_ref(company_id):
    """Return a company reference only for a currently verified owner."""
    membership = verify_company_access(company_id)
    if membership.get("role") != "owner":
        raise PermissionError("Only the company owner can manage database connections.")
    return get_firestore_client().collection("companies").document(
        membership["company_id"]
    )



def _stream_query_pages(query, page_size=500):
    """Yield Firestore query snapshots in bounded pages."""
    if not isinstance(page_size, int) or page_size < 1 or page_size > 1000:
        raise ValueError("page_size must be between 1 and 1000.")
    cursor = None
    while True:
        page_query = query.limit(page_size)
        if cursor is not None:
            page_query = page_query.start_after(cursor)
        page = list(page_query.stream())
        if not page:
            break
        yield from page
        cursor = page[-1]
        if len(page) < page_size:
            break



_AUDIT_SECRET_KEY_PARTS = (
    "password", "secret", "token", "credential", "private_key",
    "api_key", "authorization", "connection_string",
)


def _safe_audit_value(value):
    """Remove credential-like fields before an audit payload is persisted."""
    if isinstance(value, dict):
        return {
            str(key): _safe_audit_value(item)
            for key, item in value.items()
            if not any(part in str(key).lower() for part in _AUDIT_SECRET_KEY_PARTS)
        }
    if isinstance(value, (list, tuple)):
        return [_safe_audit_value(item) for item in value[:50]]
    return value


def _write_company_audit_event_to_ref(company, company_id, event_type, resource_type,
                                      resource_id=None, details=None):
    """Append an audit event using an already-authorized company reference."""
    if not isinstance(event_type, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{1,79}", event_type):
        raise ValueError("event_type is invalid.")
    if not isinstance(resource_type, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,39}", resource_type):
        raise ValueError("resource_type is invalid.")
    if resource_id is not None:
        resource_id = _validate_id(resource_id, "resource_id")
    if details is None:
        details = {}
    if not isinstance(details, dict):
        raise TypeError("Audit details must be a dictionary.")

    safe_details = _normalise_workspace_value(_safe_audit_value(details))
    payload_size = len(json.dumps(safe_details, default=str).encode("utf-8"))
    if payload_size > 12_000:
        raise ValueError("Audit details exceed the safe size limit.")

    event_id = uuid.uuid4().hex
    try:
        company.collection("audit_events").document(event_id).create({
            "event_id": event_id,
            "event_type": event_type,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "details": safe_details,
            "actor_uid": (st.session_state.get("seepsight_auth") or {}).get("uid"),
            "created_at": datetime.now(timezone.utc),
        })
        return event_id
    except Exception:
        # Audit is best-effort; a successful data write must not be reported
        # as failed solely because the separate audit sink is unavailable.
        logging.getLogger(__name__).warning("Company audit event could not be persisted.")
        return None


def write_company_audit_event(company_id, event_type, resource_type,
                              resource_id=None, details=None):
    """Append a bounded company-scoped audit event without credential values."""
    # Validate caller input before treating an unavailable audit sink as
    # best-effort. Invalid event names and oversized payloads are programming
    # errors and must remain visible to callers and tests.
    if not isinstance(event_type, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{1,79}", event_type):
        raise ValueError("event_type is invalid.")
    if not isinstance(resource_type, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,39}", resource_type):
        raise ValueError("resource_type is invalid.")
    if resource_id is not None:
        resource_id = _validate_id(resource_id, "resource_id")
    if details is None:
        details = {}
    if not isinstance(details, dict):
        raise TypeError("Audit details must be a dictionary.")
    safe_details = _normalise_workspace_value(_safe_audit_value(details))
    if len(json.dumps(safe_details, default=str).encode("utf-8")) > 12_000:
        raise ValueError("Audit details exceed the safe size limit.")

    try:
        company = _company_ref(company_id)
    except Exception:
        logging.getLogger(__name__).warning("Company audit event authorization failed.")
        return None
    return _write_company_audit_event_to_ref(
        company, company_id, event_type, resource_type, resource_id, details
    )


def get_company_audit_events(company_id, limit=100):
    """Return recent audit events for the currently verified company only."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500.")
    company = _company_ref(company_id)
    query = company.collection("audit_events").order_by(
        "created_at", direction="DESCENDING"
    ).limit(limit)
    events = []
    for snapshot in query.stream():
        event = _denormalise_workspace_value(snapshot.to_dict() or {})
        event.setdefault("event_id", snapshot.id)
        events.append(event)
    return events



def create_agent_approval_request(company_id, request, workspace):
    """Create a bounded company request from the matching live company workspace."""
    if (
        not isinstance(workspace, dict)
        or workspace.get("demo_mode")
        or str(workspace.get("kind") or "").casefold() == "demo"
        or str(workspace.get("company_id") or "").strip() != str(company_id or "").strip()
    ):
        raise PermissionError("Approval requests require the matching verified company workspace.")
    if not isinstance(request, dict):
        raise TypeError("request must be a dictionary.")
    from seepsight.agent_tool_registry import get_tool_spec

    tool_name = str(request.get("tool_name") or "").strip()
    spec = get_tool_spec(tool_name)
    if not spec or not spec.get("requires_approval"):
        raise ValueError("Only registered approval-gated tools can be requested.")
    summary = str(request.get("summary") or "").strip()
    if not summary or len(summary) > 1000:
        raise ValueError("summary must contain 1 to 1000 characters.")
    objective = str(request.get("objective") or "").strip()
    if not objective or len(objective) > 1000:
        raise ValueError("objective must contain 1 to 1000 characters.")
    evidence_refs = request.get("evidence_refs") or []
    if not isinstance(evidence_refs, list) or len(evidence_refs) > 25:
        raise ValueError("evidence_refs must be a list of at most 25 items.")
    evidence_refs = [str(item).strip()[:160] for item in evidence_refs if str(item).strip()]
    company = _company_ref(company_id)
    account = st.session_state.get("seepsight_auth") or {}
    requester_uid = str(account.get("uid") or "").strip()
    if not requester_uid:
        raise PermissionError("A verified requester identity is required.")
    request_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    payload = {
        "request_id": request_id,
        "tool_name": tool_name,
        "summary": summary,
        "objective": objective,
        "evidence_refs": evidence_refs,
        "status": "pending",
        "requester_uid": requester_uid,
        "created_at": now,
        "expires_at": now.replace(microsecond=0) + timedelta(hours=24),
        "reviewer_uid": None,
        "reviewed_at": None,
        "review_note": "",
    }
    company.collection("agent_approval_requests").document(request_id).create(payload)
    _write_company_audit_event_to_ref(
        company, company_id, "agent.approval_requested", "agent_approval_request",
        request_id, {"tool_name": tool_name, "status": "pending"},
    )
    return {"request_id": request_id, "status": "pending"}



def get_company_agent_approval_request(company_id, request_id):
    """Fetch one approval record under the caller's verified company boundary."""
    request_id = _validate_id(request_id, "request_id")
    company = _company_ref(company_id)
    snapshot = company.collection("agent_approval_requests").document(request_id).get()
    if not snapshot.exists:
        return None
    item = _denormalise_workspace_value(snapshot.to_dict() or {})
    item.setdefault("request_id", snapshot.id)
    return item




def claim_agent_approval_request(company_id, request_id, tool_name):
    """Atomically consume one approved request for one execution attempt."""
    company = _company_ref(company_id)
    request_id = _validate_id(request_id, "request_id")
    tool_name = str(tool_name or "").strip()
    account = st.session_state.get("seepsight_auth") or {}
    executor_uid = str(account.get("uid") or "").strip()
    if not executor_uid:
        raise PermissionError("A verified executor identity is required.")
    from google.cloud import firestore

    reference = company.collection("agent_approval_requests").document(request_id)
    transaction = get_firestore_client().transaction()

    @firestore.transactional
    def _claim(tx):
        snapshot = reference.get(transaction=tx)
        if not snapshot.exists:
            raise LookupError("Approval request was not found.")
        current = snapshot.to_dict() or {}
        if current.get("status") != "approved":
            raise ValueError("Approval request is not approved or has already been used.")
        if current.get("tool_name") != tool_name:
            raise PermissionError("Approval does not match the requested tool.")
        expiry = current.get("expires_at")
        if not isinstance(expiry, datetime):
            raise ValueError("Approval request has no valid expiry.")
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if expiry <= now:
            tx.update(reference, {"status": "expired", "reviewed_at": now})
            return {"request_id": request_id, "status": "expired"}
        tx.update(reference, {
            "status": "executing", "executor_uid": executor_uid,
            "execution_started_at": now,
        })
        return {"request_id": request_id, "status": "executing",
                "reviewer_uid": current.get("reviewer_uid")}

    result = _claim(transaction)
    _write_company_audit_event_to_ref(
        company, company_id, "agent.approval_claimed", "agent_approval_request",
        request_id, {"tool_name": tool_name, "status": result["status"]},
    )
    return result


def finish_agent_approval_request(company_id, request_id, status, external_reference=""):
    """Close a claimed request after its handler outcome; never permits replay."""
    if status not in {"completed", "failed"}:
        raise ValueError("status must be completed or failed.")
    company = _company_ref(company_id)
    request_id = _validate_id(request_id, "request_id")
    external_reference = str(external_reference or "").strip()[:160]
    account = st.session_state.get("seepsight_auth") or {}
    executor_uid = str(account.get("uid") or "").strip()
    from google.cloud import firestore

    reference = company.collection("agent_approval_requests").document(request_id)
    transaction = get_firestore_client().transaction()

    @firestore.transactional
    def _finish(tx):
        snapshot = reference.get(transaction=tx)
        if not snapshot.exists:
            raise LookupError("Approval request was not found.")
        current = snapshot.to_dict() or {}
        if current.get("status") != "executing":
            raise ValueError("Only a claimed approval request can be completed.")
        if current.get("executor_uid") != executor_uid or not executor_uid:
            raise PermissionError("Only the verified executor can close this request.")
        now = datetime.now(timezone.utc)
        tx.update(reference, {
            "status": status, "execution_finished_at": now,
            "external_reference": external_reference or None,
        })
        return {"request_id": request_id, "status": status}

    result = _finish(transaction)
    _write_company_audit_event_to_ref(
        company, company_id, "agent.approval_execution_finished",
        "agent_approval_request", request_id,
        {"status": status, "external_reference": external_reference},
    )
    return result



def get_company_agent_approval_requests(company_id, limit=50):
    """List recent approval requests for the currently verified company."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    company = _company_ref(company_id)
    query = company.collection("agent_approval_requests").order_by(
        "created_at", direction="DESCENDING"
    ).limit(limit)
    requests = []
    for snapshot in query.stream():
        item = _denormalise_workspace_value(snapshot.to_dict() or {})
        item.setdefault("request_id", snapshot.id)
        requests.append(item)
    return requests


def review_agent_approval_request(company_id, request_id, decision, review_note=""):
    """Owner-only, one-way review of a pending request; approval never runs an action."""
    company = _company_owner_ref(company_id)
    request_id = _validate_id(request_id, "request_id")
    decision = str(decision or "").strip().lower()
    if decision not in {"approve", "reject"}:
        raise ValueError("decision must be approve or reject.")
    review_note = str(review_note or "").strip()
    if len(review_note) > 1000:
        raise ValueError("review_note must not exceed 1000 characters.")
    from google.cloud import firestore

    reference = company.collection("agent_approval_requests").document(request_id)
    transaction = get_firestore_client().transaction()

    @firestore.transactional
    def _review(tx):
        snapshot = reference.get(transaction=tx)
        if not snapshot.exists:
            raise LookupError("Approval request was not found.")
        current = snapshot.to_dict() or {}
        if current.get("status") != "pending":
            raise ValueError("Only pending approval requests can be reviewed.")
        now = datetime.now(timezone.utc)
        expiry = current.get("expires_at")
        if not isinstance(expiry, datetime):
            raise ValueError("Approval request has no valid expiry and cannot be reviewed.")
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= now:
            tx.update(reference, {"status": "expired", "reviewed_at": now})
            return {"request_id": request_id, "status": "expired"}
        account = st.session_state.get("seepsight_auth") or {}
        reviewer_uid = str(account.get("uid") or "").strip()
        if not reviewer_uid:
            raise PermissionError("A verified owner identity is required.")
        status = "approved" if decision == "approve" else "rejected"
        tx.update(reference, {
            "status": status, "reviewer_uid": reviewer_uid,
            "reviewed_at": now, "review_note": review_note,
        })
        return {"request_id": request_id, "status": status}

    result = _review(transaction)
    _write_company_audit_event_to_ref(
        company, company_id, "agent.approval_reviewed", "agent_approval_request",
        request_id, {"status": result["status"], "decision": decision},
    )
    return result



# ============================================================
# 4. COMPANY DATASET METADATA
# ============================================================

def save_company_dataset(
    company_id,
    dataset_id,
    metadata,
):
    """
    Save dataset metadata under the correct company.

    Example metadata:
    {
        "dataset_type": "purchase_orders",
        "filename": "purchase_orders.csv",
        "record_count": 250,
        "status": "validated"
    }
    """

    company = _company_ref(company_id)

    dataset_id = _validate_id(
        dataset_id,
        "dataset_id"
    )

    if not isinstance(metadata, dict):
        raise TypeError("metadata must be a dictionary.")

    document = _normalise(metadata)
    if len(json.dumps(document, default=str).encode("utf-8")) > 800_000:
        raise ValueError("Dataset metadata is too large to store safely.")

    document.update({
        "dataset_id": dataset_id,
        "updated_at": datetime.now(timezone.utc),
    })

    # Dataset metadata is the first durable write in the upload workflow.
    # Bound the retry window so a transient Firestore outage does not leave the
    # Streamlit request waiting through the SDK's much longer default retry
    # period. The deterministic dataset_id makes this merge write safe to retry.
    from google.api_core.retry import Retry

    metadata_ref = company.collection("datasets").document(dataset_id)
    try:
        metadata_ref.set(
            document,
            merge=True,
            retry=Retry(deadline=15),
            timeout=20,
        )
    except Exception:
        logging.getLogger(__name__).exception(
            "Firestore dataset metadata write failed for company-scoped dataset_id=%s",
            dataset_id,
        )
        raise

    _write_company_audit_event_to_ref(company,
        company_id, "dataset.metadata_saved", "dataset", dataset_id,
        {"dataset_type": document.get("dataset_type"), "filename": document.get("filename"),
         "status": document.get("status"), "record_count": document.get("record_count")},
    )
    return dataset_id


def get_company_datasets(company_id):
    """Retrieve all dataset metadata for a company."""

    company = _company_ref(company_id)

    query = company.collection("datasets").order_by("__name__")
    datasets = [
        {
            "id": snapshot.id,
            **_denormalise_workspace_value(snapshot.to_dict() or {}),
        }
        for snapshot in _stream_query_pages(query, page_size=200)
    ]
    write_company_audit_event(
        company_id, "dataset.listed", "dataset", None,
        {"dataset_count": len(datasets)},
    )
    return datasets



# ============================================================
# 5A. ORIGINAL UPLOAD BYTE STORAGE (FIRESTORE ONLY)
# ============================================================

_ORIGINAL_FILE_CHUNK_BYTES = 512 * 1024
_ORIGINAL_FILE_ALLOWED_EXTENSIONS = {".csv", ".tsv", ".xlsx", ".xls", ".json"}
_ORIGINAL_FILE_DEFAULT_MAX_BYTES = 50 * 1024 * 1024


def save_original_file(company_id, dataset_id, filename, data, content_type=None):
    """Persist original upload bytes as bounded, tenant-scoped Firestore chunks."""
    import hashlib
    import mimetypes
    import os
    from pathlib import PurePath

    company = _company_ref(company_id)
    dataset_id = _validate_id(dataset_id, "dataset_id")
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("A filename is required.")
    safe_name = PurePath(filename.replace("\\", "/")).name.strip()
    if safe_name in {"", ".", ".."} or len(safe_name) > 180:
        raise ValueError("The filename is invalid.")
    if PurePath(safe_name).suffix.lower() not in _ORIGINAL_FILE_ALLOWED_EXTENSIONS:
        raise ValueError("This file type is not supported.")
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("Original file data must be bytes.")
    payload = bytes(data)
    try:
        max_bytes = int(os.environ.get("SEEPSIGHT_MAX_UPLOAD_BYTES", _ORIGINAL_FILE_DEFAULT_MAX_BYTES))
    except (TypeError, ValueError):
        max_bytes = _ORIGINAL_FILE_DEFAULT_MAX_BYTES
    if max_bytes < 1 or len(payload) > max_bytes:
        raise ValueError(f"File exceeds the configured upload limit ({max_bytes} bytes).")
    if not payload:
        raise ValueError("The uploaded file is empty.")

    from google.api_core.retry import Retry

    upload_retry = Retry(deadline=15)
    dataset_ref = company.collection("datasets").document(dataset_id)
    chunks_ref = dataset_ref.collection("original_file_chunks")
    digest = hashlib.sha256(payload).hexdigest()
    mime = content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    count = (len(payload) + _ORIGINAL_FILE_CHUNK_BYTES - 1) // _ORIGINAL_FILE_CHUNK_BYTES
    dataset_ref.set({
        "original_file_status": "saving",
        "original_file_saved": False,
        "original_file": {
            "filename": safe_name, "content_type": mime,
            "size_bytes": len(payload), "sha256": digest,
            "chunk_count": count, "chunk_bytes": _ORIGINAL_FILE_CHUNK_BYTES,
        },
        "updated_at": datetime.now(timezone.utc),
    }, merge=True, retry=upload_retry, timeout=20)

    client = get_firestore_client()
    try:
        # Upload IDs are content-addressed by the caller. Rewriting the same
        # deterministic chunk IDs is idempotent, so do not recursively delete
        # the existing chunk collection before every retry. This also preserves
        # partial chunks for diagnosis and avoids an expensive delete round trip.
        for start in range(0, count, 16):
            batch = client.batch()
            for index in range(start, min(start + 16, count)):
                part = payload[index * _ORIGINAL_FILE_CHUNK_BYTES:(index + 1) * _ORIGINAL_FILE_CHUNK_BYTES]
                batch.set(chunks_ref.document(f"chunk_{index:06d}"), {
                    "chunk_index": index, "data": part, "size_bytes": len(part),
                })
            batch.commit(retry=Retry(deadline=20), timeout=25)
        dataset_ref.set({
            "original_file_status": "complete",
            "original_file_saved": True,
            "status": "original_file_saved",
            "updated_at": datetime.now(timezone.utc),
        }, merge=True, retry=upload_retry, timeout=20)
    except Exception as exc:
        # Keep any successfully written deterministic chunks. A retry can
        # safely overwrite them, and diagnostics can inspect the partial state.
        try:
            dataset_ref.set({
                "original_file_status": "failed",
                "original_file_saved": False,
                "updated_at": datetime.now(timezone.utc),
            }, merge=True, retry=Retry(deadline=5), timeout=8)
        except Exception:
            pass
        raise RuntimeError("The original file could not be saved completely to Firestore.") from exc

    _write_company_audit_event_to_ref(company,
        company_id, "dataset.original_file_saved", "dataset", dataset_id,
        {"filename": safe_name, "size_bytes": len(payload), "chunk_count": count, "sha256": digest},
    )
    return {"filename": safe_name, "size_bytes": len(payload), "sha256": digest, "chunk_count": count}


def get_original_file(company_id, dataset_id):
    """Reassemble and integrity-check a company's original upload."""
    import hashlib
    company = _company_ref(company_id)
    dataset_id = _validate_id(dataset_id, "dataset_id")
    dataset_ref = company.collection("datasets").document(dataset_id)
    snapshot = dataset_ref.get()
    if not snapshot.exists:
        raise FileNotFoundError("The requested company dataset does not exist.")
    metadata = snapshot.to_dict() or {}
    if metadata.get("original_file_status") != "complete":
        raise RuntimeError("The original file is not in a complete saved state.")
    info = metadata.get("original_file") or {}
    expected = int(info.get("chunk_count", 0))
    if expected < 1:
        raise RuntimeError("The original file metadata is incomplete.")
    query = dataset_ref.collection("original_file_chunks").order_by("chunk_index")
    chunks = list(_stream_query_pages(query, page_size=300))
    if len(chunks) != expected:
        raise RuntimeError("The original file is missing one or more stored chunks.")
    parts = []
    for index, chunk in enumerate(chunks):
        item = chunk.to_dict() or {}
        if int(item.get("chunk_index", -1)) != index or not isinstance(item.get("data"), bytes):
            raise RuntimeError("The original file chunk sequence is invalid.")
        parts.append(item["data"])
    payload = b"".join(parts)
    if len(payload) != int(info.get("size_bytes", -1)):
        raise RuntimeError("The original file size does not match its stored metadata.")
    if hashlib.sha256(payload).hexdigest() != info.get("sha256"):
        raise RuntimeError("The original file integrity check failed.")
    write_company_audit_event(
        company_id, "dataset.original_file_downloaded", "dataset", dataset_id,
        {"size_bytes": len(payload), "sha256": info.get("sha256")},
    )
    return {"filename": info.get("filename"), "content_type": info.get("content_type"), "data": payload}


# ============================================================
# 5. PROCUREMENT RECORD STORAGE
# ============================================================

def save_dataset_records(company_id, dataset_id, records, collection_name="records"):
    """Persist procurement rows as bounded compressed chunks to reduce Firestore writes.

    New uploads use one document per byte-bounded chunk, not one document per
    row. Existing row-per-document datasets remain readable during migration.
    """
    from google.cloud.firestore_v1 import SERVER_TIMESTAMP
    from google.api_core.retry import Retry

    upload_retry = Retry(deadline=15)

    company = _company_ref(company_id)
    dataset_id = _validate_id(dataset_id, "dataset_id")
    if collection_name not in {"records", "source_records"}:
        raise ValueError("collection_name must be 'records' or 'source_records'.")
    if not isinstance(records, (list, tuple)):
        raise TypeError("records must be a list of dictionaries.")
    if len(records) > 250_000:
        raise ValueError("A dataset upload cannot exceed 250,000 records.")

    # Keep the uncompressed JSON chunk below 450 KiB. This leaves ample room
    # beneath Firestore's 1 MiB document limit even for poorly compressible data.
    max_chunk_bytes = 450 * 1024
    prepared_chunks = []
    current_rows = []
    current_size = 2
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise TypeError("Each procurement record must be a dictionary.")
        cleaned = _normalise(record)
        cleaned["_record_number"] = index
        encoded = json.dumps(cleaned, default=str, separators=(",", ":")).encode("utf-8")
        if len(encoded) > max_chunk_bytes:
            raise ValueError(f"Procurement record {index + 1} is too large to store safely.")
        # Account for commas and the enclosing JSON array.
        if current_rows and current_size + len(encoded) + 1 > max_chunk_bytes:
            raw = json.dumps(current_rows, default=str, separators=(",", ":")).encode("utf-8")
            prepared_chunks.append((len(prepared_chunks), len(current_rows), current_rows[0]["_record_number"], current_rows[-1]["_record_number"], zlib.compress(raw, 6)))
            current_rows = []
            current_size = 2
        current_rows.append(cleaned)
        current_size += len(encoded) + (1 if len(current_rows) > 1 else 0)
    if current_rows:
        raw = json.dumps(current_rows, default=str, separators=(",", ":")).encode("utf-8")
        prepared_chunks.append((len(prepared_chunks), len(current_rows), current_rows[0]["_record_number"], current_rows[-1]["_record_number"], zlib.compress(raw, 6)))

    dataset_ref = company.collection("datasets").document(dataset_id)
    client = get_firestore_client()
    status_key = f"{collection_name}_status"
    saved_key = f"{collection_name}_saved"
    expected_key = f"{collection_name}_expected_count"
    count_key = "record_count" if collection_name == "records" else "source_record_count"
    format_key = f"{collection_name}_storage_format"
    chunks_ref = dataset_ref.collection(f"{collection_name}_chunks")
    try:
        dataset_ref.set({
            status_key: "saving",
            saved_key: False,
            expected_key: len(records),
            "updated_at": datetime.now(timezone.utc),
        }, merge=True, retry=upload_retry, timeout=20)

        max_batch_bytes = 8 * 1024 * 1024
        batch = client.batch()
        batch_bytes = 0
        batch_operations = 0
        for chunk_index, row_count, first_row, last_row, payload in prepared_chunks:
            # Keep each Firestore commit comfortably below its 10 MiB request
            # ceiling, including document and protocol overhead.
            payload_size = len(payload)
            if batch_operations and (
                batch_operations >= 400
                or batch_bytes + payload_size > max_batch_bytes
            ):
                batch.commit(retry=Retry(deadline=20), timeout=25)
                batch = client.batch()
                batch_bytes = 0
                batch_operations = 0

            batch.set(chunks_ref.document(f"chunk_{chunk_index:08d}"), {
                "chunk_index": chunk_index,
                "record_count": row_count,
                "first_record_number": first_row,
                "last_record_number": last_row,
                "payload_zlib_json": payload,
                "format_version": 1,
                "saved_at": SERVER_TIMESTAMP,
            })
            batch_bytes += payload_size
            batch_operations += 1

        if batch_operations:
            batch.commit(retry=Retry(deadline=20), timeout=25)

        # Delete obsolete chunks only after every replacement chunk is durable.
        stale_batch = client.batch()
        stale_count = 0
        for snapshot in _stream_query_pages(
            chunks_ref.order_by("chunk_index"), page_size=400
        ):
            if int((snapshot.to_dict() or {}).get("chunk_index", -1)) >= len(prepared_chunks):
                stale_batch.delete(snapshot.reference)
                stale_count += 1
                if stale_count % 400 == 0:
                    stale_batch.commit(retry=upload_retry, timeout=20)
                    stale_batch = client.batch()
        if stale_count % 400:
            stale_batch.commit(retry=upload_retry, timeout=20)

        dataset_ref.set({
            count_key: len(records),
            saved_key: True,
            status_key: "complete",
            format_key: "zlib-json-v1",
            "updated_at": datetime.now(timezone.utc),
        }, merge=True, retry=upload_retry, timeout=20)
    except Exception as exc:
        try:
            dataset_ref.set({
                saved_key: False,
                status_key: "failed",
                "updated_at": datetime.now(timezone.utc),
            }, merge=True, retry=Retry(deadline=5), timeout=8)
        except Exception:
            pass
        raise RuntimeError("Validated procurement records could not be saved completely.") from exc

    _write_company_audit_event_to_ref(company,
        company_id, f"dataset.{collection_name}_saved", "dataset", dataset_id,
        {count_key: len(records), "chunk_count": len(prepared_chunks), status_key: "complete"},
    )
    return len(records)


def get_dataset_records(company_id, dataset_id, collection_name="records"):
    """Retrieve source or normalized records from chunked or legacy storage."""
    company = _company_ref(company_id)
    dataset_id = _validate_id(dataset_id, "dataset_id")
    if collection_name not in {"records", "source_records"}:
        raise ValueError("collection_name must be 'records' or 'source_records'.")
    dataset_ref = company.collection("datasets").document(dataset_id)
    metadata = dataset_ref.get()
    status_key = f"{collection_name}_status"
    if not metadata.exists:
        raise FileNotFoundError("The requested company dataset does not exist.")
    metadata_data = metadata.to_dict() or {}
    state = metadata_data.get(status_key)
    if metadata_data.get("deletion_status") in {"deleting", "failed"}:
        raise RuntimeError("This dataset is being deleted and is not available.")
    if state in {"saving", "failed"}:
        raise RuntimeError("This dataset's records are not in a complete saved state.")

    records = []
    format_key = f"{collection_name}_storage_format"
    if metadata_data.get(format_key) == "zlib-json-v1":
        chunks_ref = dataset_ref.collection(f"{collection_name}_chunks")
        for snapshot in _stream_query_pages(
            chunks_ref.order_by("chunk_index"), page_size=200
        ):
            chunk = snapshot.to_dict() or {}
            try:
                payload = zlib.decompress(chunk["payload_zlib_json"])
                decoded = json.loads(payload.decode("utf-8"))
            except Exception as exc:
                raise RuntimeError("A saved procurement data chunk could not be read or verified.") from exc
            if not isinstance(decoded, list):
                raise RuntimeError("A saved procurement data chunk has an invalid structure.")
            for item in decoded:
                restored = _denormalise_workspace_value(item)
                records.append({
                    key: value for key, value in restored.items()
                    if key != "_record_number"
                })
    else:
        # Backward compatibility for datasets saved before chunked storage.
        query = dataset_ref.collection(collection_name).order_by("_record_number")
        for snapshot in _stream_query_pages(query, page_size=500):
            item = _denormalise_workspace_value(snapshot.to_dict() or {})
            records.append({
                key: value for key, value in item.items()
                if not key.startswith("_")
            })

    expected_count = int(metadata_data.get(
        "source_record_count" if collection_name == "source_records" else "record_count", 0
    ) or 0)
    if len(records) != expected_count:
        raise RuntimeError(
            f"Saved {collection_name} count mismatch: expected {expected_count}, retrieved {len(records)}."
        )
    write_company_audit_event(
        company_id, f"dataset.{collection_name}_read", "dataset", dataset_id,
        {"record_count": len(records), "collection": collection_name},
    )
    return records

def delete_company_dataset(company_id, dataset_id):
    """Delete a company dataset and its Firestore subcollections, including original-file chunks."""
    company = _company_ref(company_id)
    dataset_id = _validate_id(dataset_id, "dataset_id")
    dataset_ref = company.collection("datasets").document(dataset_id)
    snapshot = dataset_ref.get()
    if not snapshot.exists:
        return False

    metadata = snapshot.to_dict() or {}
    dataset_ref.set({
        "deletion_status": "deleting",
        "updated_at": datetime.now(timezone.utc),
    }, merge=True)

    original_file_saved = metadata.get("original_file_status") == "complete"
    try:
        get_firestore_client().recursive_delete(dataset_ref)
    except Exception as exc:
        try:
            dataset_ref.set({
                "deletion_status": "failed",
                "updated_at": datetime.now(timezone.utc),
            }, merge=True)
        except Exception:
            pass
        raise RuntimeError("The dataset could not be fully deleted. Retry the deletion or contact support.") from exc

    write_company_audit_event(
        company_id, "dataset.deleted", "dataset", dataset_id,
        {"original_file_deleted": bool(original_file_saved)},
    )
    return True


# ============================================================
# 6. DATASET MAPPING STORAGE
# ============================================================


# ============================================================
# 6A. COMPANY HISTORICAL PRICE RECORDS
# ============================================================


def save_company_goal(company_id, goal, goal_id=None):
    """Create or update a validated goal under the authenticated company."""
    from decimal import Decimal, InvalidOperation

    company = _company_ref(company_id)
    if not isinstance(goal, dict):
        raise TypeError("A goal must be a dictionary.")
    name = str(goal.get("name") or "").strip()
    metric = str(goal.get("metric") or "").strip()
    if not name or len(name) > 180:
        raise ValueError("Goal name is required and must be 180 characters or fewer.")
    if metric not in {
        "total_spend", "on_time_delivery_rate", "short_delivery_rate",
        "supplier_price_variance_orders", "latest_recorded_unit_price",
        "payment_discrepancies", "items_at_reorder_point",
    }:
        raise ValueError("The selected goal metric is not supported.")

    values = {}
    for field in ("baseline", "target"):
        try:
            number = Decimal(str(goal.get(field)))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(f"{field} must be a valid non-negative number.")
        if not number.is_finite() or number < 0:
            raise ValueError(f"{field} must be a valid non-negative number.")
        values[field] = format(number, "f")
    direction = "lower" if metric in {
        "total_spend", "short_delivery_rate", "supplier_price_variance_orders",
        "latest_recorded_unit_price", "payment_discrepancies", "items_at_reorder_point"
    } else "higher"
    if direction == "lower" and Decimal(values["target"]) >= Decimal(values["baseline"]):
        raise ValueError("For this metric, the target must be lower than the baseline.")
    if direction == "higher" and Decimal(values["target"]) <= Decimal(values["baseline"]):
        raise ValueError("For this metric, the target must be higher than the baseline.")

    scope = {}
    if metric == "latest_recorded_unit_price":
        for field, maximum in (("item", 180), ("unit", 40), ("currency", 3)):
            value = str(goal.get(field) or "").strip()
            if not value or len(value) > maximum:
                raise ValueError(f"{field} is required and must not exceed {maximum} characters.")
            scope[field] = value
        scope["currency"] = scope["currency"].upper()
        if not re.fullmatch(r"[A-Z]{3}", scope["currency"]):
            raise ValueError("currency must be a three-letter currency code.")
        source_type = str(goal.get("source_type") or "").strip().lower()
        if source_type not in {"manual", "purchase_order", "supplier_quote", "market_reference"}:
            raise ValueError("source_type is not supported for a price goal.")
        scope["source_type"] = source_type

    if goal_id is not None:
        goal_id = _validate_id(goal_id, "goal_id")
    goals_collection = company.collection("goals")
    goal_ref = goals_collection.document(goal_id) if goal_id else goals_collection.document()
    document = {
        "goal_id": goal_ref.id,
        "name": name,
        "metric": metric,
        "baseline": values["baseline"],
        "target": values["target"],
        "status": "active",
        **scope,
        "updated_at": datetime.now(timezone.utc),
    }
    if not goal_id:
        document["created_at"] = datetime.now(timezone.utc)
    goal_ref.set(document, merge=True)
    _write_company_audit_event_to_ref(
        company, company_id, "goals.saved", "goal", goal_ref.id,
        {"metric": metric, "status": "active"},
    )
    return goal_ref.id


def get_company_goals(company_id, limit=200):
    """List active company goals without crossing tenant boundaries."""
    company = _company_ref(company_id)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500.")
    snapshots = list(company.collection("goals").limit(limit).stream())
    goals = []
    for snapshot in snapshots:
        record = _denormalise_workspace_value(snapshot.to_dict() or {})
        record.setdefault("goal_id", snapshot.id)
        if record.get("status", "active") == "active":
            goals.append(record)
    write_company_audit_event(
        company_id, "goals.listed", "goal", None, {"goal_count": len(goals)}
    )
    return goals



def save_company_price_record(company_id, record):
    """Save one evidence-backed historical price under the verified company."""
    from decimal import Decimal, InvalidOperation
    import math

    company = _company_ref(company_id)
    if not isinstance(record, dict):
        raise TypeError("A price record must be a dictionary.")

    def required_text(field, max_length):
        value = str(record.get(field) or "").strip()
        if not value:
            raise ValueError(f"{field} is required for a historical price record.")
        if len(value) > max_length:
            raise ValueError(f"{field} exceeds the allowed length.")
        return value

    item = required_text("item", 180)
    unit = required_text("unit", 40)
    currency = required_text("currency", 3).upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be a three-letter currency code.")

    try:
        price = Decimal(str(record.get("price")))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("price must be a valid positive number.")
    if not price.is_finite() or price <= 0:
        raise ValueError("price must be a valid positive number.")

    observed_on = record.get("observed_on")
    if isinstance(observed_on, str):
        try:
            observed_on = datetime.fromisoformat(observed_on.strip()).date()
        except ValueError as exc:
            raise ValueError("observed_on must be an ISO date (YYYY-MM-DD).") from exc
    if isinstance(observed_on, datetime):
        observed_on = observed_on.date()
    if not isinstance(observed_on, date):
        raise ValueError("observed_on must be a date or ISO date string.")

    supplier = str(record.get("supplier") or "").strip()
    market = str(record.get("market") or "").strip()
    source_type = str(record.get("source_type") or "manual").strip().lower()
    if source_type not in {"manual", "purchase_order", "supplier_quote", "market_reference"}:
        raise ValueError("source_type is not supported.")
    source_dataset_id = str(record.get("source_dataset_id") or "").strip()
    source_reference = str(record.get("source_reference") or "").strip()
    if len(supplier) > 180 or len(market) > 180 or len(source_reference) > 300:
        raise ValueError("A historical price text field exceeds the allowed length.")

    idempotency_key = str(record.get("idempotency_key") or "").strip()
    if idempotency_key:
        if len(idempotency_key) > 256:
            raise ValueError("idempotency_key is too long.")
        document_id = "po_" + hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        price_ref = company.collection("price_history").document(document_id)
        existing = price_ref.get()
        if getattr(existing, "exists", False):
            return price_ref.id
    else:
        price_ref = company.collection("price_history").document()
    document = {
        "price_record_id": price_ref.id,
        "item": item,
        "item_key": item.casefold(),
        "unit": unit,
        "price": format(price, "f"),
        "currency": currency,
        "observed_on": datetime.combine(observed_on, datetime.min.time(), tzinfo=timezone.utc),
        "supplier": supplier or None,
        "market": market or None,
        "source_type": source_type,
        "source_dataset_id": source_dataset_id or None,
        "source_reference": source_reference or None,
        "created_at": datetime.now(timezone.utc),
    }
    if idempotency_key:
        price_ref.set(document)
    else:
        price_ref.create(document)
    _write_company_audit_event_to_ref(
        company, company_id, "price_history.record_saved", "price_record",
        price_ref.id,
        {"currency": currency, "unit": unit, "source_type": source_type},
    )
    return price_ref.id



def save_company_price_records(company_id, records):
    """Batch-save deterministic imported price observations for one company."""
    company = _company_ref(company_id)
    if not isinstance(records, (list, tuple)):
        raise TypeError("Price records must be supplied as a list or tuple.")
    if len(records) > 10000:
        raise ValueError("A single price-history import cannot exceed 10,000 records.")

    prepared = []
    for record in records:
        if not isinstance(record, dict):
            raise TypeError("Every price record must be a dictionary.")
        item = str(record.get("item") or "").strip()
        unit = str(record.get("unit") or "").strip()
        currency = str(record.get("currency") or "").strip().upper()
        if not item or len(item) > 180 or not unit or len(unit) > 40:
            raise ValueError("Imported price records require a valid item and unit.")
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("currency must be a three-letter currency code.")
        try:
            price = Decimal(str(record.get("price")))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("price must be a valid positive number.") from exc
        if not price.is_finite() or price <= 0:
            raise ValueError("price must be a valid positive number.")
        observed_on = record.get("observed_on")
        if isinstance(observed_on, str):
            try:
                observed_on = datetime.fromisoformat(observed_on.strip()).date()
            except ValueError as exc:
                raise ValueError("observed_on must be an ISO date (YYYY-MM-DD).") from exc
        if isinstance(observed_on, datetime):
            observed_on = observed_on.date()
        if not isinstance(observed_on, date):
            raise ValueError("observed_on must be a date or ISO date string.")
        source_type = str(record.get("source_type") or "purchase_order").strip().lower()
        if source_type != "purchase_order":
            raise ValueError("Batch import accepts purchase-order price records only.")
        key = str(record.get("idempotency_key") or "").strip()
        if not key or len(key) > 256:
            raise ValueError("A valid idempotency_key is required for batch import.")
        supplier = str(record.get("supplier") or "").strip()
        source_reference = str(record.get("source_reference") or "").strip()
        if len(supplier) > 180 or len(source_reference) > 300:
            raise ValueError("A price-history text field exceeds the allowed length.")
        document_id = "po_" + hashlib.sha256(key.encode("utf-8")).hexdigest()
        price_ref = company.collection("price_history").document(document_id)
        document = {
            "price_record_id": document_id,
            "item": item,
            "item_key": item.casefold(),
            "unit": unit,
            "price": format(price, "f"),
            "currency": currency,
            "observed_on": datetime.combine(observed_on, datetime.min.time(), tzinfo=timezone.utc),
            "supplier": supplier or None,
            "market": None,
            "source_type": source_type,
            "source_dataset_id": str(record.get("source_dataset_id") or "").strip() or None,
            "source_reference": source_reference or None,
            "created_at": datetime.now(timezone.utc),
        }
        prepared.append((price_ref, document))

    if not prepared:
        return 0
    client = get_firestore_client()
    for start in range(0, len(prepared), 400):
        batch = client.batch()
        for price_ref, document in prepared[start:start + 400]:
            batch.set(price_ref, document)
        batch.commit()
    _write_company_audit_event_to_ref(
        company, company_id, "price_history.purchase_orders_imported",
        "price_record", None, {"record_count": len(prepared)},
    )
    return len(prepared)


def get_company_price_history(company_id, item=None, currency=None, unit=None, limit=500, include_metadata=False, source_type=None):
    """Return bounded historical prices for one verified company and compatible context."""
    company = _company_ref(company_id)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 2000:
        raise ValueError("limit must be between 1 and 2000.")

    query = company.collection("price_history").order_by(
        "observed_on", direction="DESCENDING"
    )

    # Apply optional filters after reading the company-scoped ordered stream.
    # This avoids requiring a Firestore composite index for every filter
    # combination and ensures the requested result limit applies after filtering.
    if not isinstance(include_metadata, bool):
        raise TypeError("include_metadata must be a boolean.")

    records = []
    truncated = False
    item_key = str(item).strip().casefold() if item else None
    currency_key = str(currency).strip().upper() if currency else None
    unit_key = str(unit).strip() if unit else None
    source_key = str(source_type).strip().lower() if source_type else None
    for snapshot in _stream_query_pages(query, page_size=500):
        value = _denormalise_workspace_value(snapshot.to_dict() or {})
        value.setdefault("price_record_id", snapshot.id)
        if item_key and str(value.get("item_key") or str(value.get("item") or "").casefold()) != item_key:
            continue
        if currency_key and str(value.get("currency") or "").upper() != currency_key:
            continue
        if unit_key and str(value.get("unit") or "").strip() != unit_key:
            continue
        if source_key and str(value.get("source_type") or "").strip().lower() != source_key:
            continue
        if len(records) >= limit:
            # Read one additional matching record to distinguish a complete
            # result from a result truncated at the caller's requested limit.
            truncated = True
            break
        records.append(value)
    write_company_audit_event(
        company_id, "price_history.listed", "price_record", None,
        {"record_count": len(records), "truncated": truncated,
         "currency_filter": bool(currency), "unit_filter": bool(unit),
         "item_filter": bool(item), "source_type_filter": bool(source_type)},
    )
    if include_metadata:
        return {
            "records": records,
            "returned_count": len(records),
            "truncated": truncated,
        }
    return records


def save_company_mapping(
    company_id,
    dataset_id,
    mapping,
):
    """
    Save the confirmed column mapping for a company dataset.
    """

    company = _company_ref(company_id)

    dataset_id = _validate_id(
        dataset_id,
        "dataset_id"
    )

    if not isinstance(mapping, dict):
        raise TypeError(
            "mapping must be a dictionary."
        )

    mapping_ref = (
        company.collection("datasets")
        .document(dataset_id)
        .collection("configuration")
        .document("mapping")
    )

    cleaned_mapping = _normalise_workspace_value(mapping)
    if len(json.dumps(cleaned_mapping, default=str).encode("utf-8")) > 800_000:
        raise ValueError("Dataset mapping is too large to store safely.")
    from google.api_core.retry import Retry

    mapping_ref.set({
        "mapping": cleaned_mapping,
        "updated_at": datetime.now(timezone.utc),
    }, retry=Retry(deadline=15), timeout=20)
    _write_company_audit_event_to_ref(company,
        company_id, "dataset.mapping_saved", "dataset", dataset_id,
        {"mapped_field_count": len(mapping)},
    )
    return True


def get_company_mapping(company_id, dataset_id):
    """Retrieve a saved dataset column mapping."""

    company = _company_ref(company_id)

    dataset_id = _validate_id(
        dataset_id,
        "dataset_id"
    )

    snapshot = (
        company.collection("datasets")
        .document(dataset_id)
        .collection("configuration")
        .document("mapping")
        .get()
    )

    if not snapshot.exists:
        return None

    mapping = _denormalise_workspace_value((snapshot.to_dict() or {}).get("mapping"))
    write_company_audit_event(
        company_id, "dataset.mapping_read", "dataset", dataset_id,
        {"mapped_field_count": len(mapping or {})},
    )
    return mapping


# ============================================================
# 7. COMPANY DATABASE CONNECTION PROFILES
# ============================================================

def save_company_connection_profile(company_id, connection_id, profile):
    """Store connection metadata and a Secret Manager reference, never credentials."""
    from seepsight.secrets_manager import validate_secret_reference

    company = _company_owner_ref(company_id)
    connection_id = _validate_id(connection_id, "connection_id")
    if not isinstance(profile, dict):
        raise TypeError("profile must be a dictionary.")

    allowed = {
        "name", "provider", "secret_reference", "database",
        "schema", "description", "max_rows", "timeout_seconds",
    }
    if set(profile) - allowed:
        raise ValueError("Connection profiles may contain metadata and a secret reference only.")
    name = profile.get("name")
    provider = str(profile.get("provider") or "").strip().lower()
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise ValueError("A connection profile name of 1 to 120 characters is required.")
    if provider not in {"postgres", "mysql", "sqlserver", "bigquery"}:
        raise ValueError("Unsupported database provider.")
    secret_reference = validate_secret_reference(profile.get("secret_reference"))
    database = profile.get("database", "")
    schema = profile.get("schema", "")
    description = profile.get("description", "")
    if any(not isinstance(value, str) or len(value) > limit for value, limit in (
        (database, 128), (schema, 128), (description, 300)
    )):
        raise ValueError("Connection profile metadata exceeds the allowed length.")
    max_rows = profile.get("max_rows", 500)
    timeout_seconds = profile.get("timeout_seconds", 15)
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or not 1 <= max_rows <= 1000:
        raise ValueError("max_rows must be between 1 and 1000.")
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 1 <= timeout_seconds <= 60:
        raise ValueError("timeout_seconds must be between 1 and 60.")

    payload = {
        "connection_id": connection_id,
        "name": name.strip(),
        "provider": provider,
        "secret_reference": secret_reference,
        "database": database,
        "schema": schema,
        "description": description,
        "max_rows": max_rows,
        "timeout_seconds": timeout_seconds,
        "status": "active",
        "updated_at": datetime.now(timezone.utc),
    }
    ref = company.collection("connections").document(connection_id)
    ref.set(_normalise_workspace_value(payload), merge=True)
    write_company_audit_event(
        company_id, "connection.profile_saved", "connection", connection_id,
        {"provider": provider, "name": name.strip()},
    )
    return connection_id


def set_company_connection_profile_status(company_id, connection_id, status):
    """Enable or disable one company-owned connection profile."""
    if status not in {"active", "inactive"}:
        raise ValueError("Connection status must be active or inactive.")
    company = _company_owner_ref(company_id)
    connection_id = _validate_id(connection_id, "connection_id")
    ref = company.collection("connections").document(connection_id)
    snapshot = ref.get()
    if not snapshot.exists:
        raise FileNotFoundError("The requested company connection does not exist.")
    ref.set({
        "status": status,
        "updated_at": datetime.now(timezone.utc),
    }, merge=True)
    write_company_audit_event(
        company_id, "connection.profile_status_changed", "connection",
        connection_id, {"status": status},
    )
    return True


def get_company_connection_profile(company_id, connection_id):
    """Load one authorized connection profile and its secret reference only."""
    company = _company_owner_ref(company_id)
    connection_id = _validate_id(connection_id, "connection_id")
    snapshot = company.collection("connections").document(connection_id).get()
    if not snapshot.exists:
        return None
    profile = _denormalise_workspace_value(snapshot.to_dict() or {})
    write_company_audit_event(
        company_id, "connection.profile_read", "connection", connection_id,
        {"provider": profile.get("provider")},
    )
    return profile


def get_company_connection_profiles(company_id):
    """List connection profiles without fetching or exposing secret payloads."""
    company = _company_owner_ref(company_id)
    query = company.collection("connections").order_by("__name__")
    profiles = [
        _denormalise_workspace_value(snapshot.to_dict() or {})
        for snapshot in _stream_query_pages(query, page_size=100)
    ]
    write_company_audit_event(
        company_id, "connection.profiles_listed", "connection", None,
        {"profile_count": len(profiles)},
    )
    return profiles


# ============================================================
# 7. ANALYSIS RESULT STORAGE
# ============================================================

def save_analysis_results(
    company_id,
    analysis_id,
    summary,
    findings=None,
):
    """
    Save an analysis summary and individual findings.

    The summary should contain compact metadata.
    Individual findings are stored separately to avoid
    exceeding Firestore's per-document size limit.
    """

    company = _company_ref(company_id)

    analysis_id = _validate_id(
        analysis_id,
        "analysis_id"
    )

    if not isinstance(summary, dict):
        raise TypeError(
            "summary must be a dictionary."
        )

    if findings is None:
        findings = []

    if not isinstance(findings, (list, tuple)):
        raise TypeError(
            "findings must be a list."
        )

    analysis_ref = (
        company.collection("analyses")
        .document(analysis_id)
    )
    cleaned_summary = _normalise_workspace_value(summary)
    if len(json.dumps(cleaned_summary, default=str).encode("utf-8")) > 800_000:
        raise ValueError("Analysis summary is too large to store safely.")

    if len(findings) > 250_000:
        raise ValueError("An analysis cannot contain more than 250,000 findings.")
    prepared_findings = []
    for finding in findings:
        if not isinstance(finding, dict):
            raise TypeError("Each finding must be a dictionary.")
        cleaned = _normalise_workspace_value(finding)
        if len(json.dumps(cleaned, default=str).encode("utf-8")) > 800_000:
            raise ValueError("An analysis finding is too large to store safely.")
        prepared_findings.append(cleaned)

    analysis_ref.set({
        **cleaned_summary,
        "analysis_id": analysis_id,
        "finding_count": len(prepared_findings),
        "results_status": "saving",
        "updated_at": datetime.now(timezone.utc),
    }, merge=True)

    client = get_firestore_client()
    try:
        for start in range(0, len(prepared_findings), 400):
            batch = client.batch()
            for index, finding in enumerate(
                prepared_findings[start:start + 400], start=start
            ):
                finding_id = f"finding_{index:012d}"
                finding_ref = analysis_ref.collection("findings").document(finding_id)
                batch.set(finding_ref, {
                    **finding,
                    "_finding_number": index,
                })
            batch.commit()

        existing_findings = analysis_ref.collection("findings").order_by("_finding_number")
        stale_batch = client.batch()
        stale_count = 0
        for snapshot in _stream_query_pages(existing_findings, page_size=400):
            if int((snapshot.to_dict() or {}).get("_finding_number", -1)) >= len(prepared_findings):
                stale_batch.delete(snapshot.reference)
                stale_count += 1
                if stale_count % 400 == 0:
                    stale_batch.commit()
                    stale_batch = client.batch()
        if stale_count % 400:
            stale_batch.commit()

        analysis_ref.set({
            "results_status": "complete",
            "updated_at": datetime.now(timezone.utc),
        }, merge=True)
    except Exception as exc:
        try:
            analysis_ref.set({
                "results_status": "failed",
                "updated_at": datetime.now(timezone.utc),
            }, merge=True)
        except Exception:
            pass
        raise RuntimeError("Analysis findings could not be saved completely.") from exc

    write_company_audit_event(
        company_id, "analysis.results_saved", "analysis", analysis_id,
        {"finding_count": len(prepared_findings)},
    )
    return analysis_id


def get_analysis_results(company_id, analysis_id):
    """Retrieve an analysis summary and its findings."""

    company = _company_ref(company_id)

    analysis_id = _validate_id(
        analysis_id,
        "analysis_id"
    )

    analysis_ref = (
        company.collection("analyses")
        .document(analysis_id)
    )

    snapshot = analysis_ref.get()

    if not snapshot.exists:
        return None

    summary = _denormalise_workspace_value(snapshot.to_dict() or {})
    if summary.get("results_status") in {"saving", "failed"}:
        return None

    findings = (
        analysis_ref.collection("findings")
        .order_by("_finding_number")
    )

    summary["findings"] = [
        {
            key: value
            for key, value in _denormalise_workspace_value(finding.to_dict() or {}).items()
            if not key.startswith("_")
        }
        for finding in _stream_query_pages(findings, page_size=500)
    ]
    write_company_audit_event(
        company_id, "analysis.results_read", "analysis", analysis_id,
        {"finding_count": len(summary["findings"])},
    )
    return summary


# ============================================================
# 8. HEALTH CHECK
# ============================================================

def get_firestore_status():
    """
    Return a safe connection status for the application.

    Does not expose credentials or private configuration.
    """

    try:
        client = get_firestore_client()

        # A read-only collection listing checks access to Firestore.
        list(client.collection("_system").limit(1).stream())

        return {
            "connected": True,
            "message": "Firestore is accessible.",
        }

    except Exception:
        return {
            "connected": False,
            "message": (
                "Firestore is unavailable. "
                "Check server credentials, project settings "
                "and database permissions."
            ),
        }


# ============================================================
# 9. DURABLE ANALYSIS WORKSPACES
# ============================================================

def save_analysis_workspace(company_id, analysis_id, summary, tables, dataset_group_id=None):
    """Persist a new workspace revision, then atomically make it active.

    Existing completed revisions remain readable if a replacement write fails.
    """
    company = _company_ref(company_id)
    analysis_id = _validate_id(analysis_id, "analysis_id")
    if not isinstance(summary, dict) or not isinstance(tables, dict):
        raise TypeError("summary and tables must be dictionaries.")

    # Validate and normalise the complete payload before changing Firestore.
    cleaned_summary = _normalise_workspace_value(summary)
    if dataset_group_id is not None:
        cleaned_summary['dataset_group_id'] = _validate_id(dataset_group_id, 'dataset_group_id')
    if len(json.dumps(cleaned_summary, default=str).encode("utf-8")) > 800_000:
        raise ValueError("Analysis workspace summary is too large to store safely.")
    prepared = {}
    total_rows = 0
    for table_name, records in tables.items():
        if (
            not isinstance(table_name, str)
            or not table_name.replace("_", "").isalnum()
            or len(table_name.encode("utf-8")) > 128
        ):
            raise ValueError("Invalid analysis table name.")
        if records is None:
            records = []
        if not isinstance(records, (list, tuple)):
            raise TypeError("Each analysis table must be a list of records.")
        total_rows += len(records)
        if total_rows > 250_000:
            raise ValueError("An analysis workspace cannot exceed 250,000 total rows.")
        cleaned_rows = []
        for record in records:
            if not isinstance(record, dict):
                raise TypeError("Each analysis row must be a dictionary.")
            cleaned = _normalise_workspace_value(record)
            size = len(__import__("json").dumps(cleaned, default=str).encode("utf-8"))
            if size > 450 * 1024:
                raise ValueError(
                    f"An analysis row in '{table_name}' is too large to store safely."
                )
            cleaned_rows.append(cleaned)
        prepared[table_name] = cleaned_rows

    analysis_ref = company.collection("analyses").document(analysis_id)
    revision_id = uuid.uuid4().hex
    revision_ref = analysis_ref.collection("revisions").document(revision_id)
    from google.api_core.retry import Retry

    workspace_retry = Retry(deadline=15)
    workspace_timeout = 20
    revision_ref.set({
        "workspace_status": "saving",
        "created_at": datetime.now(timezone.utc),
    }, retry=workspace_retry, timeout=workspace_timeout)

    client = get_firestore_client()
    table_counts = {}
    max_chunk_bytes = 450 * 1024
    # Persist a small progress marker before each remote write group. If Firestore
    # exhausts its retry window, the incomplete revision tells support exactly
    # which table and chunk batch was being saved; the active pointer is untouched.
    revision_ref.set({
        "save_stage": "preparing_table_chunks",
        "table_progress": {},
        "updated_at": datetime.now(timezone.utc),
    }, merge=True, retry=workspace_retry, timeout=workspace_timeout)
    for table_name, records in prepared.items():
        table_ref = revision_ref.collection("tables").document(table_name)
        chunks_ref = table_ref.collection("chunks")
        chunks = []
        current_rows = []
        current_size = 2
        for row_index, cleaned in enumerate(records):
            encoded = json.dumps(cleaned, default=str, separators=(",", ":")).encode("utf-8")
            if len(encoded) > max_chunk_bytes:
                raise ValueError(
                    f"An analysis row in '{table_name}' is too large to store safely."
                )
            if current_rows and current_size + len(encoded) + 1 > max_chunk_bytes:
                raw = json.dumps(current_rows, default=str, separators=(",", ":")).encode("utf-8")
                chunks.append((zlib.compress(raw, 6), len(current_rows)))
                current_rows = []
                current_size = 2
            current_rows.append(cleaned)
            current_size += len(encoded) + (1 if len(current_rows) > 1 else 0)
        if current_rows:
            raw = json.dumps(current_rows, default=str, separators=(",", ":")).encode("utf-8")
            chunks.append((zlib.compress(raw, 6), len(current_rows)))

        for offset in range(0, len(chunks), 40):
            batch = client.batch()
            batch_end = min(offset + 40, len(chunks))
            revision_ref.set({
                "save_stage": "writing_table_chunks",
                "current_table": table_name,
                "current_chunk_batch": [offset, batch_end],
                "updated_at": datetime.now(timezone.utc),
            }, merge=True, retry=workspace_retry, timeout=workspace_timeout)
            for chunk_index, (payload, row_count) in enumerate(chunks[offset:batch_end], start=offset):
                batch.set(chunks_ref.document(f"chunk_{chunk_index:08d}"), {
                    "chunk_index": chunk_index,
                    "row_count": row_count,
                    "payload_zlib_json": payload,
                    "format_version": 1,
                })
            batch.commit(retry=workspace_retry, timeout=workspace_timeout)
            revision_ref.set({
                "table_progress": {table_name: batch_end},
                "updated_at": datetime.now(timezone.utc),
            }, merge=True, retry=workspace_retry, timeout=workspace_timeout)

        table_ref.set({
            "storage_format": "zlib-json-v1",
            "row_count": len(records),
            "chunk_count": len(chunks),
        }, retry=workspace_retry, timeout=workspace_timeout)
        table_counts[table_name] = len(records)

    # Mark the revision complete before switching the active pointer. If this
    # final metadata write fails, the previous active revision remains intact.
    revision_ref.set({
        "workspace_status": "complete",
        "tables": table_counts,
        "completed_at": datetime.now(timezone.utc),
    }, merge=True, retry=workspace_retry, timeout=workspace_timeout)

    from google.cloud import firestore
    switch_transaction = client.transaction(max_attempts=3)

    @firestore.transactional
    def _activate_revision(transaction):
        transaction.set(analysis_ref, {
            **cleaned_summary,
            "analysis_id": analysis_id,
            "active_revision": revision_id,
            "tables": table_counts,
            "workspace_status": "complete",
            "updated_at": datetime.now(timezone.utc),
        }, merge=True)
        transaction.set(company, {
            "latest_analysis_id": analysis_id,
            "latest_analysis_updated_at": datetime.now(timezone.utc),
        }, merge=True)

    revision_ref.set({
        "save_stage": "activating_workspace",
        "updated_at": datetime.now(timezone.utc),
    }, merge=True, retry=workspace_retry, timeout=workspace_timeout)
    _activate_revision(switch_transaction)
    write_company_audit_event(
        company_id, "analysis.workspace_saved", "analysis", analysis_id,
        {"revision_id": revision_id, "table_counts": table_counts},
    )
    # Retain a small recovery window without ever deleting the active revision.
    try:
        cleanup_analysis_revisions(company_id, analysis_id, keep=3)
    except Exception:
        # Cleanup must never turn a successfully committed analysis into a failed run.
        pass
    return analysis_id


def cleanup_analysis_revisions(company_id, analysis_id, keep=3):
    """Delete superseded analysis revisions while protecting the active revision."""
    if not isinstance(keep, int) or keep < 1 or keep > 20:
        raise ValueError("keep must be between 1 and 20.")
    company = _company_ref(company_id)
    analysis_id = _validate_id(analysis_id, "analysis_id")
    analysis_ref = company.collection("analyses").document(analysis_id)
    snapshot = analysis_ref.get()
    if not snapshot.exists:
        return 0
    active_revision = (snapshot.to_dict() or {}).get("active_revision")
    query = analysis_ref.collection("revisions").order_by(
        "created_at", direction="DESCENDING"
    )
    protected = {active_revision} if active_revision else set()
    client = get_firestore_client()
    deleted = 0
    recent_count = 0
    for item in _stream_query_pages(query, page_size=200):
        if recent_count < keep:
            protected.add(item.id)
        recent_count += 1
        if item.id in protected:
            continue
        client.recursive_delete(item.reference)
        deleted += 1
    if deleted:
        write_company_audit_event(
            company_id, "analysis.revisions_pruned", "analysis", analysis_id,
            {"deleted_revision_count": deleted, "retained_revision_count": len(protected)},
        )
    return deleted


def _load_analysis_workspace_table(data_ref, table_name):
    """Load one analysis table; safe to run alongside other table reads."""
    table_ref = data_ref.collection("tables").document(table_name)
    table_snapshot = table_ref.get()
    table_metadata = table_snapshot.to_dict() or {} if table_snapshot.exists else {}
    rows = []

    if table_metadata.get("storage_format") == "zlib-json-v1":
        chunks_ref = table_ref.collection("chunks")
        for chunk_snapshot in _stream_query_pages(
            chunks_ref.order_by("chunk_index"), page_size=200
        ):
            chunk = chunk_snapshot.to_dict() or {}
            try:
                payload = zlib.decompress(chunk["payload_zlib_json"])
                decoded = json.loads(payload.decode("utf-8"))
            except Exception as exc:
                raise RuntimeError(
                    f"Analysis table '{table_name}' contains a damaged data chunk."
                ) from exc
            if not isinstance(decoded, list):
                raise RuntimeError(
                    f"Analysis table '{table_name}' contains an invalid data chunk."
                )
            rows.extend(_denormalise_workspace_value(item) for item in decoded)

        expected_rows = int(table_metadata.get("row_count", 0) or 0)
        if len(rows) != expected_rows:
            raise RuntimeError(
                f"Analysis table '{table_name}' row count mismatch: "
                f"expected {expected_rows}, retrieved {len(rows)}."
            )
    else:
        # Backward compatibility for completed workspaces written before chunking.
        query = table_ref.collection("rows").order_by("__name__")
        last_snapshot = None
        while True:
            page_query = query.limit(500)
            if last_snapshot is not None:
                page_query = page_query.start_after(last_snapshot)
            page = list(page_query.stream())
            if not page:
                break
            rows.extend(
                _denormalise_workspace_value(row.to_dict() or {})
                for row in page
            )
            last_snapshot = page[-1]
            if len(page) < 500:
                break

    return table_name, rows


def get_latest_analysis_workspace(company_id, analysis_id=None):
    """Load a selected complete analysis, or the latest one, with bounded row reads."""
    company = _company_ref(company_id)
    if analysis_id is None:
        company_snapshot = company.get()
        if not company_snapshot.exists:
            return None
        analysis_id = (company_snapshot.to_dict() or {}).get("latest_analysis_id")
        if not analysis_id:
            return None
    analysis_id = _validate_id(analysis_id, "analysis_id")

    analysis_ref = company.collection("analyses").document(
        _validate_id(analysis_id, "analysis_id")
    )
    snapshot = analysis_ref.get()
    if not snapshot.exists:
        return None
    summary = _denormalise_workspace_value(snapshot.to_dict() or {})
    if summary.get("workspace_status") != "complete":
        return None

    revision_id = summary.get("active_revision")
    data_ref = (
        analysis_ref.collection("revisions").document(revision_id)
        if revision_id else analysis_ref
    )
    if revision_id:
        revision_snapshot = data_ref.get()
        if not revision_snapshot.exists:
            return None
        if (revision_snapshot.to_dict() or {}).get("workspace_status") != "complete":
            return None

    table_names = list(summary.get("tables") or {})
    tables = {}
    if table_names:
        # Each table has independent metadata/chunk reads. Fetch a small,
        # bounded number concurrently to avoid serial network round trips
        # when restoring a complete workspace after login.
        from concurrent.futures import ThreadPoolExecutor

        workers = min(4, len(table_names))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for table_name, rows in executor.map(
                lambda name: _load_analysis_workspace_table(data_ref, name),
                table_names,
            ):
                tables[table_name] = rows

    write_company_audit_event(
        company_id, "analysis.workspace_restored", "analysis", analysis_id,
        {"table_counts": {name: len(rows) for name, rows in tables.items()}},
    )
    return {"analysis_id": analysis_id, "summary": summary, "tables": tables}

def get_company_dataset_groups(company_id):
    """Return logical dataset groups and their saved files for the company."""
    company = _company_ref(company_id)
    groups = {}
    for snapshot in _stream_query_pages(company.collection("datasets").order_by("__name__"), page_size=200):
        data = _denormalise_workspace_value(snapshot.to_dict() or {})
        group_id = data.get("dataset_group_id") or snapshot.id
        item = groups.setdefault(group_id, {
            "dataset_group_id": group_id,
            "files": [],
            "file_count": 0,
            "record_count": 0,
            "source_record_count": 0,
            "company_name": data.get("company_name") or "Procurement dataset",
            "all_files_linked": True,
            "all_original_files_restorable": True,
            "has_analysis": False,
        })
        if not data.get("dataset_group_id"):
            item["all_files_linked"] = False
        if data.get("original_file_status") != "complete":
            item["all_original_files_restorable"] = False
        filename = data.get("filename") or snapshot.id
        item["files"].append(filename)
        item.setdefault("file_items", []).append({
            "dataset_id": snapshot.id,
            "filename": filename,
            "dataset_type": data.get("dataset_type"),
            "source_sha256": data.get("source_sha256"),
        })
        item["file_count"] += 1
        item["record_count"] += int(data.get("record_count", data.get("normalized_record_count", 0)) or 0)
        item["source_record_count"] += int(data.get("source_record_count", 0) or 0)

    for snapshot in _stream_query_pages(company.collection("analyses").order_by("updated_at", direction="DESCENDING"), page_size=200):
        data = _denormalise_workspace_value(snapshot.to_dict() or {})
        group_id = data.get("dataset_group_id")
        if not group_id:
            continue
        item = groups.setdefault(group_id, {
            "dataset_group_id": group_id,
            "files": [],
            "file_count": 0,
            "record_count": 0,
            "source_record_count": 0,
            "company_name": data.get("company_name") or "Procurement dataset",
            "all_files_linked": True,
            "all_original_files_restorable": True,
            "has_analysis": False,
        })
        item["has_analysis"] = True
        item["analysis_count"] = int(item.get("analysis_count", 0)) + 1
        if "analysis_id" not in item:
            item["analysis_id"] = snapshot.id
            item["updated_at"] = data.get("updated_at")
    for item in groups.values():
        # A failed save can leave an orphan revision under analyses/{group_id}
        # before the parent analysis is activated. Keep that dataset protected
        # so its diagnostic checkpoint is not stranded or silently discarded.
        item["pending_workspace"] = False
        if not item["has_analysis"] and item["file_count"]:
            pending_revisions = company.collection("analyses").document(
                item["dataset_group_id"]
            ).collection("revisions").limit(1).stream()
            item["pending_workspace"] = next(iter(pending_revisions), None) is not None

        # Only unused, fully linked datasets without pending analysis writes can
        # be deleted. Completed analyses remain available as history.
        item["used"] = bool(item["has_analysis"])
        item["deletion_safe"] = bool(
            item["all_files_linked"]
            and not item["has_analysis"]
            and not item["pending_workspace"]
            and item["file_count"] > 0
        )
        item["extendable"] = bool(
            item["all_files_linked"]
            and item["has_analysis"]
            and item["all_original_files_restorable"]
            and item["file_items"]
        )
        item.pop("all_files_linked", None)
        item.pop("all_original_files_restorable", None)
        item.pop("has_analysis", None)
    return sorted(groups.values(), key=lambda item: item.get("updated_at") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)


def delete_company_dataset_group(company_id, dataset_group_id):
    """Owner-only deletion of a complete dataset group and all linked workspace history."""
    company = _company_owner_ref(company_id)
    dataset_group_id = _validate_id(dataset_group_id, "dataset_group_id")
    datasets = []
    analyses = []
    cases = []
    for snapshot in _stream_query_pages(
        company.collection("datasets").order_by("__name__"), page_size=200
    ):
        data = snapshot.to_dict() or {}
        if (data.get("dataset_group_id") or snapshot.id) == dataset_group_id:
            datasets.append(snapshot.reference)

    for snapshot in _stream_query_pages(
        company.collection("analyses").order_by("__name__"), page_size=200
    ):
        data = snapshot.to_dict() or {}
        if (data.get("dataset_group_id") or snapshot.id) == dataset_group_id:
            analyses.append(snapshot.reference)

    for snapshot in _stream_query_pages(
        company.collection("cases").order_by("__name__"), page_size=200
    ):
        data = snapshot.to_dict() or {}
        if data.get("dataset_group_id") == dataset_group_id:
            cases.append(snapshot.reference)

    if not datasets and not analyses and not cases:
        return False

    # An interrupted save can leave a revisions subcollection without its
    # parent analysis document. Include the deterministic group root so its
    # nested revisions are still removed with the selected dataset.
    analysis_ids = {reference.id for reference in analyses}
    if datasets and dataset_group_id not in analysis_ids:
        analyses.append(company.collection("analyses").document(dataset_group_id))

    client = get_firestore_client()
    now = datetime.now(timezone.utc)
    for reference in datasets + analyses + cases:
        reference.set({"deletion_status": "deleting", "updated_at": now}, merge=True)

    deleted = {"datasets": 0, "analyses": 0, "cases": 0}
    try:
        for collection_name, references in (
            ("datasets", datasets),
            ("analyses", analyses),
            ("cases", cases),
        ):
            for reference in references:
                client.recursive_delete(reference)
                deleted[collection_name] += 1
    except Exception as exc:
        raise RuntimeError(
            "Dataset deletion was interrupted. Some related records may already "
            "have been removed. Refresh the workspace and retry this same deletion."
        ) from exc

    latest = None
    for item in _stream_query_pages(
        company.collection("analyses").order_by(
            "updated_at", direction="DESCENDING"
        ), page_size=200
    ):
        if (item.to_dict() or {}).get("workspace_status") == "complete":
            latest = item.id
            break
    company.set({"latest_analysis_id": latest}, merge=True)
    write_company_audit_event(
        company_id, "dataset_group.deleted_by_owner", "dataset_group",
        dataset_group_id,
        {
            "deleted_documents": deleted,
            "analysis_history_deleted": True,
            "case_history_deleted": True,
            "company_account_preserved": True,
        },
    )
    return True

def get_company_analysis_workspaces(company_id):
    """List completed analysis workspaces for this authenticated company."""
    company = _company_ref(company_id)
    query = company.collection("analyses").order_by("updated_at", direction="DESCENDING")
    items = []
    for snapshot in _stream_query_pages(query, page_size=200):
        data = _denormalise_workspace_value(snapshot.to_dict() or {})
        dataset_group_id = str(data.get("dataset_group_id") or "").strip()
        workspace_label = " ".join(str(data.get("company_name") or "").casefold().split())
        legacy_labels = {"damola jalal", "zamana"}
        if (
            data.get("workspace_status") == "complete"
            and str(data.get("kind", "company")).strip().lower() != "demo"
            and dataset_group_id
            and workspace_label not in legacy_labels
        ):
            items.append({
                "analysis_id": snapshot.id,
                "dataset_group_id": dataset_group_id,
                "company_name": data.get("company_name", "Company dataset"),
                "updated_at": data.get("updated_at"),
            })
    return items


def search_dataset_records(
    company_id, dataset_id, terms, collection_name="records",
    limit=10, scan_limit=5000,
):
    """Search a tenant-owned dataset in record order using paginated reads.

    Returned AI context remains bounded by limit. Scanning is capped at 5,000
    rows by default to protect Firestore read usage and response time. Callers
    may pass scan_limit=None to request a full scan; coverage_complete and
    scan_limited always disclose whether every stored row was examined.
    """
    if collection_name not in {"records", "source_records"}:
        raise ValueError("collection_name must be 'records' or 'source_records'.")
    if not isinstance(limit, int) or limit < 1 or limit > 25:
        raise ValueError("limit must be between 1 and 25.")
    if scan_limit is not None and (
        not isinstance(scan_limit, int) or scan_limit < 1 or scan_limit > 5000
    ):
        raise ValueError("scan_limit must be None or an integer between 1 and 5000.")
    if not isinstance(terms, (list, tuple)) or not all(isinstance(x, str) for x in terms):
        raise TypeError("terms must be a list of strings.")

    company = _company_ref(company_id)
    dataset_id = _validate_id(dataset_id, "dataset_id")
    dataset_ref = company.collection("datasets").document(dataset_id)
    metadata_snapshot = dataset_ref.get()
    if not metadata_snapshot.exists:
        raise FileNotFoundError("The requested company dataset does not exist.")
    metadata = metadata_snapshot.to_dict() or {}
    status_key = f"{collection_name}_status"
    if metadata.get("deletion_status") in {"deleting", "failed"}:
        raise RuntimeError("This dataset is being deleted and is not available.")
    if metadata.get(status_key) in {"saving", "failed"}:
        raise RuntimeError("This dataset's records are not in a complete saved state.")

    count_key = "source_record_count" if collection_name == "source_records" else "record_count"
    total_count = int(metadata.get(count_key, 0) or 0)
    storage_format = metadata.get(f"{collection_name}_storage_format")
    base_query = dataset_ref.collection(collection_name).order_by("_record_number")

    def iter_saved_items():
        if storage_format == "zlib-json-v1":
            chunks_ref = dataset_ref.collection(f"{collection_name}_chunks")
            for chunk_snapshot in _stream_query_pages(
                chunks_ref.order_by("chunk_index"), page_size=200
            ):
                chunk = chunk_snapshot.to_dict() or {}
                try:
                    payload = zlib.decompress(chunk["payload_zlib_json"])
                    rows = json.loads(payload.decode("utf-8"))
                except Exception as exc:
                    raise RuntimeError("A saved procurement data chunk could not be read or verified.") from exc
                if not isinstance(rows, list):
                    raise RuntimeError("A saved procurement data chunk has an invalid structure.")
                for row in rows:
                    yield _denormalise_workspace_value(row)
        else:
            for row_snapshot in _stream_query_pages(base_query, page_size=500):
                yield _denormalise_workspace_value(row_snapshot.to_dict() or {})

    clean_terms = []
    for term in terms:
        term = term.casefold().strip()
        if not term:
            continue
        clean_terms.append(term)
        if term.endswith("ies") and len(term) > 4:
            clean_terms.append(term[:-3] + "y")
        elif term.endswith("s") and len(term) > 4:
            clean_terms.append(term[:-1])
    clean_terms = list(dict.fromkeys(clean_terms))

    ranked = []
    match_count = 0
    scanned = 0
    budget_reached = False
    for item in iter_saved_items():
        if scan_limit is not None and scanned >= scan_limit:
            budget_reached = True
            break
        record_number = int(item.get("_record_number", scanned))
        searchable = " ".join(
            f"{key} {value}" for key, value in item.items()
            if str(key) != "_record_number" and value is not None
        ).casefold()
        score = sum(1 for term in clean_terms if term in searchable)
        scanned += 1
        if not clean_terms or score:
            match_count += 1
            record = {
                key: value for key, value in item.items()
                if str(key) != "_record_number"
            }
            ranked.append((score, record_number, record))

    # Sort once after the full scan; repeated sorting per row becomes expensive
    # when Ask Hybrid AI requests comprehensive dataset coverage.
    ranked.sort(key=lambda row: (-row[0], row[1]))
    coverage_complete = not budget_reached and scanned >= total_count
    selected = [row[2] for row in ranked[:limit]]
    write_company_audit_event(
        company_id, f"dataset.{collection_name}_searched", "dataset", dataset_id,
        {
            "scanned_count": scanned,
            "match_count": match_count,
            "returned_count": len(selected),
            "coverage_complete": coverage_complete,
            "collection": collection_name,
        },
    )
    return {
        "records": selected,
        "scanned_count": scanned,
        "total_count": total_count,
        "match_count": match_count,
        "coverage_complete": coverage_complete,
        "scan_limited": not coverage_complete,
    }


# ============================================================
# 11. OWNER-MANAGED WORKSPACE DELETION
# ============================================================

def delete_company_analysis_workspace(company_id, analysis_id):
    """Delete one completed analysis and its revisions; retain shared datasets."""
    company = _company_owner_ref(company_id)
    analysis_id = _validate_id(analysis_id, "analysis_id")
    analysis_ref = company.collection("analyses").document(analysis_id)
    snapshot = analysis_ref.get()
    if not snapshot.exists:
        return False

    summary = snapshot.to_dict() or {}
    if summary.get("workspace_status") != "complete":
        raise RuntimeError(
            "This analysis is incomplete or still being saved. It is protected from deletion."
        )

    dataset_group_id = summary.get("dataset_group_id") or analysis_id
    remaining = []
    for item in _stream_query_pages(
        company.collection("analyses").order_by("__name__"), page_size=200
    ):
        if item.id == analysis_id:
            continue
        data = item.to_dict() or {}
        if (
            data.get("workspace_status") == "complete"
            and (data.get("dataset_group_id") or item.id) == dataset_group_id
        ):
            remaining.append(item)

    analysis_ref.set({
        "deletion_status": "deleting",
        "updated_at": datetime.now(timezone.utc),
    }, merge=True)
    try:
        get_firestore_client().recursive_delete(analysis_ref)
        # Case history belongs to the dataset group. Retain it if another
        # completed analysis still uses that same group.
        deleted_cases = 0
        if not remaining:
            for case_snapshot in _stream_query_pages(
                company.collection("cases").order_by("__name__"), page_size=200
            ):
                case_data = case_snapshot.to_dict() or {}
                if case_data.get("dataset_group_id") == dataset_group_id:
                    get_firestore_client().recursive_delete(case_snapshot.reference)
                    deleted_cases += 1
    except Exception as exc:
        raise RuntimeError(
            "The analysis deletion could not be fully completed. "
            "Do not retry by uploading duplicate data; contact support first."
        ) from exc

    latest = None
    for item in _stream_query_pages(
        company.collection("analyses").order_by(
            "updated_at", direction="DESCENDING"
        ), page_size=200
    ):
        if (item.to_dict() or {}).get("workspace_status") == "complete":
            latest = item.id
            break
    company.set({"latest_analysis_id": latest}, merge=True)
    write_company_audit_event(
        company_id, "analysis.workspace_deleted", "analysis", analysis_id,
        {
            "dataset_group_id": dataset_group_id,
            "shared_dataset_retained": True,
            "shared_case_history_deleted": not bool(remaining),
        },
    )
    return True


def clear_company_workspace_data(company_id):
    """Owner-only removal of company procurement data and connection profiles.

    Preserves the company root, owner/membership records and append-only audit
    history so the account and security trail remain intact.
    """
    company = _company_owner_ref(company_id)
    client = get_firestore_client()
    collections = ("datasets", "analyses", "cases", "connections")
    deleted_counts = {}

    for collection_name in collections:
        references = list(
            _stream_query_pages(
                company.collection(collection_name).order_by("__name__"),
                page_size=200,
            )
        )
        deleted_counts[collection_name] = len(references)
        for snapshot in references:
            try:
                client.recursive_delete(snapshot.reference)
            except Exception as exc:
                raise RuntimeError(
                    f"Company data clearing stopped while deleting {collection_name}. "
                    "Some records may already have been removed; retry after checking the workspace."
                ) from exc

    company.set({"latest_analysis_id": None}, merge=True)
    write_company_audit_event(
        company_id, "company.workspace_data_cleared", "company", company.id,
        {
            "deleted_documents": deleted_counts,
            "company_account_preserved": True,
            "memberships_preserved": True,
            "audit_history_preserved": True,
        },
    )
    return {"cleared": True, "deleted": deleted_counts}
