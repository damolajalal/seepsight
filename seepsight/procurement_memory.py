"""Company-scoped, evidence-backed procurement knowledge memory.

Only explicitly confirmed or evidence-linked facts are stored. Model-generated
claims are never written to memory by this module.
"""
import hashlib
import math
import re
from datetime import datetime, timezone

from seepsight import firestore_db


_ALLOWED_CATEGORIES = {
    "policy", "supplier_preference", "operational_constraint",
    "recurring_issue", "resolution_outcome", "price_baseline",
    "decision_rule",
}
_ALLOWED_SOURCE_TYPES = {"finding", "case", "dataset", "user_confirmed"}
_MAX_SOURCE_IDS = 30
_MAX_RECORDS = 100


def _clean_text(value, field, limit):
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string.")
    value = " ".join(value.split())
    if not value:
        raise ValueError(f"{field} cannot be empty.")
    if len(value) > limit:
        raise ValueError(f"{field} cannot exceed {limit} characters.")
    return value


def _memory_id(company_id, dataset_group_id, category, statement):
    identity = "|".join((
        str(company_id).strip(),
        str(dataset_group_id or "").strip(),
        category,
        re.sub(r"\s+", " ", statement.casefold()).strip(),
    ))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:40]


def validate_memory_record(record):
    """Validate a proposed memory without performing I/O."""
    if not isinstance(record, dict):
        raise TypeError("Memory record must be a dictionary.")
    category = record.get("category")
    if category not in _ALLOWED_CATEGORIES:
        raise ValueError("Memory category is not supported.")
    source_type = record.get("source_type")
    if source_type not in _ALLOWED_SOURCE_TYPES:
        raise ValueError("Memory source_type is not supported.")
    statement = _clean_text(record.get("statement"), "statement", 1000)
    evidence_summary = record.get("evidence_summary", "")
    if not isinstance(evidence_summary, str) or len(evidence_summary) > 2000:
        raise ValueError("evidence_summary must be a string of at most 2000 characters.")
    source_ids = record.get("source_ids")
    if not isinstance(source_ids, (list, tuple)) or not source_ids:
        raise ValueError("At least one source identifier is required.")
    if len(source_ids) > _MAX_SOURCE_IDS:
        raise ValueError(f"No more than {_MAX_SOURCE_IDS} source identifiers are allowed.")
    cleaned_ids = []
    for source_id in source_ids:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("Source identifiers must be non-empty strings.")
        source_id = source_id.strip()
        if len(source_id) > 128 or "/" in source_id:
            raise ValueError("A source identifier is invalid.")
        if source_id not in cleaned_ids:
            cleaned_ids.append(source_id)
    confidence = record.get("confidence", 1.0)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise TypeError("confidence must be numeric.")
    if not math.isfinite(float(confidence)) or not 0 <= float(confidence) <= 1:
        raise ValueError("confidence must be finite and between 0 and 1.")
    confirmed = record.get("confirmed")
    if confirmed is not True:
        raise ValueError("Memory must be explicitly confirmed before it can be stored.")
    dataset_group_id = record.get("dataset_group_id")
    if dataset_group_id is not None:
        dataset_group_id = firestore_db._validate_id(dataset_group_id, "dataset_group_id")
    return {
        "category": category,
        "source_type": source_type,
        "statement": statement,
        "evidence_summary": evidence_summary.strip(),
        "source_ids": cleaned_ids,
        "confidence": float(confidence),
        "dataset_group_id": dataset_group_id,
    }


def save_company_memory(company_id, record):
    """Persist one confirmed memory beneath its verified company document."""
    company_id = firestore_db._validate_id(company_id, "company_id")
    clean = validate_memory_record(record)
    company = firestore_db._company_ref(company_id)
    memory_id = _memory_id(
        company_id, clean["dataset_group_id"], clean["category"], clean["statement"]
    )
    now = datetime.now(timezone.utc)
    ref = company.collection("procurement_memory").document(memory_id)
    existing = ref.get()
    previous = existing.to_dict() or {} if existing.exists else {}
    payload = {
        **clean,
        "memory_id": memory_id,
        "status": "active",
        "created_at": previous.get("created_at", now),
        "updated_at": now,
        "last_confirmed_at": now,
    }
    ref.set(payload, merge=True)
    firestore_db._write_company_audit_event_to_ref(
        company, company_id, "procurement_memory.saved", "memory", memory_id,
        {"category": clean["category"], "source_type": clean["source_type"],
         "dataset_group_id": clean["dataset_group_id"],
         "source_count": len(clean["source_ids"])},
    )
    return memory_id


def get_company_memory(company_id, dataset_group_id=None, limit=100):
    """Read active company-wide and matching dataset-specific memories."""
    company_id = firestore_db._validate_id(company_id, "company_id")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_RECORDS:
        raise ValueError(f"limit must be between 1 and {_MAX_RECORDS}.")
    if dataset_group_id is not None:
        dataset_group_id = firestore_db._validate_id(dataset_group_id, "dataset_group_id")
    company = firestore_db._company_ref(company_id)
    query = company.collection("procurement_memory").where("status", "==", "active")
    records = []
    for snapshot in firestore_db._stream_query_pages(query, page_size=limit):
        item = snapshot.to_dict() or {}
        scope = item.get("dataset_group_id")
        # Global company knowledge is reusable; dataset-specific knowledge is
        # visible only to the exact matching dataset group.
        if scope is not None and scope != dataset_group_id:
            continue
        records.append(item)
        if len(records) >= limit:
            break
    return records


def format_memory_context(records, max_items=20, max_chars=6000):
    """Format bounded, source-attributed memories for an AI context window."""
    if not isinstance(records, (list, tuple)):
        return ""
    if isinstance(max_items, bool) or not isinstance(max_items, int) or max_items < 1:
        return ""
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        return ""
    sections = []
    for item in records[:min(max_items, _MAX_RECORDS)]:
        if not isinstance(item, dict) or item.get("status", "active") != "active":
            continue
        statement = item.get("statement")
        category = item.get("category")
        source_ids = item.get("source_ids")
        if category not in _ALLOWED_CATEGORIES or not isinstance(statement, str) or not statement.strip():
            continue
        if not isinstance(source_ids, list) or not source_ids:
            continue
        sources = ", ".join(str(value)[:128] for value in source_ids[:_MAX_SOURCE_IDS])
        confidence = item.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(float(confidence)):
            confidence_text = "not recorded"
        else:
            confidence_text = f"{float(confidence):.2f}"
        summary = str(item.get("evidence_summary") or "").strip()[:500]
        section = (
            f"- [{category}; confidence={confidence_text}] {statement.strip()[:1000]} "
            f"(source IDs: {sources})"
        )
        if summary:
            section += f" Evidence note: {summary}"
        sections.append(section)
    if not sections:
        return ""
    prefix = "CONFIRMED COMPANY PROCUREMENT MEMORY (supporting context, not a substitute for current evidence):\n"
    output = prefix
    for section in sections:
        candidate = output + section + "\n"
        if len(candidate) > max_chars:
            break
        output = candidate
    return output if output != prefix else ""


def propose_company_memory(company_id, record):
    """Store a source-backed proposal for human review; never expose it to the agent."""
    company_id = firestore_db._validate_id(company_id, "company_id")
    candidate = dict(record or {})
    # Reuse the strict schema while keeping the proposal explicitly unconfirmed.
    candidate["confirmed"] = True
    clean = validate_memory_record(candidate)
    memory_id = _memory_id(
        company_id, clean["dataset_group_id"], clean["category"], clean["statement"]
    )
    now = datetime.now(timezone.utc)
    company = firestore_db._company_ref(company_id)
    ref = company.collection("procurement_memory").document(memory_id)
    existing = ref.get()
    previous = existing.to_dict() or {} if existing.exists else {}
    if previous.get("status") == "active":
        return {"memory_id": memory_id, "status": "active", "already_confirmed": True}
    payload = {
        **clean,
        "confirmed": False,
        "memory_id": memory_id,
        "status": "pending_review",
        "created_at": previous.get("created_at", now),
        "updated_at": now,
    }
    ref.set(payload, merge=True)
    firestore_db._write_company_audit_event_to_ref(
        company, company_id, "procurement_memory.proposed", "memory", memory_id,
        {"category": clean["category"], "dataset_group_id": clean["dataset_group_id"],
         "source_count": len(clean["source_ids"])},
    )
    return {"memory_id": memory_id, "status": "pending_review", "already_confirmed": False}


def review_company_memory(company_id, memory_id, reviewer_uid, decision, note=""):
    """Confirm, reject or archive a pending memory with an attributed audit event."""
    company_id = firestore_db._validate_id(company_id, "company_id")
    memory_id = firestore_db._validate_id(memory_id, "memory_id")
    reviewer_uid = firestore_db._validate_id(reviewer_uid, "reviewer_uid")
    decision = str(decision or "").strip().casefold()
    transitions = {
        "confirm": ("pending_review", "active"),
        "reject": ("pending_review", "rejected"),
        "archive": ("active", "archived"),
    }
    if decision not in transitions:
        raise ValueError("decision must be confirm, reject or archive.")
    if not isinstance(note, str) or len(note) > 1000:
        raise ValueError("review note must be a string of at most 1000 characters.")
    expected_status, next_status = transitions[decision]
    company = firestore_db._company_ref(company_id)
    ref = company.collection("procurement_memory").document(memory_id)
    snapshot = ref.get()
    if not snapshot.exists:
        raise ValueError("Procurement memory record was not found.")
    current = snapshot.to_dict() or {}
    if current.get("status") != expected_status:
        raise ValueError("Memory record is not in a state that can receive this review.")
    now = datetime.now(timezone.utc)
    update = {
        "status": next_status,
        "updated_at": now,
        "reviewed_by": reviewer_uid,
        "reviewed_at": now,
        "review_note": note.strip(),
    }
    if decision == "confirm":
        update.update({"confirmed": True, "last_confirmed_at": now})
    ref.update(update)
    firestore_db._write_company_audit_event_to_ref(
        company, company_id, f"procurement_memory.{decision}", "memory", memory_id,
        {"previous_status": expected_status, "status": next_status,
         "reviewer_uid": reviewer_uid, "note_present": bool(note.strip())},
    )
    return {"memory_id": memory_id, "status": next_status, "decision": decision}


def get_pending_company_memory(company_id, limit=100):
    """List company-wide pending proposals for an authorised owner review screen."""
    company_id = firestore_db._validate_id(company_id, "company_id")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_RECORDS:
        raise ValueError(f"limit must be between 1 and {_MAX_RECORDS}.")
    company = firestore_db._company_ref(company_id)
    query = company.collection("procurement_memory").where(
        "status", "==", "pending_review"
    )
    records = []
    for snapshot in firestore_db._stream_query_pages(query, page_size=limit):
        item = snapshot.to_dict() or {}
        if item.get("status") == "pending_review":
            records.append(item)
        if len(records) >= limit:
            break
    return records
