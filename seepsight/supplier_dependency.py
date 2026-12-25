"""Supplier spend concentration indicators; not a standalone supplier-risk verdict."""
import pandas as pd


def analyse_supplier_dependency(orders):
    if not isinstance(orders,pd.DataFrame):
        raise TypeError("orders must be a pandas DataFrame.")
    output_columns=["currency","supplier_id","supplier","po_count","recorded_spend","spend_share","concentration_band"]
    empty=pd.DataFrame(columns=output_columns)
    required={"po_id","supplier_id","currency","po_total_amount"}
    missing=sorted(required-set(orders.columns))
    if orders.empty or missing:
        return {"status":"insufficient_data","supplier_shares":empty,"currency_summary":pd.DataFrame(),
                "source_rows":len(orders),"included_rows":0,"excluded_rows":len(orders),
                "missing_fields":missing,"limitations":[
                    "A stable PO ID, supplier ID, currency and recorded PO total are required.",
                    "Supplier count alone is not treated as evidence of spend dependency."
                ]}
    frame=orders.copy()
    frame["_po"]=frame["po_id"].astype("string").str.strip()
    frame["_supplier_id"]=frame["supplier_id"].astype("string").str.strip()
    frame["_currency"]=frame["currency"].astype("string").str.strip().str.upper()
    frame["_amount"]=pd.to_numeric(frame["po_total_amount"],errors="coerce")
    valid=(frame["_po"].notna()&frame["_po"].ne("")&
           frame["_supplier_id"].notna()&frame["_supplier_id"].ne("")&
           frame["_currency"].notna()&frame["_currency"].ne("")&
           frame["_amount"].notna()&frame["_amount"].gt(0))
    frame=frame.loc[valid].copy()
    duplicate=frame.duplicated(["_currency","_po"],keep=False)
    duplicate_count=int(duplicate.sum())
    frame=frame.loc[~duplicate].copy()
    excluded=len(orders)-len(frame)
    if frame.empty:
        return {"status":"insufficient_data","supplier_shares":empty,"currency_summary":pd.DataFrame(),
                "source_rows":len(orders),"included_rows":0,"excluded_rows":excluded,
                "missing_fields":[],"limitations":["No unambiguous positive PO values with supplier, currency and unique PO identifiers remain."]}
    if "supplier" in frame.columns:
        names=frame.groupby(["_currency","_supplier_id"])["supplier"].agg(
            lambda values: next((str(v).strip() for v in values if pd.notna(v) and str(v).strip()),""))
    else:
        names=pd.Series(dtype="object")
    grouped=frame.groupby(["_currency","_supplier_id"],dropna=False).agg(
        po_count=("_po","nunique"),recorded_spend=("_amount","sum")).reset_index()
    grouped["total_currency_spend"]=grouped.groupby("_currency")["recorded_spend"].transform("sum")
    grouped["spend_share"]=grouped["recorded_spend"]/grouped["total_currency_spend"]
    grouped["supplier"]=grouped.apply(lambda r:names.get((r["_currency"],r["_supplier_id"]),"") or r["_supplier_id"],axis=1)
    grouped["concentration_band"]=grouped["spend_share"].map(
        lambda x:"High concentration indicator" if x>=0.50 else "Material concentration indicator" if x>=0.30 else "Below review threshold")
    grouped=grouped.rename(columns={"_currency":"currency","_supplier_id":"supplier_id"})
    grouped=grouped[output_columns].sort_values(["currency","spend_share"],ascending=[True,False]).reset_index(drop=True)
    summaries=[]
    for currency,group in grouped.groupby("currency",sort=True):
        shares=group["spend_share"]
        hhi=float((shares.pow(2)).sum()*10000)
        top=group.iloc[0]
        summaries.append({"currency":currency,"supplier_count":int(len(group)),
            "recorded_spend":float(group["recorded_spend"].sum()),
            "top_supplier_id":str(top["supplier_id"]),"top_supplier":str(top["supplier"]),
            "top_supplier_share":float(top["spend_share"]),
            "top_three_share":float(shares.head(3).sum()),
            "hhi":hhi,"effective_supplier_count":float(10000/hhi) if hhi>0 else None,
            "concentration_assessment":"High concentration indicator" if top["spend_share"]>=0.50 else "Material concentration indicator" if top["spend_share"]>=0.30 else "No single-supplier threshold reached"})
    return {"status":"success","supplier_shares":grouped,"currency_summary":pd.DataFrame(summaries),
            "source_rows":len(orders),"included_rows":len(frame),"excluded_rows":excluded,
            "missing_fields":[],"duplicate_po_rows_excluded":duplicate_count,
            "limitations":[
                "Spend concentration is a dependency indicator, not proof of supplier failure, poor performance or an inability to switch.",
                "Each currency is assessed separately; no exchange-rate conversion or cross-currency total is calculated.",
                "Only positive recorded PO totals with unique PO IDs and supplier IDs are included; excluded rows reduce coverage.",
                "The 30% and 50% bands are screening thresholds, not legal, regulatory or industry standards.",
                "The calculation does not establish market alternatives, contract lock-in, capacity, criticality or replacement lead time.",
                "Historical purchase mix may not represent future demand or current supplier availability."
            ]}


def format_supplier_dependency(result):
    if not isinstance(result,dict) or result.get("status")!="success":
        missing=(result or {}).get("missing_fields",[])
        return "Supplier dependency analysis is inconclusive. Required fields: "+", ".join(missing)+"."
    lines=["## Supplier spend concentration review"]
    for _,row in result["currency_summary"].iterrows():
        lines.append(f"- {row['currency']}: {row['supplier_count']} suppliers; recorded spend {row['recorded_spend']:,.2f}; largest supplier {row['top_supplier']} ({row['top_supplier_share']:.1%}); top three {row['top_three_share']:.1%}; HHI {row['hhi']:.0f}. {row['concentration_assessment']}.")
    lines.append(f"- Included {result['included_rows']} unique purchase orders; excluded {result['excluded_rows']} source rows.")
    lines.extend("- "+item for item in result.get("limitations",[]))
    return "\n".join(lines)
