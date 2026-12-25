"""Aggregate requisition demand for evidence-based buying coordination.

This module aggregates recorded requisition lines; it does not forecast demand,
recommend a purchase, or infer savings. Missing identifiers, dates, quantities
or units remain unresolved rather than being estimated.
"""
import pandas as pd


def aggregate_requisition_demand(requisitions, period="Monthly"):
    if not isinstance(requisitions,pd.DataFrame):
        raise TypeError("requisitions must be a DataFrame.")
    mode=str(period or "Monthly").strip().casefold()
    if mode not in {"monthly","weekly"}:
        raise ValueError("period must be 'Monthly' or 'Weekly'.")
    columns=["item_id","item","unit_of_measure","location","period","requisition_count",
             "line_count","requested_quantity","requisition_ids","source_rows","currency",
             "evidence"]
    empty=pd.DataFrame(columns=columns)
    required={"requisition_id","request_date","requested_qty","unit_of_measure"}
    item_col=next((c for c in ("item_id","product_id","sku","item_code") if c in requisitions.columns),None)
    if requisitions.empty or not required.issubset(requisitions.columns) or not item_col:
        return {"status":"insufficient_data","aggregates":empty,"unresolved_rows":len(requisitions),
                "limitations":["Requires requisition ID, request date, item identifier, requested quantity and unit of measure."]}
    work=requisitions.copy()
    work["_item_key"]=work[item_col].astype("string").str.strip()
    work["_unit_key"]=work["unit_of_measure"].astype("string").str.strip().str.casefold()
    work["_requisition_key"]=work["requisition_id"].astype("string").str.strip()
    work["_date"]=pd.to_datetime(work["request_date"],errors="coerce")
    work["_quantity"]=pd.to_numeric(work["requested_qty"],errors="coerce")
    valid=(work["_item_key"].notna() & work["_item_key"].ne("")
           & work["_unit_key"].notna() & work["_unit_key"].ne("")
           & work["_requisition_key"].notna() & work["_requisition_key"].ne("")
           & work["_date"].notna() & work["_quantity"].notna() & work["_quantity"].gt(0))
    # Repeated identical requisition-line IDs cannot be counted twice. When
    # line IDs exist, ambiguous duplicates are excluded; otherwise each row
    # is retained as a source line and exposed in the evidence count.
    line_col=next((c for c in ("requisition_line_id","line_id","request_line_id") if c in work.columns),None)
    if line_col:
        line_ids=work[line_col].astype("string").str.strip()
        duplicate_line=valid & line_ids.notna() & line_ids.ne("") & line_ids.duplicated(keep=False)
        valid &= ~duplicate_line
    work=work.loc[valid].copy()
    if work.empty:
        return {"status":"insufficient_data","aggregates":empty,"unresolved_rows":len(requisitions),
                "limitations":["No requisition lines have complete, valid item, date, quantity and unit evidence."]}
    if mode=="monthly":
        work["_period"]=work["_date"].dt.to_period("M").astype(str)
    else:
        work["_period"]=work["_date"].dt.to_period("W-SUN").apply(lambda p:p.start_time.strftime("%Y-%m-%d"))
    location_col=next((c for c in ("delivery_location","location","branch_id","branch","warehouse") if c in work.columns),None)
    currency_col="currency" if "currency" in work.columns else None
    work["_location"]=work[location_col].astype("string").str.strip().fillna("") if location_col else ""
    work["_currency"]=work[currency_col].astype("string").str.strip().str.upper().fillna("") if currency_col else ""
    keys=["_item_key","_unit_key","_location","_period","_currency"]
    rows=[]
    for key,group in work.groupby(keys,dropna=False,sort=True):
        item=group.iloc[0]
        item_label=item.get("item")
        if item_label is None or pd.isna(item_label) or not str(item_label).strip():
            item_label=item.get("product")
        if item_label is None or pd.isna(item_label) or not str(item_label).strip():
            item_label=key[0]
        ids=sorted(set(group["_requisition_key"].astype(str)))
        rows.append({
            "item_id":str(key[0]),"item":str(item_label),
            "unit_of_measure":str(item["unit_of_measure"]).strip(),
            "location":str(key[2]) or "Not recorded","period":str(key[3]),
            "requisition_count":len(ids),"line_count":len(group),
            "requested_quantity":float(group["_quantity"].sum()),
            "requisition_ids":ids,"source_rows":[str(x) for x in group.index],
            "currency":str(key[4]) or "Not applicable/not recorded",
            "evidence":"Sum of valid requested quantities from the listed requisition lines; grouped by exact item, unit, location, period and currency context.",
        })
    result=pd.DataFrame(rows,columns=columns)
    unresolved=int(len(requisitions)-len(work))
    return {"status":"success" if not result.empty else "insufficient_data",
            "aggregates":result,"unresolved_rows":unresolved,
            "limitations":[
                "This is recorded requisition demand, not a forecast or confirmed purchase commitment.",
                "Quantities are never combined across different items, units, locations, periods or recorded currencies.",
                "Missing location is kept in a separate not-recorded group.",
                "Duplicate identified requisition-line IDs are excluded as ambiguous.",
                "No savings, price benefit or procurement authority is inferred.",
            ]}


def format_requisition_demand(result):
    if not isinstance(result,dict): return "Demand aggregation is unavailable."
    frame=result.get("aggregates")
    if not isinstance(frame,pd.DataFrame) or frame.empty:
        return "Demand aggregation is inconclusive: the available requisition lines do not contain the required item, date, quantity and unit evidence."
    lines=["## Recorded requisition demand aggregation",f"- Comparable item/location/period groups: {len(frame)}."]
    for _,row in frame.head(40).iterrows():
        lines.append(f"- {row['item']} ({row['item_id']}): {row['requested_quantity']:,.2f} {row['unit_of_measure']} across {row['requisition_count']} requisitions / {row['line_count']} lines, period {row['period']}, location {row['location']}. Requisition IDs: {', '.join(row['requisition_ids'])}.")
    lines.append(f"- Unresolved source rows: {result.get('unresolved_rows',0)}.")
    lines.extend(result.get("limitations") or [])
    return "\n".join(lines)
