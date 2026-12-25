"""Conservative duplicate-supplier screening; never merges or changes master records."""
import re
from collections import defaultdict
from difflib import SequenceMatcher

import pandas as pd


IDENTIFIER_FIELDS = (
    ("supplier_registration_id", "Company registration identifier"),
    ("supplier_tax_id", "Tax identifier"),
    ("supplier_email", "Business email"),
    ("supplier_phone", "Business phone"),
    ("supplier_bank_account", "Bank account identifier"),
)


def _clean(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _normal(value, field):
    value = _clean(value).casefold()
    if field in {"supplier_email"}:
        return re.sub(r"\s+", "", value)
    if field in {"supplier_phone", "supplier_bank_account", "supplier_registration_id", "supplier_tax_id"}:
        return re.sub(r"[^a-z0-9]", "", value)
    tokens = re.findall(r"[a-z0-9]+", value)
    while tokens and tokens[-1] in {"limited", "ltd", "llc", "inc", "incorporated", "plc", "corp", "corporation"}:
        tokens.pop()
    return " ".join(tokens)


def _pair(left, right, evidence, confidence, explanation):
    return {
        "supplier_id_a": left["supplier_id"],
        "supplier_a": left["supplier"],
        "supplier_id_b": right["supplier_id"],
        "supplier_b": right["supplier"],
        "match_confidence": confidence,
        "match_evidence": evidence,
        "explanation": explanation,
        "country_a": left["supplier_country"] or None,
        "country_b": right["supplier_country"] or None,
        "manual_review_required": True,
        "automatic_merge_performed": False,
    }


def detect_duplicate_suppliers(suppliers):
    if not isinstance(suppliers, pd.DataFrame):
        raise TypeError("suppliers must be a pandas DataFrame.")
    required = {"supplier_id", "supplier"}
    missing = sorted(required - set(suppliers.columns))
    if missing:
        return {
            "status": "insufficient_data", "candidates": [],
            "reason": "Supplier master requires: " + ", ".join(missing) + ".",
            "source_rows": len(suppliers), "supplier_count": 0,
        }
    records = {}
    duplicate_ids = []
    for _, row in suppliers.iterrows():
        sid = _clean(row.get("supplier_id"))
        name = _clean(row.get("supplier_legal_name")) or _clean(row.get("supplier"))
        if not sid or not name:
            continue
        key = sid.casefold()
        item = records.setdefault(key, {
            "supplier_id": sid, "supplier": name,
            "supplier_country": _normal(row.get("supplier_country"), "supplier_country"),
            "identifiers": {}, "raw_identifiers": {},
        })
        if item["supplier"] != name:
            duplicate_ids.append({
                "supplier_id": sid, "names": sorted({item["supplier"], name}),
                "issue": "One supplier ID is associated with conflicting names in the master data.",
            })
        for field, label in IDENTIFIER_FIELDS:
            value = _normal(row.get(field), field)
            if value:
                item["identifiers"].setdefault(field, set()).add(value)
                item["raw_identifiers"].setdefault(field, _clean(row.get(field)))
    rows = list(records.values())
    candidates = []
    strong_index = defaultdict(list)
    for row in rows:
        for field, label in IDENTIFIER_FIELDS:
            for value in row["identifiers"].get(field, set()):
                strong_index[(field, value)].append(row)
    seen = set()
    for (field, value), matches in strong_index.items():
        label = dict(IDENTIFIER_FIELDS)[field]
        distinct = {row["supplier_id"].casefold(): row for row in matches}
        if len(distinct) < 2:
            continue
        matched = list(distinct.values())
        for i in range(len(matched)):
            for j in range(i + 1, len(matched)):
                left, right = matched[i], matched[j]
                pair_key = tuple(sorted((left["supplier_id"].casefold(), right["supplier_id"].casefold())))
                if pair_key in seen:
                    existing = next((p for p in candidates if tuple(sorted((p["supplier_id_a"].casefold(), p["supplier_id_b"].casefold()))) == pair_key), None)
                    if existing and label not in existing["match_evidence"]:
                        existing["match_evidence"].append(label)
                    continue
                seen.add(pair_key)
                legal_identifier = field in {"supplier_registration_id", "supplier_tax_id"}
                confidence = "strong_identifier_match" if legal_identifier else "shared_business_detail_review"
                explanation = (
                    "Different supplier IDs share a normalized registration or tax identifier. "
                    "Confirm ownership and source accuracy before any master-data action."
                    if legal_identifier else
                    "Different supplier IDs share a contact or payment detail that may be legitimately shared. "
                    "Verify the legal entity independently before any master-data action."
                )
                candidates.append(_pair(left, right, [label], confidence, explanation))
    # Name similarity is only a low-confidence review lead, never a duplicate verdict.
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            left, right = rows[i], rows[j]
            pair_key = tuple(sorted((left["supplier_id"].casefold(), right["supplier_id"].casefold())))
            if pair_key in seen:
                continue
            name_a = _normal(left["supplier"], "name")
            name_b = _normal(right["supplier"], "name")
            if not name_a or not name_b:
                continue
            similarity = SequenceMatcher(None, name_a, name_b).ratio()
            same_country = bool(left["supplier_country"] and left["supplier_country"] == right["supplier_country"])
            exact_name = name_a == name_b
            # Conflicting formal registration/tax identifiers outweigh name similarity.
            conflicting_legal_id = any(
                left["identifiers"].get(field) and right["identifiers"].get(field)
                and left["identifiers"][field].isdisjoint(right["identifiers"][field])
                for field in ("supplier_registration_id", "supplier_tax_id")
            )
            if not conflicting_legal_id and (exact_name and same_country or similarity >= 0.94 and same_country):
                candidates.append(_pair(
                    left, right, ["Similar normalized supplier names", "Same recorded country"],
                    "name_similarity_review",
                    "Name and country similarity can arise from related companies, branches or trading names; independently verify registration details.",
                ))
    candidates.sort(key=lambda item: (item["match_confidence"] != "strong_identifier_match", item["supplier_a"].casefold(), item["supplier_b"].casefold()))
    return {
        "status": "success",
        "candidates": candidates,
        "candidate_count": len(candidates),
        "strong_identifier_matches": sum(row["match_confidence"] == "strong_identifier_match" for row in candidates),
        "shared_detail_reviews": sum(row["match_confidence"] == "shared_business_detail_review" for row in candidates),
        "name_similarity_reviews": sum(row["match_confidence"] == "name_similarity_review" for row in candidates),
        "supplier_count": len(rows),
        "source_rows": len(suppliers),
        "duplicate_supplier_id_conflicts": duplicate_ids,
        "limitations": [
            "A shared identifier is a review signal, not proof of fraud or proof that two supplier records should be merged.",
            "Name similarity alone is not a confirmed duplicate; related companies, branches and trading names may be legitimate.",
            "Missing identifiers are not treated as matching or as evidence that suppliers are distinct.",
            "No supplier record is merged, edited, deactivated, contacted or blocked.",
            "Sensitive identifier values are not displayed in the report; only the matching field category is named.",
        ],
    }


def format_duplicate_supplier_report(result):
    if not isinstance(result, dict) or result.get("status") != "success":
        reason = result.get("reason", "supplier master data is incomplete") if isinstance(result, dict) else "supplier master data is unavailable"
        return "Duplicate supplier screening is inconclusive: " + reason
    lines = [
        "## Duplicate supplier screening",
        f"- Supplier records reviewed: {result['supplier_count']}.",
        f"- Candidate pairs requiring manual review: {result['candidate_count']}.",
        f"- Shared registration/tax identifier pairs: {result['strong_identifier_matches']}; shared contact/payment detail reviews: {result.get('shared_detail_reviews', 0)}; name-similarity review pairs: {result['name_similarity_reviews']}.",
    ]
    for row in result["candidates"][:50]:
        lines.append(
            f"- **{row['supplier_a']}** ({row['supplier_id_a']}) ↔ "
            f"**{row['supplier_b']}** ({row['supplier_id_b']}): "
            f"{row['match_confidence']}; evidence: {', '.join(row['match_evidence'])}. "
            "Manual verification required."
        )
    for conflict in result["duplicate_supplier_id_conflicts"][:20]:
        lines.append(
            f"- Supplier ID {conflict['supplier_id']} has conflicting names: "
            f"{', '.join(conflict['names'])}. Review the source master record."
        )
    if not result["candidates"] and not result["duplicate_supplier_id_conflicts"]:
        lines.append("No duplicate candidates were identified from the available identifiers. Missing identity fields limit coverage; this is not proof that no duplicates exist.")
    lines.extend("- " + item for item in result["limitations"])
    return "\n".join(lines)
