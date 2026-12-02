
"""Firestore company records, ownership and membership."""

from firebase_admin import firestore

from seepsight.firestore_db import get_firestore_client


def _validate_uid(uid):
    """Require an authenticated Firebase UID."""
    if not isinstance(uid, str) or not uid.strip():
        raise ValueError("A valid Firebase user ID is required.")

    return uid.strip()


def ensure_company_for_user(uid, email, company_name):
    """
    Create a company workspace for a new user or retrieve their
    existing workspace.

    The company ID is derived from the Firebase UID, ensuring that
    repeated calls cannot create duplicate workspaces for that user.
    """

    uid = _validate_uid(uid)

    email = (email or "").strip().lower()
    company_name = (company_name or "").strip()

    if not email:
        raise ValueError("A verified email address is required.")

    if not company_name:
        raise ValueError("A company name is required.")

    client = get_firestore_client()

    # A user's first company is identified by their Firebase UID.
    # Membership records allow additional users to be added later.
    company_id = uid

    user_ref = client.collection("users").document(uid)
    company_ref = client.collection("companies").document(company_id)
    member_ref = company_ref.collection("members").document(uid)

    transaction = client.transaction()

    @firestore.transactional
    def _create_or_retrieve(transaction):
        user_snapshot = user_ref.get(transaction=transaction)

        company_snapshot = company_ref.get(transaction=transaction)
        member_snapshot = member_ref.get(transaction=transaction)

        if user_snapshot.exists:
            user_data = user_snapshot.to_dict() or {}
            existing_company_id = user_data.get("company_id")

            if existing_company_id != company_id:
                raise RuntimeError(
                    "The user's company association is inconsistent. "
                    "Contact the administrator."
                )

            if not company_snapshot.exists or not member_snapshot.exists:
                raise RuntimeError(
                    "The company workspace or membership record is missing. "
                    "Contact the administrator."
                )

            company_data = company_snapshot.to_dict() or {}
            member_data = member_snapshot.to_dict() or {}

            if member_data.get("uid") != uid:
                raise PermissionError("Company membership could not be verified.")
            if str(member_data.get("email") or "").strip().lower() != email:
                raise PermissionError("Your company membership email does not match your verified account.")

            if member_data.get("status") != "active":
                raise PermissionError("Your company membership is not active.")

            if company_data.get("status") != "active":
                raise PermissionError("This company workspace is not active.")

            return {
                "company_id": company_id,
                "company_name": company_data.get("name", "Company"),
                "uid": uid,
                "email": email,
                "role": member_data.get("role", "member"),
                "existing": True,
            }

        # Do not overwrite unexpected existing records.
        if company_snapshot.exists or member_snapshot.exists:
            raise RuntimeError(
                "Company records already exist without a valid user profile. "
                "Administrator review is required."
            )

        timestamp = firestore.SERVER_TIMESTAMP

        transaction.create(
            company_ref,
            {
                "name": company_name,
                "owner_uid": uid,
                "status": "active",
                "created_at": timestamp,
                "updated_at": timestamp,
            },
        )

        transaction.create(
            member_ref,
            {
                "uid": uid,
                "email": email,
                "role": "owner",
                "status": "active",
                "created_at": timestamp,
            },
        )

        transaction.create(
            user_ref,
            {
                "uid": uid,
                "email": email,
                "company_id": company_id,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
        )

        return {
            "company_id": company_id,
            "company_name": company_name,
            "uid": uid,
            "email": email,
            "role": "owner",
            "existing": False,
        }

    return _create_or_retrieve(transaction)


def get_company_for_user(uid):
    """
    Resolve an authenticated user's company through Firestore.

    Never accept a company ID supplied by the browser or session state.
    """

    uid = _validate_uid(uid)
    client = get_firestore_client()

    user_snapshot = (
        client.collection("users")
        .document(uid)
        .get()
    )

    if not user_snapshot.exists:
        raise PermissionError("No company workspace is linked to this account.")

    user_data = user_snapshot.to_dict() or {}
    if user_data.get("uid") != uid:
        raise PermissionError("The account profile could not be verified.")
    company_id = user_data.get("company_id")

    if not company_id:
        raise PermissionError("Your account has no company association.")

    company_ref = client.collection("companies").document(company_id)
    member_ref = company_ref.collection("members").document(uid)

    # Fetch company and membership together to avoid two sequential
    # Firestore network round trips on every authenticated app rerun.
    snapshots = {
        snapshot.reference.path: snapshot
        for snapshot in client.get_all([company_ref, member_ref])
    }
    company_snapshot = snapshots.get(company_ref.path)
    member_snapshot = snapshots.get(member_ref.path)

    if (
        company_snapshot is None
        or member_snapshot is None
        or not company_snapshot.exists
        or not member_snapshot.exists
    ):
        raise PermissionError("Your company membership could not be verified.")

    company_data = company_snapshot.to_dict() or {}
    member_data = member_snapshot.to_dict() or {}

    if member_data.get("uid") != uid:
        raise PermissionError("Company membership could not be verified.")
    member_email = str(member_data.get("email") or "").strip().lower()
    if not member_email:
        raise PermissionError("Your company membership has no verified email.")
    if str(user_data.get("email") or "").strip().lower() != member_email:
        raise PermissionError("Your account and company membership emails do not match.")

    if member_data.get("status") != "active":
        raise PermissionError("Your company membership is not active.")

    if company_data.get("status") != "active":
        raise PermissionError("This company workspace is not active.")

    return {
        "company_id": company_id,
        "company_name": company_data.get("name", "Company"),
        "uid": uid,
        "email": member_email,
        "role": member_data.get("role", "member"),
    }


def _cloudflare_secret_box():
    """Return the configured Fernet box for encrypting per-company integration secrets."""
    import streamlit as st
    from cryptography.fernet import Fernet

    try:
        key = str(st.secrets["cloudflare"]["encryption_key"]).strip()
    except Exception as exc:
        raise RuntimeError("Cloudflare integration encryption is not configured.") from exc
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError("Cloudflare integration encryption key is invalid.") from exc


def get_cloudflare_jira_credentials(uid):
    """Return this verified company's encrypted-at-rest Cloudflare tenant credentials."""
    membership = get_company_for_user(uid)
    if membership.get("role") not in {"owner", "admin"}:
        raise PermissionError("Only a company owner or administrator can access Jira integration settings.")
    from seepsight.firestore_db import get_firestore_client

    ref = (
        get_firestore_client()
        .collection("companies").document(membership["company_id"])
        .collection("integrations").document("cloudflare_jira")
    )
    snapshot = ref.get()
    if not snapshot.exists:
        return None
    data = snapshot.to_dict() or {}
    tenant_id = data.get("tenant_id")
    encrypted_secret = data.get("encrypted_hub_secret")
    if not isinstance(tenant_id, str) or not tenant_id or not isinstance(encrypted_secret, str):
        raise RuntimeError("Saved Cloudflare integration settings are incomplete.")
    try:
        secret = _cloudflare_secret_box().decrypt(encrypted_secret.encode("utf-8")).decode("utf-8")
    except Exception as exc:
        raise RuntimeError("Saved Cloudflare integration credentials could not be decrypted.") from exc
    return {"tenant_id": tenant_id, "hub_secret": secret}


def save_cloudflare_jira_credentials(uid, tenant_id, hub_secret):
    """Store a company's Cloudflare tenant secret encrypted in its private Firestore record."""
    membership = get_company_for_user(uid)
    if membership.get("role") not in {"owner", "admin"}:
        raise PermissionError("Only a company owner or administrator can configure Jira integration.")
    if not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 128:
        raise ValueError("A valid Cloudflare tenant ID is required.")
    if not isinstance(hub_secret, str) or len(hub_secret) < 32 or len(hub_secret) > 200:
        raise ValueError("A valid Cloudflare Hub credential is required.")
    from seepsight.firestore_db import get_firestore_client
    from firebase_admin import firestore

    encrypted = _cloudflare_secret_box().encrypt(hub_secret.encode("utf-8")).decode("utf-8")
    ref = (
        get_firestore_client()
        .collection("companies").document(membership["company_id"])
        .collection("integrations").document("cloudflare_jira")
    )
    ref.set({
        "tenant_id": tenant_id.strip(),
        "encrypted_hub_secret": encrypted,
        "provider": "cloudflare",
        "status": "active",
        "updated_at": firestore.SERVER_TIMESTAMP,
    }, merge=True)
    return {"tenant_id": tenant_id.strip(), "status": "active"}
