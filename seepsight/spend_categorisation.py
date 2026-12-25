"""Transparent spend categorisation with explicit-source precedence.

Existing source categories are retained. Keyword rules provide review suggestions,
not authoritative accounting classifications. Ambiguous rows remain uncategorised.
"""
import re
import pandas as pd

_RULES = [
    ("IT & technology", ("laptop","computer","software","license","licence","server","network","printer","toner","hardware","cloud service")),
    ("Facilities & utilities", ("electricity","generator","diesel","fuel","water","rent","maintenance","cleaning","security","facility")),
    ("Transport & logistics", ("freight","shipping","courier","haulage","transport","logistics","delivery","vehicle","tyre","tire")),
    ("Office & administration", ("stationery","paper","pen","office supply","office supplies","ink","envelope","furniture")),
    ("Professional services", ("consultancy","consulting","legal service","audit service","accounting service","training","recruitment")),
    ("Medical & healthcare", ("medical","medicine","pharmaceutical","drug","surgical","clinical","hospital","diagnostic")),
    ("Construction & engineering", ("cement","steel","concrete","construction","engineering","plumbing","electrical installation")),
    ("Food & catering", ("food","catering","meal","rice","beans","flour","beverage","drinking water")),
    ("Packaging & materials", ("packaging","carton","bottle","label","plastic film","pallet")),
    ("Production & raw materials", ("raw material","resin","chemical","fabric","textile","timber","metal sheet")),
]


def _clean(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def categorise_spend(purchase_orders):
    if not isinstance(purchase_orders,pd.DataFrame):
        raise TypeError("purchase_orders must be a DataFrame.")
    output_cols=["po_id","supplier","description","category","category_source","confidence","review_status","amount","currency"]
    empty=pd.DataFrame(columns=output_cols)
    if purchase_orders.empty:
        return {"status":"insufficient_data","rows":empty,"summary":pd.DataFrame(),"unresolved_rows":0,
                "limitations":["No purchase-order rows are available."]}
    po_col=next((c for c in ("po_id","order_id","purchase_order_id") if c in purchase_orders.columns),None)
    if not po_col:
        return {"status":"insufficient_data","rows":empty,"summary":pd.DataFrame(),"unresolved_rows":len(purchase_orders),
                "limitations":["A stable purchase-order identifier is required."]}
    category_col=next((c for c in ("category","spend_category","commodity","commodity_group","product_category") if c in purchase_orders.columns),None)
    desc_cols=[c for c in ("product","item","description","product_description","item_description","service_description") if c in purchase_orders.columns]
    amount_col=next((c for c in ("po_total_amount","po_total","total_amount","order_value","amount","spend") if c in purchase_orders.columns),None)
    currency_col=next((c for c in ("currency","currency_code") if c in purchase_orders.columns),None)
    supplier_col=next((c for c in ("supplier","supplier_name","vendor") if c in purchase_orders.columns),None)
    rows=[]
    unresolved=0
    for index,source in purchase_orders.iterrows():
        po_id=_clean(source.get(po_col))
        if not po_id:
            unresolved+=1
            continue
        source_category=_clean(source.get(category_col)) if category_col else ""
        description=" ".join(filter(None,(_clean(source.get(c)) for c in desc_cols)))
        category,method,confidence,status=("Uncategorised","none",0.0,"Needs review")
        if source_category:
            category,method,confidence,status=source_category,"source",1.0,"Source category retained"
        else:
            normal=re.sub(r"[^a-z0-9]+"," ",description.casefold()).strip()
            matches=[]
            for label,terms in _RULES:
                if any(re.search(r"(?<![a-z0-9])"+re.escape(term)+r"(?![a-z0-9])",normal) for term in terms):
                    matches.append(label)
            if len(matches)==1:
                category,method,confidence,status=matches[0],"keyword_suggestion",0.65,"Suggested — confirm category"
            elif len(matches)>1:
                category,method,confidence,status="Uncategorised","ambiguous_keyword_match",0.0,"Needs review — multiple categories"
        amount=None
        if amount_col:
            numeric=pd.to_numeric(pd.Series([source.get(amount_col)]),errors="coerce").iloc[0]
            if pd.notna(numeric) and float(numeric)>0 and pd.Series([numeric]).map(lambda x: __import__("math").isfinite(float(x))).iloc[0]:
                amount=float(numeric)
        rows.append({
            "po_id":po_id,"supplier":_clean(source.get(supplier_col)) if supplier_col else "",
            "description":description,"category":category,"category_source":method,
            "confidence":confidence,"review_status":status,"amount":amount,
            "currency":_clean(source.get(currency_col)).upper() if currency_col else "",
        })
    classified=pd.DataFrame(rows,columns=output_cols)
    if classified.empty:
        summary=pd.DataFrame()
    else:
        # Keep currency separate; do not add incomparable currencies.
        valued=classified[classified["amount"].notna() & classified["currency"].ne("")]
        summary=(valued.groupby(["category","currency"],dropna=False)
                 .agg(order_count=("po_id","nunique"),recorded_order_value=("amount","sum"))
                 .reset_index().sort_values(["currency","recorded_order_value"],ascending=[True,False]))
    unresolved += int((classified["category"]=="Uncategorised").sum()) if not classified.empty else 0
    return {"status":"success" if not classified.empty else "insufficient_data",
            "rows":classified,"summary":summary,"unresolved_rows":unresolved,
            "limitations":[
                "Existing source categories are retained as supplied and are not independently validated.",
                "Keyword-derived categories are suggestions requiring human confirmation.",
                "Ambiguous and unmatched descriptions remain uncategorised.",
                "Order values are grouped by currency; currencies are never converted or combined.",
                "A purchase-order value is spend context, not savings, leakage or financial exposure.",
                "No accounting, tax or regulatory classification is asserted.",
            ]}


def format_spend_categories(result):
    if not isinstance(result,dict): return "Spend categorisation is unavailable."
    rows=result.get("rows")
    if not isinstance(rows,pd.DataFrame) or rows.empty:
        return "Spend categorisation is inconclusive: stable purchase-order identifiers and usable records are required."
    source=int((rows["category_source"]=="source").sum())
    suggested=int((rows["category_source"]=="keyword_suggestion").sum())
    uncategorised=int(rows["category"].eq("Uncategorised").sum())
    lines=["## Spend categorisation review",
           f"- Purchase orders classified or reviewed: {len(rows)}.",
           f"- Existing source categories retained: {source}.",
           f"- Keyword-based suggestions requiring confirmation: {suggested}.",
           f"- Uncategorised or ambiguous orders: {uncategorised}."]
    summary=result.get("summary")
    if isinstance(summary,pd.DataFrame) and not summary.empty:
        lines.append("Recorded order value is shown separately by currency:")
        for _,row in summary.head(30).iterrows():
            lines.append(f"- {row['category']} ({row['currency']}): {row['order_count']} orders; {row['recorded_order_value']:,.2f} recorded order value.")
    lines.extend(result.get("limitations") or [])
    return "\n".join(lines)
