"""Conservative maverick-spend review from explicit procurement policy evidence."""
import pandas as pd

_NON_APPROVED = {"unapproved", "not approved", "inactive", "suspended", "blocked", "blacklisted", "rejected", "terminated", "disabled"}
_APPROVED = {"approved", "active", "preferred", "authorised", "authorized"}


def _text(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def analyse_maverick_spend(purchase_orders, suppliers=None, contracts=None, *, contract_register_complete=False):
    """Flag explicit supplier-status exceptions and explicit contract-policy mismatches."""
    if not isinstance(purchase_orders, pd.DataFrame):
        raise TypeError("purchase_orders must be a DataFrame.")
    if not isinstance(contract_register_complete, bool):
        raise TypeError("contract_register_complete must be a boolean.")
    suppliers = suppliers if isinstance(suppliers, pd.DataFrame) else pd.DataFrame()
    contracts = contracts if isinstance(contracts, pd.DataFrame) else pd.DataFrame()
    columns = ["control", "po_id", "supplier_id", "supplier", "reason", "contract_id", "source_row", "evidence"]
    empty = pd.DataFrame(columns=columns)
    if purchase_orders.empty or not {"po_id", "supplier_id"}.issubset(purchase_orders.columns):
        return {"status":"insufficient_data","candidates":empty,"candidate_count":0,
                "insufficient_reasons":["Purchase orders need populated rows and exact po_id and supplier_id fields."]}
    supplier_map, supplier_conflicts = {}, set()
    if {"supplier_id","supplier_status"}.issubset(suppliers.columns):
        for _, row in suppliers.iterrows():
            sid, status = _text(row.get("supplier_id")), _text(row.get("supplier_status")).casefold()
            if not sid: continue
            if sid in supplier_map and supplier_map[sid] != status: supplier_conflicts.add(sid)
            else: supplier_map[sid] = status
    contract_map, contract_conflicts = {}, set()
    if {"contract_id","supplier_id"}.issubset(contracts.columns):
        for _, row in contracts.iterrows():
            cid, sid = _text(row.get("contract_id")), _text(row.get("supplier_id"))
            if not cid: continue
            if cid in contract_map and contract_map[cid] != sid: contract_conflicts.add(cid)
            else: contract_map[cid] = sid
    candidates, unresolved = [], []
    for index, po in purchase_orders.iterrows():
        po_id, sid = _text(po.get("po_id")), _text(po.get("supplier_id"))
        name, cid = _text(po.get("supplier")), _text(po.get("contract_id"))
        if not po_id or not sid:
            unresolved.append(f"Source row {index}: PO or supplier ID missing; policy status cannot be assessed.")
            continue
        if sid in supplier_conflicts:
            unresolved.append(f"PO {po_id}: conflicting supplier-master statuses for {sid}.")
        else:
            status = supplier_map.get(sid, "")
            if status in _NON_APPROVED:
                candidates.append({"control":"Maverick spend review","po_id":po_id,"supplier_id":sid,
                    "supplier":name or sid,"reason":"Supplier master explicitly records a non-approved status.",
                    "contract_id":cid or None,"source_row":str(index),
                    "evidence":f"PO {po_id}; supplier ID {sid}; recorded status {status}. Verify effective date and purchase authorisation."})
            elif status and status not in _APPROVED:
                unresolved.append(f"PO {po_id}: supplier status '{status}' is unrecognised.")
        required = po.get("contract_required") is True or _text(po.get("contract_required")).casefold() in {"true","yes","1","required"}
        if not required: continue
        if not contract_register_complete:
            unresolved.append(f"PO {po_id}: contract required, but register completeness is not confirmed.")
        elif not cid:
            candidates.append({"control":"Maverick spend review","po_id":po_id,"supplier_id":sid,
                "supplier":name or sid,"reason":"PO explicitly requires a contract but has no contract reference.",
                "contract_id":None,"source_row":str(index),
                "evidence":f"PO {po_id}; supplier ID {sid}; contract_required=true; contract register declared complete."})
        elif cid in contract_conflicts:
            unresolved.append(f"PO {po_id}: contract {cid} maps to conflicting supplier IDs.")
        elif cid not in contract_map:
            candidates.append({"control":"Maverick spend review","po_id":po_id,"supplier_id":sid,
                "supplier":name or sid,"reason":"Required contract reference is absent from the declared complete register.",
                "contract_id":cid,"source_row":str(index),
                "evidence":f"PO {po_id}; supplier ID {sid}; contract ID {cid}; register declared complete."})
        elif contract_map[cid] != sid:
            candidates.append({"control":"Maverick spend review","po_id":po_id,"supplier_id":sid,
                "supplier":name or sid,"reason":"Contract reference belongs to a different supplier ID.",
                "contract_id":cid,"source_row":str(index),
                "evidence":f"PO {po_id} supplier {sid}; contract {cid} supplier {contract_map[cid]}."})
    frame = pd.DataFrame(candidates, columns=columns)
    return {"status":"success" if not frame.empty else ("insufficient_data" if unresolved else "no_supported_exceptions"),
            "candidates":frame,"candidate_count":len(frame),"insufficient_reasons":unresolved,
            "limitations":["A candidate is a policy-review signal, not proof of misconduct.",
            "No missing contract is flagged unless the PO explicitly requires one and register completeness is confirmed.",
            "Missing or ambiguous source data remains unresolved, not compliant.",
            "No financial exposure or savings is estimated."]}


def format_maverick_spend(result):
    if not isinstance(result, dict): return "Maverick-spend review is unavailable."
    frame = result.get("candidates")
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        message = "Maverick-spend review is inconclusive." if result.get("status") == "insufficient_data" else "No maverick-spend exception is supported by the available explicit policy evidence."
    else:
        lines = ["## Maverick-spend review candidates", f"- Review candidates: {len(frame)}."]
        for _, row in frame.head(30).iterrows():
            lines.append(f"- **{row['po_id']} · {row['supplier']} ({row['supplier_id']})**: {row['reason']} Evidence: {row['evidence']}")
        message = "\n".join(lines)
    unresolved = result.get("insufficient_reasons") or []
    if unresolved: message += "\n\nUnresolved evidence: " + " ".join(unresolved[:8])
    limits = result.get("limitations") or []
    if limits: message += "\n\nLimitations: " + " ".join(limits)
    return message
