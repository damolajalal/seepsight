"""Evidence-based supplier alternative coverage; never equates history with qualification."""
import pandas as pd


def _value(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _frame(value):
    return value if isinstance(value, pd.DataFrame) else pd.DataFrame()


def _date(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed


def analyse_supplier_alternative_coverage(orders=None, quotations=None, products=None, suppliers=None):
    """Find observed alternate sources by exact product ID from POs and quotations."""
    orders, quotations, products, suppliers = map(_frame, (orders, quotations, products, suppliers))
    evidence = {}
    excluded = {"purchase_orders": 0, "quotations": 0}
    required_order = {"po_id", "supplier_id", "product_id"}
    required_quote = {"quote_id", "supplier_id", "product_id"}
    if not (required_order & set(orders.columns)) == required_order:
        orders = pd.DataFrame()
    if not (required_quote & set(quotations.columns)) == required_quote:
        quotations = pd.DataFrame()

    def add(product_id, supplier_id, supplier_name, source, record_id, date, status=""):
        key = product_id.casefold()
        supplier_key = supplier_id.casefold()
        if not key or not supplier_key:
            return False
        product = evidence.setdefault(key, {"product_id": product_id, "suppliers": {}})
        supplier = product["suppliers"].setdefault(supplier_key, {
            "supplier_id": supplier_id, "supplier": supplier_name or supplier_id,
            "purchase_order_ids": set(), "quote_ids": set(),
            "latest_purchase_date": None, "latest_quote_date": None,
            "recorded_supplier_status": status or None,
        })
        if supplier_name and supplier["supplier"] == supplier_id:
            supplier["supplier"] = supplier_name
        if status:
            supplier["recorded_supplier_status"] = status
        parsed = _date(date)
        if source == "purchase_order":
            supplier["purchase_order_ids"].add(record_id)
            if parsed is not None and (supplier["latest_purchase_date"] is None or parsed > supplier["latest_purchase_date"]):
                supplier["latest_purchase_date"] = parsed
        else:
            supplier["quote_ids"].add(record_id)
            if parsed is not None and (supplier["latest_quote_date"] is None or parsed > supplier["latest_quote_date"]):
                supplier["latest_quote_date"] = parsed
        return True

    if not orders.empty:
        seen = set()
        for _, row in orders.iterrows():
            po, sid, pid = (_value(row.get(k)) for k in ("po_id", "supplier_id", "product_id"))
            key = (po.casefold(), sid.casefold(), pid.casefold())
            if not all(key) or key in seen:
                excluded["purchase_orders"] += 1
                continue
            seen.add(key)
            add(pid, sid, _value(row.get("supplier")), "purchase_order", po, row.get("po_date"))
    if not quotations.empty:
        seen = set()
        for _, row in quotations.iterrows():
            qid, sid, pid = (_value(row.get(k)) for k in ("quote_id", "supplier_id", "product_id"))
            status = _value(row.get("quote_status")).casefold()
            if status in {"withdrawn", "cancelled", "canceled", "declined", "rejected", "void"}:
                excluded["quotations"] += 1
                continue
            key = (qid.casefold(), sid.casefold(), pid.casefold())
            if not all(key) or key in seen:
                excluded["quotations"] += 1
                continue
            seen.add(key)
            add(pid, sid, _value(row.get("supplier")), "quotation", qid, row.get("quote_date"))

    preferred = {}
    if not products.empty and {"product_id", "preferred_supplier_id"}.issubset(products.columns):
        for _, row in products.iterrows():
            pid, sid = _value(row.get("product_id")), _value(row.get("preferred_supplier_id"))
            if pid and sid:
                preferred[pid.casefold()] = {
                    "supplier_id": sid, "product": _value(row.get("product")) or pid,
                    "unit_of_measure": _value(row.get("unit_of_measure")),
                    "product_status": _value(row.get("product_status")),
                }
    supplier_status = {}
    if not suppliers.empty and {"supplier_id", "supplier_status"}.issubset(suppliers.columns):
        for _, row in suppliers.iterrows():
            sid = _value(row.get("supplier_id"))
            if sid:
                supplier_status[sid.casefold()] = _value(row.get("supplier_status"))

    results = []
    product_keys = set(evidence) | set(preferred)
    for key in sorted(product_keys):
        product_evidence = evidence.get(key, {"product_id": preferred.get(key, {}).get("product_id", key), "suppliers": {}})
        master = preferred.get(key, {})
        preferred_id = master.get("supplier_id", "")
        candidates = []
        observed_suppliers = []
        for supplier in product_evidence["suppliers"].values():
            sid = supplier["supplier_id"]
            po_ids, quote_ids = supplier["purchase_order_ids"], supplier["quote_ids"]
            status = supplier_status.get(sid.casefold()) or supplier["recorded_supplier_status"]
            observed = {
                "supplier_id": sid, "supplier": supplier["supplier"],
                "evidence": "Historical purchases and quotations" if po_ids and quote_ids
                    else "Historical purchases" if po_ids else "Quotation records only",
                "purchase_order_count": len(po_ids), "quote_count": len(quote_ids),
                "purchase_order_ids": sorted(po_ids)[:20], "quote_ids": sorted(quote_ids)[:20],
                "latest_purchase_date": supplier["latest_purchase_date"].strftime("%Y-%m-%d") if supplier["latest_purchase_date"] is not None else None,
                "latest_quote_date": supplier["latest_quote_date"].strftime("%Y-%m-%d") if supplier["latest_quote_date"] is not None else None,
                "recorded_supplier_status": status or None,
            }
            observed_suppliers.append(observed)
            if preferred_id and sid.casefold() != preferred_id.casefold():
                candidates.append(observed)
        observed_suppliers.sort(key=lambda item: (-item["purchase_order_count"], -item["quote_count"], item["supplier"].casefold()))
        candidates.sort(key=lambda item: (-item["purchase_order_count"], -item["quote_count"], item["supplier"].casefold()))
        results.append({
            "product_id": product_evidence["product_id"],
            "product": master.get("product", product_evidence["product_id"]),
            "unit_of_measure": master.get("unit_of_measure") or None,
            "product_status": master.get("product_status") or None,
            "preferred_supplier_id": preferred_id or None,
            "preferred_supplier_observed": any(
                s["supplier_id"].casefold() == preferred_id.casefold()
                for s in product_evidence["suppliers"].values()
            ) if preferred_id else None,
            "observed_supplier_count": len(observed_suppliers),
            "observed_suppliers": observed_suppliers,
            "alternative_count": len(candidates) if preferred_id else None,
            "alternatives": candidates if preferred_id else [],
            "coverage_status": "Observed alternative suppliers" if candidates
                else "No alternative supplier evidence found" if preferred_id
                else "Preferred supplier and alternatives not established",
        })
    return {
        "status": "success" if results else "insufficient_data",
        "products": results, "product_count": len(results),
        "products_with_alternatives": sum(bool(row["alternative_count"]) for row in results),
        "excluded_rows": excluded,
        "source_rows": {"purchase_orders": len(orders), "quotations": len(quotations)},
        "limitations": [
            "An observed purchase or quotation is evidence of prior interaction, not proof of current availability, qualification, capacity or willingness to supply.",
            "No alternative is inferred from supplier name similarity or product description; product IDs must match exactly.",
            "No product substitution, specification equivalence, unit conversion or currency conversion is inferred.",
            "Supplier status is displayed only when a supplier register provides it; missing status is not treated as active.",
            "Historical purchase and quote dates do not establish present-day lead time or stock availability.",
        ],
    }


def format_supplier_alternative_coverage(result):
    if not isinstance(result, dict) or result.get("status") != "success":
        return "Supplier alternative coverage is inconclusive: company product, purchase-order or quotation evidence is not available."
    lines = [
        "## Supplier alternative coverage",
        f"- Products reviewed: {result['product_count']}; products with observed alternative supplier evidence: {result['products_with_alternatives']}.",
    ]
    for product in result["products"][:40]:
        lines.append(
            f"- **{product['product']}** (product ID {product['product_id']}): "
            f"{product['coverage_status']}; preferred supplier ID: {product['preferred_supplier_id'] or 'not recorded'}."
        )
        if not product["preferred_supplier_id"]:
            lines.append(f"  - Preferred supplier is not recorded; {product['observed_supplier_count']} supplier(s) have historical interaction evidence, but alternative status cannot be determined.")
        for supplier in product["alternatives"][:10]:
            status = supplier["recorded_supplier_status"] or "status not recorded"
            lines.append(
                f"  - {supplier['supplier']} ({supplier['supplier_id']}): {supplier['evidence']}; "
                f"{supplier['purchase_order_count']} POs, {supplier['quote_count']} quotes; "
                f"{status}; latest purchase {supplier['latest_purchase_date'] or 'not dated'}; "
                f"latest quote {supplier['latest_quote_date'] or 'not dated'}."
            )
        if not product["alternatives"]:
            lines.append("  - No alternative supplier was evidenced in the available records.")
    lines.append(
        "Observed historical suppliers are leads for due diligence, not confirmed qualified or available alternatives. "
        "Verify specifications, capacity, current status, pricing, lead time, compliance and contractual terms before switching."
    )
    return "\n".join(lines)
