"""Supplier payment and payable cashflow intelligence from explicit invoice evidence."""
import pandas as pd

_OPEN_STATUSES={"approved","posted","open","unpaid","partially paid","partially_paid","overdue","awaiting payment","awaiting_payment"}
_SETTLED_STATUSES={"completed","paid","settled","successful","success","processed","cleared"}


def analyse_supplier_cashflow(invoices, payments=None, as_of_date=None):
    if not isinstance(invoices,pd.DataFrame) or (payments is not None and not isinstance(payments,pd.DataFrame)):
        raise TypeError("invoices and payments must be DataFrames.")
    columns=["invoice_id","supplier_id","supplier","currency","invoice_date","due_date","invoice_amount","paid_amount","outstanding_amount","days_to_due","cashflow_status","evidence"]
    empty=pd.DataFrame(columns=columns)
    required={"invoice_id","invoice_amount","currency","due_date","invoice_status"}
    missing=sorted(required-set(invoices.columns))
    if invoices.empty or missing:
        return {"status":"insufficient_data","rows":empty,"summary":pd.DataFrame(),"unresolved_rows":len(invoices),
                "missing_fields":missing,"limitations":["Explicit invoice due dates, payable status, amount and currency are required. No payment terms or due dates are inferred."]}
    as_of=pd.Timestamp(as_of_date).normalize() if as_of_date is not None else pd.Timestamp.now(tz="UTC").tz_localize(None).normalize()
    inv=invoices.copy()
    inv["_id"]=inv["invoice_id"].astype("string").str.strip().str.casefold()
    inv["_amount"]=pd.to_numeric(inv["invoice_amount"],errors="coerce")
    inv["_due"]=pd.to_datetime(inv["due_date"],errors="coerce")
    inv["_status"]=inv["invoice_status"].astype("string").str.strip().str.casefold()
    inv["_currency"]=inv["currency"].astype("string").str.strip().str.upper()
    valid=inv["_id"].notna()&inv["_id"].ne("")&inv["_amount"].notna()&(inv["_amount"]>0)&inv["_due"].notna()&inv["_currency"].notna()&inv["_currency"].ne("")&inv["_status"].isin(_OPEN_STATUSES)
    inv=inv.loc[valid].copy()
    # Duplicate invoice identifiers are ambiguous and must not be summed or selected arbitrarily.
    dup=inv["_id"].duplicated(keep=False)
    unresolved=int(len(invoices)-len(inv)+dup.sum())
    inv=inv.loc[~dup].copy()
    paid_map={}
    if isinstance(payments,pd.DataFrame) and not payments.empty and {"invoice_id","payment_amount","currency"}.issubset(payments.columns):
        pay=payments.copy()
        pay["_id"]=pay["invoice_id"].astype("string").str.strip().str.casefold()
        pay["_amount"]=pd.to_numeric(pay["payment_amount"],errors="coerce")
        pay["_currency"]=pay["currency"].astype("string").str.strip().str.upper()
        if "payment_status" in pay:
            pay=pay.loc[pay["payment_status"].astype("string").str.strip().str.casefold().isin(_SETTLED_STATUSES)]
        else:
            pay=pay.iloc[0:0].copy()
        if "supplier_id" in inv.columns and "supplier_id" in pay.columns:
            pay["_supplier"]=pay["supplier_id"].astype("string").str.strip().str.casefold()
            inv["_supplier"]=inv["supplier_id"].astype("string").str.strip().str.casefold()
            keys=["_id","_currency","_supplier"]
        else:
            keys=["_id","_currency"]
        pay=pay.loc[pay["_id"].notna()&pay["_id"].ne("")&pay["_currency"].notna()&pay["_currency"].ne("")&pay["_amount"].notna()&(pay["_amount"]>=0)]
        # Only aggregate payment records when each invoice has a unique comparable key.
        if not pay.empty:
            paid_map={tuple(k if isinstance(k,tuple) else (k,)):float(v) for k,v in pay.groupby(keys,dropna=False)["_amount"].sum().items()}
    rows=[]
    for _,row in inv.iterrows():
        key=tuple(row.get(k) for k in keys) if paid_map and "keys" in locals() else ()
        paid=paid_map.get(key,0.0)
        amount=float(row["_amount"])
        if paid>amount:
            status="Payment exceeds invoice"
        elif paid>=amount:
            status="Paid"
        else:
            due=pd.Timestamp(row["_due"]).normalize()
            status="Overdue" if due<as_of else "Due today" if due==as_of else "Upcoming"
        due=pd.Timestamp(row["_due"]).normalize()
        supplier_id="" if pd.isna(row.get("supplier_id","")) else str(row.get("supplier_id",""))
        supplier="" if pd.isna(row.get("supplier","")) else str(row.get("supplier",""))
        rows.append({"invoice_id":str(row["invoice_id"]),"supplier_id":supplier_id,"supplier":supplier,
                     "currency":str(row["_currency"]),"invoice_date":str(row.get("invoice_date","")),
                     "due_date":due.date().isoformat(),"invoice_amount":amount,"paid_amount":paid,
                     "outstanding_amount":max(amount-paid,0.0),"days_to_due":int((due-as_of).days),
                     "cashflow_status":status,
                     "evidence":"Invoice has an explicit due date and payable status; settled payment records were matched by invoice, currency and available supplier key."})
    frame=pd.DataFrame(rows,columns=columns)
    if frame.empty: summary=pd.DataFrame()
    else:
        summary=(frame.groupby(["currency","cashflow_status"],dropna=False)
                 .agg(invoice_count=("invoice_id","nunique"),outstanding_amount=("outstanding_amount","sum"))
                 .reset_index())
    return {"status":"success" if not frame.empty else "insufficient_data","rows":frame,"summary":summary,
            "unresolved_rows":unresolved,"missing_fields":[],
            "limitations":[
                "Only explicit payable invoice statuses and due dates are included; missing status or due date is unresolved, not assumed payable.",
                "Payments are counted only when their status is explicitly settled; if no payment status exists, payment rows are not treated as confirmed settlement.",
                "Payment matching uses invoice ID, currency and supplier ID when available; unmatched or incomparable payment data is not allocated.",
                "This is a recorded payable schedule, not a bank balance, cash forecast or guarantee of payment timing.",
                "No foreign-exchange conversion, financing cost, loss or savings is inferred.",
                "Duplicate invoice identifiers are excluded as ambiguous.",
            ]}


def format_supplier_cashflow(result):
    if not isinstance(result,dict): return "Supplier payment and cashflow analysis is unavailable."
    if result.get("status")=="insufficient_data":
        missing=result.get("missing_fields") or []
        return "Supplier cashflow analysis is inconclusive. Required invoice fields: "+", ".join(missing)+". Due dates and payable status are never guessed."
    rows=result.get("rows")
    if not isinstance(rows,pd.DataFrame) or rows.empty:
        return "No payable invoices with complete due-date evidence were available for this review."
    lines=["## Supplier payment and cashflow review"]
    for _,row in result["summary"].iterrows():
        lines.append(f"- {row['cashflow_status']} ({row['currency']}): {row['invoice_count']} invoices; outstanding {row['outstanding_amount']:,.2f}.")
    lines.append(f"- Invoice records excluded or unresolved: {result.get('unresolved_rows',0)}.")
    for _,row in rows[rows["cashflow_status"].isin(["Overdue","Due today","Payment exceeds invoice"])].iterrows():
        lines.append(f"- {row['invoice_id']} — {row['supplier'] or row['supplier_id'] or 'Supplier not identified'}; {row['currency']} {row['outstanding_amount']:,.2f} outstanding; due {row['due_date']}; status: {row['cashflow_status']}.")
    lines.extend("- "+x for x in result.get("limitations",[]))
    return "\n".join(lines)
