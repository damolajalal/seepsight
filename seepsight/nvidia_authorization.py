"""Company-owner authorization for hosted NVIDIA processing."""

from firebase_admin import firestore

from seepsight import company_store, firestore_db

DISCLOSURE_VERSION = "nvidia-hosted-processing-v1-2026-12-03"


def get_authorization(uid, company_id):
    """Return an authorized company record only after verifying membership."""
    membership = company_store.get_company_for_user(uid)
    if membership.get("company_id") != str(company_id or "").strip():
        raise PermissionError("You do not have access to this company workspace.")
    ref = (
        firestore_db.get_firestore_client()
        .collection("companies")
        .document(membership["company_id"])
        .collection("integrations")
        .document("nvidia_nim")
    )
    snapshot = ref.get()
    if not snapshot.exists:
        return None
    data = snapshot.to_dict() or {}
    return data if data.get("status") == "authorized" else None


def authorize(uid, company_id):
    """Create a one-time authorization record; only the verified owner may do so."""
    membership = company_store.get_company_for_user(uid)
    if membership.get("company_id") != str(company_id or "").strip():
        raise PermissionError("You do not have access to this company workspace.")
    if membership.get("role") != "owner":
        raise PermissionError("Only the verified company owner can authorize external AI processing.")

    ref = (
        firestore_db.get_firestore_client()
        .collection("companies")
        .document(membership["company_id"])
        .collection("integrations")
        .document("nvidia_nim")
    )
    ref.create({
        "provider": "NVIDIA NIM",
        "status": "authorized",
        "purpose": "semantic retrieval and evidence-grounded Nemotron reasoning",
        "disclosure_version": DISCLOSURE_VERSION,
        "accepted_by_uid": membership["uid"],
        "accepted_by_email": membership["email"],
        "accepted_at": firestore.SERVER_TIMESTAMP,
    })
    return True
