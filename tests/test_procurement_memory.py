"""Tests for confirmed, tenant-scoped procurement knowledge memory."""
from unittest.mock import MagicMock, patch

import pytest

from seepsight import procurement_memory


def _record(**overrides):
    value = {
        "category": "policy",
        "source_type": "case",
        "statement": "Invoices above the approval threshold require a second review.",
        "evidence_summary": "Recorded in the approved procurement policy case.",
        "source_ids": ["CASE-12", "POLICY-3"],
        "confidence": 0.95,
        "confirmed": True,
        "dataset_group_id": "group-a",
    }
    value.update(overrides)
    return value


@pytest.mark.parametrize("changes", [
    {"confirmed": False},
    {"source_ids": []},
    {"category": "unsupported"},
    {"confidence": float("inf")},
    {"source_ids": ["bad/id"]},
])
def test_unconfirmed_or_invalid_memory_is_rejected(changes):
    with pytest.raises((TypeError, ValueError)):
        procurement_memory.validate_memory_record(_record(**changes))


def test_memory_record_requires_evidence_identifiers_and_confirmation():
    clean = procurement_memory.validate_memory_record(_record())
    assert clean["source_ids"] == ["CASE-12", "POLICY-3"]
    assert clean["dataset_group_id"] == "group-a"
    assert clean["confidence"] == 0.95


def test_memory_id_is_deterministic_and_dataset_scoped():
    first = procurement_memory._memory_id("company-a", "group-a", "policy", "Same rule")
    second = procurement_memory._memory_id("company-a", "group-a", "policy", " same   RULE ")
    other_dataset = procurement_memory._memory_id("company-a", "group-b", "policy", "Same rule")
    other_company = procurement_memory._memory_id("company-b", "group-a", "policy", "Same rule")
    assert first == second
    assert first != other_dataset
    assert first != other_company


def test_memory_context_includes_provenance_and_never_invents_sources():
    context = procurement_memory.format_memory_context([{
        "category": "policy",
        "statement": "Two approvals are required.",
        "source_ids": ["POL-1"],
        "confidence": 0.9,
        "evidence_summary": "Approved policy record.",
        "status": "active",
    }])
    assert "Two approvals are required." in context
    assert "POL-1" in context
    assert "supporting context" in context
    assert "POL-2" not in context


def test_memory_context_skips_malformed_or_archived_records():
    context = procurement_memory.format_memory_context([
        {"category": "policy", "statement": "No source"},
        {"category": "policy", "statement": "Old rule", "source_ids": ["OLD"], "status": "archived"},
    ])
    assert context == ""


def test_memory_retrieval_excludes_other_dataset_groups():
    snapshots = [
        MagicMock(to_dict=lambda: {"dataset_group_id": None, "status": "active", "statement": "company-wide"}),
        MagicMock(to_dict=lambda: {"dataset_group_id": "group-a", "status": "active", "statement": "matching"}),
        MagicMock(to_dict=lambda: {"dataset_group_id": "group-b", "status": "active", "statement": "other"}),
    ]
    company = MagicMock()
    company.collection.return_value.where.return_value = "query"
    with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company), patch.object(
        procurement_memory.firestore_db, "_stream_query_pages", return_value=iter(snapshots)
    ):
        result = procurement_memory.get_company_memory("company-a", "group-a")
    assert [item["statement"] for item in result] == ["company-wide", "matching"]


def test_memory_save_uses_verified_company_collection_and_audits():
    ref = MagicMock()
    ref.get.return_value.exists = False
    collection = MagicMock()
    collection.document.return_value = ref
    company = MagicMock()
    company.collection.return_value = collection
    with patch.object(procurement_memory.firestore_db, "_company_ref", return_value=company), patch.object(
        procurement_memory.firestore_db, "_write_company_audit_event_to_ref"
    ) as audit:
        memory_id = procurement_memory.save_company_memory("company-a", _record())
    assert len(memory_id) == 40
    ref.set.assert_called_once()
    audit.assert_called_once()
