"""
Seepsight - Universal onboarding + detection engine
-------------------------------------------------
Connect ANY company's order data (CSV, Excel or JSON) with its own column names and
formats. The engine:
  1. reads the file safely (encoding, delimiter, Excel sheets, JSON),
  2. matches the company's columns to the Seepsight data contract (names + content checks,
     optionally AI-assisted), and shows you the mapping to confirm or correct,
  3. cleans numbers, dates and names (currency symbols, thousands separators, decimal
     commas, dd/mm vs mm/dd, spacing and capitalisation),
  4. reports data quality and says which detectors can run (and which cannot, and why),
  5. runs evidence-gated procurement detectors for delivery, invoice-price, approval,
     supplier, defect, compliance, date-quality and statistical outlier signals; and
  6. runs supplemental multi-table controls only when their source datasets are supplied.

Nothing is guessed silently: low-confidence matches are listed as "needs your choice",
and detectors whose data is missing are skipped with the reason.
All sample data is SIMULATED.

Quick use (Colab):
    import traceiq_universal as tq
    result = tq.onboard("company_file.xlsx", config={"currency": "KES"})
    result["findings"]      # the findings register
    result["quality"]       # data-quality report
Correct a wrong match:
    result = tq.onboard("file.csv", overrides={"received_date": "Delivered On"})
"""
import io
import json
import os
import re
from decimal import Decimal
from difflib import SequenceMatcher
from itertools import permutations

import numpy as np
import pandas as pd

from seepsight.supplier_intelligence import source_order_ids

# ---------------------------------------------------------------- data contract
# One row per purchase order. Only the first five fields are required to start.
CONTRACT = {
    "po_id": dict(kind="text", required=True, desc="Order / purchase order number",
                  names=["po", "poid", "pono", "ponumber", "poref", "orderno", "ordernumber", "orderid", "orderref",
                         "purchaseorder", "purchaseorderno", "purchaseorderid", "purchaseordernumber", "purchaseorderreference", "reference", "ref", "order", "docno", "documentno"]),
    "supplier": dict(kind="text", required=True, desc="Supplier / vendor display name",
                     names=["supplier", "suppliername", "supplierdisplayname",
                            "vendor", "vendorname", "vendorlegalname", "vendorbusinessname",
                            "seller", "payee", "creditor", "contractor", "economicoperator",
                            "economicoperatorname", "winningbidder", "awardedvendor", "awardee",
                            "providername"]),
    "po_date": dict(kind="date", required=True, desc="Date the order was placed",
                    names=["podate", "orderdate", "orderdt", "orderedon", "dateordered", "purchasedate", "dateoforder", "transactiondate", "transactiondatetime", "transactiontimestamp", "procurementdate",
                           "createdon", "createddate", "orderplaced", "placedon", "dateraised"]),
    "ordered_qty": dict(kind="number", required=True, desc="Quantity ordered",
                        names=["qty", "quantity", "qtyordered", "orderedqty", "orderqty", "qtyord", "quantityordered", "quantitypurchased", "purchasedquantity", "qtypurchased", "unitspurchased",
                               "orderedquantity", "ordered", "units", "unitsordered"]),
    "po_unit_price": dict(kind="number", required=True, desc="Agreed unit price on the order",
                          names=["unitprice", "pounitprice", "unitcost", "orderprice", "agreedprice", "contractprice",
                                 "price", "costperunit", "rate", "orderedprice", "poprice", "agreedrate"]),
    "branch": dict(kind="text", required=False, desc="Branch / site / location",
                   names=["branch", "site", "location", "plant", "warehouse", "depot", "store", "outlet", "region",
                          "center", "centre", "branchname", "sitename"]),
    "department": dict(kind="text", required=False, desc="Department / cost centre",
                       names=["dept", "department", "costcenter", "costcentre", "division", "unit", "team"]),
    "product": dict(kind="text", required=False, desc="Item / product",
                    names=["product", "item", "itemdescription", "commoditydescription", "description", "sku", "material", "goods", "itemname",
                           "productname"]),
    "promised_date": dict(kind="date", required=False, desc="Promised / due delivery date",
                          names=["promiseddate", "promiseddelivery", "expecteddelivery", "duedate", "deliverydue",
                                 "requireddate", "needbydate", "scheduleddelivery", "eta", "expecteddate", "promised",
                                 "deliverydate expected", "duedelivery"]),
    "received_date": dict(kind="date", required=False, desc="Date goods were received",
                          names=["receiveddate", "datereceived", "deliverydate", "grndate", "receiptdate",
                                 "actualdelivery", "dateofreceipt", "received", "goodsreceived", "goodsreceivedon",
                                 "receivedon", "deliveredon", "delivered", "dateofdelivery"]),
    "received_qty": dict(kind="number", required=False, desc="Quantity actually received",
                         names=["qtyreceived", "receivedqty", "quantityreceived", "qtyrcvd", "grnqty", "deliveredqty",
                                "qtydelivered", "received", "delivered", "quantitydelivered", "receivedquantity",
                                "qtygrn"]),
    "invoice_qty": dict(kind="number", required=False, desc="Quantity billed on the invoice",
                        names=["invoicedqty", "billedqty", "qtybilled", "invoicequantity", "invoiceqty", "qtyinvoiced",
                               "invoicedquantity", "billedquantity", "quantitybilled", "quantityinvoiced", "linequantity", "lineqty", "quantity", "qty", "units", "quantityontheinvoice", "quantityoninvoice"]),
    "invoice_unit_price": dict(kind="number", required=False, desc="Unit price billed on the invoice",
                               names=["invoiceprice", "invoiceunitprice", "billedprice", "billedunitprice",
                                      "invoicedunitprice", "invoicerate", "invoicedprice", "unitpriceinvoiced",
                                      "billedrate", "ratebilled", "invoiceunitcost", "unitprice", "unitcost", "priceperunit", "lineunitprice", "unitpricebilled"]),
    "invoice_date": dict(kind="date", required=False, desc="Invoice date",
                         names=["invoicedate", "invdate", "invdt", "billingdate", "billdate", "dateinvoiced",
                                "invoicedon", "dateofinvoice"]),
    "approval_event_id": dict(kind="text", required=False, desc="Unique approval event identifier",
                               names=["approvalid", "approvaleventid", "eventid", "approvalreference"]),
    "approval_type": dict(kind="text", required=False, desc="Type of approval event",
                          names=["approvaltype", "eventtype", "type"]),
    "approval_stage": dict(kind="text", required=False, desc="Approval stage / level (separate approvals table only)",
                           names=["stage", "approvalstage", "level", "step", "approvallevel", "approver role", "role"]),
    "approver_id": dict(kind="text", required=False, desc="Approver identifier", names=["approverid", "approvedbyid", "authoriserid", "authorizerid"]),
    "approver_name": dict(kind="text", required=False, desc="Approver name", names=["approvername", "approver", "approvedbyname"]),
    "rejection_reason": dict(kind="text", required=False, desc="Reason an approval was rejected", names=["rejectionreason", "approvalrejectionreason"]),
    "approval_requested_at": dict(kind="date", required=False, desc="When final/finance approval was requested",
                                  names=["approvalrequested", "approvalrequesteddate", "requesteddate", "submittedon", "raisedon", "requestedon", "approvalstart",
                                         "submitted", "submissiondate", "approvalsubmitted", "raised", "requestdate",
                                         "approvalrequest", "sentforapproval", "submitteddate", "senton", "sentdate", "sentat",
                                         "requestedat", "submittedat", "raisedat", "requesttimestamp", "requestdatetime", "approvalrequesttimestamp", "approvalrequestdatetime", "submittedtimestamp", "submissiontimestamp", "approvalcreatedat", "eventcreatedat", "datesubmitted", "approvalsent"]),
    "approval_completed_at": dict(kind="date", required=False, desc="When final/finance approval was given",
                                  names=["financesignoff", "financeapproved", "approvedon", "approveddate", "approvalcompleted",
                                         "approvaldate", "signoffdate", "approved", "finalapproval", "financeapproval",
                                         "approveddate", "signedoff", "approvedat", "signoff", "completedon", "completeddate",
                                         "completedat", "completed", "completiontimestamp", "completedtimestamp", "approvaltimestamp", "approvaldatetime", "decisiondate", "decisionat", "decisiontimestamp", "approvedtimestamp", "approveddatetime", "eventcompletedat", "datecompleted", "dateapproved", "closedon", "whenapprovalwasgiven", "approvalgiven"]),
    # Extended procurement entities. These fields are optional in a flat order export;
    # they become available when their dedicated datasets are supplied.
    "approval_level": dict(kind="text", required=False, desc="Explicit approval authority level or role", names=["approvallevel", "authoritylevel", "approvalrole", "approverrole", "delegationlevel", "authorisationlevel", "authorizationlevel"]),
    "max_amount": dict(kind="number", required=False, desc="Maximum amount authorised for this approval level", names=["maxamount", "maximumamount", "approvalmax", "approvalthreshold", "authoritylimit", "delegationlimit", "maxapprovalamount"]),
    "supplier_id": dict(kind="text", required=False, desc="Stable supplier/vendor identifier",
                         names=["supplierid", "vendorid", "suppliercode", "vendorcode", "suppliernumber",
                                "vendornumber", "supplierno", "vendono", "supplierref", "vendorref",
                                "supplierkey", "vendorkey"]),
    "supplier_status": dict(kind="text", required=False, desc="Supplier active / approved status",
                             names=["supplierstatus", "vendorstatus", "status", "approvalstatus", "supplierstate"]),
    "supplier_country": dict(kind="text", required=False, desc="Supplier country",
                              names=["country", "suppliercountry", "vendorcountry", "countryofregistration"]),
    "supplier_registration_id": dict(kind="text", required=False, desc="Supplier company registration identifier",
                                     names=["supplierregistrationid", "registrationnumber", "companyregistrationnumber", "cacnumber", "businessregistrationnumber"]),
    "supplier_tax_id": dict(kind="text", required=False, desc="Supplier tax identifier",
                            names=["suppliertaxid", "taxid", "tin", "taxidentificationnumber", "vatnumber"]),
    "supplier_email": dict(kind="text", required=False, desc="Supplier business email",
                           names=["supplieremail", "vendoremail", "businessemail", "emailaddress"]),
    "supplier_phone": dict(kind="text", required=False, desc="Supplier business phone",
                           names=["supplierphone", "vendorphone", "businessphone", "phonenumber", "telephone"]),
    "supplier_bank_account": dict(kind="text", required=False, desc="Supplier bank account identifier",
                                  names=["supplierbankaccount", "bankaccountnumber", "accountnumber", "beneficiaryaccount"]),
    "supplier_legal_name": dict(kind="text", required=False, desc="Supplier registered legal name",
                                names=["supplierlegalname", "registeredname", "companylegalname", "legalbusinessname"]),
    "payment_terms": dict(kind="text", required=False, desc="Agreed supplier payment terms",
                          names=["paymentterms", "termsofpayment", "creditterms", "paymentterm"]),
    "product_id": dict(kind="text", required=False, desc="Stable product/item identifier",
                        names=["productid", "itemid", "materialid", "productcode", "itemcode", "materialcode"]),
    "sku": dict(kind="text", required=False, desc="Stock keeping unit",
                names=["sku", "skucode", "stockkeepingunit", "itemsku"]),
    "category": dict(kind="text", required=False, desc="Product or spend category",
                      names=["category", "productcategory", "commodity", "commoditygroup", "spendcategory"]),
    "defective_units": dict(kind="number", required=False, desc="Number of defective units recorded for the order",
                            names=["defectiveunits", "defectunits", "unitsdefective", "quantitydefective", "damagedunits"]),
    "compliance_status": dict(kind="text", required=False, desc="Procurement policy or supplier compliance status",
                              names=["compliance", "compliancestatus", "policycompliance", "complianceflag", "compliantstatus"]),
    "unit_of_measure": dict(kind="text", required=False, desc="Unit of measure",
                             names=["unitofmeasure", "uom", "measureunit", "unit"]),
    "warehouse": dict(kind="text", required=False, desc="Warehouse or stock location",
                       names=["warehouse", "warehouseid", "stocklocation", "storeroom", "depot"]),
    "stock_on_hand": dict(kind="number", required=False, desc="Available stock quantity",
                           names=["stockonhand", "onhand", "availablequantity", "stockquantity", "closingstock", "quantityonhand"]),
    "reorder_level": dict(kind="number", required=False, desc="Inventory reorder threshold",
                           names=["reorderlevel", "reorderpoint", "minimumstock", "minimumlevel"]),
    "average_daily_usage": dict(kind="number", required=False, desc="Average quantity consumed per day",
                                names=["averagedailyusage", "avgdailyusage", "dailyusage", "dailyconsumption", "averageconsumptionperday"]),
    "usage_period_days": dict(kind="number", required=False, desc="Number of days covered by recorded stock usage",
                              names=["usageperioddays", "consumptionperioddays", "dayscovered", "perioddays"]),
    "lead_time_days": dict(kind="number", required=False, desc="Supplier replenishment lead time in days",
                           names=["leadtimedays", "supplierleadtimedays", "deliveryleaddays", "replenishmentdays"]),
    "safety_stock": dict(kind="number", required=False, desc="Required buffer stock quantity",
                         names=["safetystock", "bufferstock", "minimumsafetystock"]),
    "as_of_date": dict(kind="date", required=False, desc="Date inventory position was recorded",
                        names=["asofdate", "snapshotdate", "stockdate", "inventorydate", "countdate"]),
    "invoice_id": dict(kind="text", required=False, desc="Stable supplier invoice identifier",
                        names=["invoiceid", "supplierinvoiceid", "billid"]),
    "invoice_number": dict(kind="text", required=False, desc="Invoice document number",
                           names=["invoicenumber", "invoiceno", "billnumber", "billno"]),
    "payment_id": dict(kind="text", required=False, desc="Stable payment transaction identifier",
                        names=["paymentid", "transactionid", "remittanceid"]),
    "payment_date": dict(kind="date", required=False, desc="Date payment was made",
                          names=["paymentdate", "paiddate", "datepaid", "transactiondate", "remittancedate"]),
    "payment_amount": dict(kind="number", required=False, desc="Amount paid",
                            names=["paymentamount", "amountpaid", "paidamount", "transactionamount", "remittanceamount", "amount"]),
    "payment_status": dict(kind="text", required=False, desc="Payment status",
                            names=["paymentstatus", "status", "settlementstatus", "transactionstatus"]),
    "payment_reference": dict(kind="text", required=False, desc="External payment reference",
                              names=["paymentreference", "transactionreference", "remittancereference"]),
    "payment_method": dict(kind="text", required=False, desc="Payment method", names=["paymentmethod", "method"]),
    "processed_by": dict(kind="text", required=False, desc="Payment processor", names=["processedby", "processedbyname"]),
    "bank_reference": dict(kind="text", required=False, desc="Bank transaction reference", names=["bankreference", "banktransactionreference"]),
    "currency": dict(kind="text", required=False, desc="Currency code",
                      names=["currency", "currencycode", "curr", "isoCurrency"]),
    "requisition_id": dict(kind="text", required=False, desc="Purchase requisition identifier",
                            names=["requisitionid", "requisitionno", "requestid", "prnumber", "prno", "requestnumber"]),
    "requester": dict(kind="text", required=False, desc="Person who raised the requisition",
                       names=["requester", "requestedby", "requestor", "raisedby", "originator"]),
    "requisition_date": dict(kind="date", required=False, desc="Date requisition was raised",
                              names=["requisitiondate", "requestdate", "requesteddate", "raiseddate", "createddate"]),
    "requisition_qty": dict(kind="number", required=False, desc="Quantity requested",
                             names=["requisitionqty", "requestedqty", "requestquantity", "quantityrequested"]),
    "requisition_unit_price": dict(kind="number", required=False, desc="Estimated/requested unit price",
                                    names=["estimatedunitprice", "requestunitprice", "requisitionprice", "estimatedprice"]),
    "contract_id": dict(kind="text", required=False, desc="Contract/agreement identifier",
                         names=["contractid", "contractno", "contractnumber", "agreementid", "agreementnumber"]),
    "contract_start_date": dict(kind="date", required=False, desc="Contract effective date",
                                 names=["contractstartdate", "validfrom", "effectivedate", "startdate"]),
    "contract_end_date": dict(kind="date", required=False, desc="Contract expiry date",
                               names=["contractenddate", "validto", "expirydate", "expirationdate", "enddate"]),
    "baseline_unit_price": dict(kind="number", required=False, desc="Explicit pre-negotiation baseline unit price for savings comparison",
                                 names=["baselineunitprice", "prenegotiationunitprice", "precontractunitprice", "historicalbaselineprice", "benchmarkbaselineunitprice"]),
    "contract_unit_price": dict(kind="number", required=False, desc="Contracted unit price",
                                 names=["contractunitprice", "contractprice", "agreedunitprice", "contractrate"]),
    "contract_title": dict(kind="text", required=False, desc="Contract title", names=["contracttitle", "agreementtitle", "title"]),
    "po_total_amount": dict(kind="number", required=False, desc="Purchase order total amount", names=["pototalamount", "ordertotalamount", "purchaseordertotal", "totalorderamount", "purchaseordertotalamount", "poamount", "orderamount", "extendedamount", "totalamount", "total", "grandtotal", "totalvalue", "totalordervalue", "purchaseordervalue", "ordergrandtotal"]),
    "po_status": dict(kind="text", required=False, desc="Purchase order status", names=["postatus", "purchaseorderstatus", "orderstatus"]),
    "created_by": dict(kind="text", required=False, desc="Record creator", names=["createdby", "raisedbyuser", "creator"]),
    "last_updated": dict(kind="date", required=False, desc="Last record update timestamp", names=["lastupdated", "updatedat", "modifieddate", "lastmodified"]),
    "city": dict(kind="text", required=False, desc="City or town", names=["city", "town", "branchcity", "suppliercity"]),
    "approved_date": dict(kind="date", required=False, desc="Date a requisition was approved", names=["approveddate", "requisitionapproveddate"]),
    "contract_category": dict(kind="text", required=False, desc="Contract product category", names=["productcategory", "contractcategory", "commoditycategory"]),
    "price_basis": dict(kind="text", required=False, desc="Contract price basis", names=["pricebasis", "pricingbasis"]),
    "price_change_requires_amendment": dict(kind="text", required=False, desc="Whether price changes require an amendment", names=["pricechangerequiresamendment", "requiresamendmentforpricechange"]),
    "contract_value": dict(kind="number", required=False, desc="Total contract value", names=["contractvaluengn", "contractvalue", "totalcontractvalue", "contractamount",
                               "awardedcontractvalue", "awardvalue"]),
    "contract_status": dict(kind="text", required=False, desc="Contract status", names=["contractstatus", "agreementstatus"]),
    "signed_by": dict(kind="text", required=False, desc="Contract signatory", names=["signedby", "signatory"]),
    "quote_id": dict(kind="text", required=False, desc="Quotation/bid identifier",
                      names=["quoteid", "quotationid", "quotationnumber", "quoteno", "bidid", "rfqid",
                             "tenderid", "tendernumber", "tenderreference", "tenderref"]),
    "quote_date": dict(kind="date", required=False, desc="Quotation date",
                        names=["quotedate", "quotationdate", "biddate", "submissiondate"]),
    "quote_valid_until": dict(kind="date", required=False, desc="Quotation expiry or validity end date",
                              names=["quotevaliduntil", "validuntil", "expirydate", "expirationdate", "quotationexpiry"]),
    "quote_status": dict(kind="text", required=False, desc="Quotation response or award status",
                         names=["quotestatus", "quotationstatus", "bidstatus", "response status"]),
    "quote_unit_price": dict(kind="number", required=False, desc="Quoted unit price",
                              names=["quoteunitprice", "quotedprice", "quotationprice", "bidprice", "unitpricequoted"]),
    "return_id": dict(kind="text", required=False, desc="Return/claim identifier",
                       names=["returnid", "returnnumber", "returnno", "claimid", "creditnoteid"]),
    "return_date": dict(kind="date", required=False, desc="Date goods were returned or disputed",
                         names=["returndate", "date returned", "creditnotedate", "claimdate"]),
    "return_qty": dict(kind="number", required=False, desc="Quantity returned",
                        names=["returnqty", "returnedqty", "quantityreturned", "rejectedqty", "disputedquantity"]),
    "return_reason": dict(kind="text", required=False, desc="Reason for return/dispute",
                           names=["returnreason", "reason", "disputereason", "rejectionreason", "claimreason"]),
    "branch_id": dict(kind="text", required=False, desc="Stable branch/site identifier",
                      names=["branchid", "siteid", "locationid", "branchcode", "sitecode", "depotid"]),
    "branch_type": dict(kind="text", required=False, desc="Branch type", names=["branchtype", "sitetype", "locationtype"]),
    "manager_name": dict(kind="text", required=False, desc="Branch manager", names=["managername", "branchmanager", "sitemanager"]),
    "opened_date": dict(kind="date", required=False, desc="Branch opening date", names=["openeddate", "openingdate", "dateopened"]),
    "branch_status": dict(kind="text", required=False, desc="Branch status", names=["branchstatus", "sitestatus"]),
    "state": dict(kind="text", required=False, desc="State where a branch is located",
                  names=["state", "stateprovince", "branchstate"]),
    "region": dict(kind="text", required=False, desc="Region or subregion for a branch",
                   names=["region", "subregion", "branchregion", "geographicregion"]),
    "address": dict(kind="text", required=False, desc="Physical branch address",
                    names=["address", "branchaddress", "siteaddress", "locationaddress"]),
    "amendment_id": dict(kind="text", required=False, desc="Purchase-order price amendment identifier",
                         names=["amendmentid", "priceamendmentid", "revisionid", "changeid"]),
    "original_unit_price": dict(kind="number", required=False, desc="Original purchase-order unit price",
                                names=["originalunitprice", "previousunitprice", "oldunitprice", "priorunitprice"]),
    "amended_unit_price": dict(kind="number", required=False, desc="Revised unit price in the amendment",
                               names=["amendedunitprice", "revisedunitprice", "newunitprice", "updatedunitprice"]),
    "amendment_date": dict(kind="date", required=False, desc="Date the price amendment was raised",
                           names=["amendmentdate", "amendedon", "revisiondate", "pricechangedate"]),
    "amendment_approval_date": dict(kind="date", required=False, desc="Date the price amendment was approved",
                                    names=["approvaldate", "amendmentapprovaldate", "approveddate"]), 
    "amendment_approved_by": dict(kind="text", required=False, desc="Person who approved the price amendment",
                                  names=["approvedby", "amendmentapprovedby"]),
    "approval_status": dict(kind="text", required=False, desc="Approval status of a price amendment",
                             names=["approvalstatus", "amendmentstatus", "authorizationstatus", "approvedstatus"]),
    "amendment_reason": dict(kind="text", required=False, desc="Reason for changing the purchase-order price",
                             names=["amendmentreason", "reason", "reasonforchange", "changereason", "pricechangereason"]),
    "effective_date": dict(kind="date", required=False, desc="Date the amended price takes effect",
                           names=["effectivedate", "amendmenteffectivedate", "priceeffectivedate", "revisedpriceeffectivedate"]),
    "invoice_amount": dict(kind="number", required=False, desc="Invoice total amount", names=["invoiceamount", "invoicetotal", "billamount"]),
    "invoice_due_date": dict(kind="date", required=False, desc="Invoice due date", names=["invoiceduedate", "duedate"]),
    "tax_amount": dict(kind="number", required=False, desc="Invoice tax amount", names=["taxamount", "vatamount"]),
    "discount_amount": dict(kind="number", required=False, desc="Invoice discount amount", names=["discountamount", "discount"]),
    "invoice_status": dict(kind="text", required=False, desc="Invoice status", names=["invoicestatus", "billstatus"]),
    "receipt_id": dict(kind="text", required=False, desc="Goods receipt identifier", names=["receiptid", "grnid", "goodsreceiptid"]),
    "accepted_qty": dict(kind="number", required=False, desc="Quantity accepted", names=["acceptedqty", "quantityaccepted"]),
    "rejected_qty": dict(kind="number", required=False, desc="Quantity rejected", names=["rejectedqty", "quantityrejected"]),
    "delivery_status": dict(kind="text", required=False, desc="Delivery status", names=["deliverystatus", "receiptstatus"]),
    "quality_status": dict(kind="text", required=False, desc="Goods quality status", names=["qualitystatus", "inspectionstatus"]),
    "grn_number": dict(kind="text", required=False, desc="Goods received note number", names=["grnnumber", "grnno", "goodsreceivednotenumber"]),
    "inventory_id": dict(kind="text", required=False, desc="Inventory snapshot identifier", names=["inventoryid", "stockrecordid"]),
    "opening_stock": dict(kind="number", required=False, desc="Opening stock quantity", names=["openingstock"]),
    "quantity_received": dict(kind="number", required=False, desc="Stock received in period", names=["quantityreceived", "stockreceived"]),
    "quantity_issued": dict(kind="number", required=False, desc="Stock issued in period", names=["quantityissued", "stockissued"]),
    "stock_value": dict(kind="number", required=False, desc="Inventory value", names=["stockvalue", "inventoryvalue"]),
    "stock_status": dict(kind="text", required=False, desc="Inventory status", names=["stockstatus", "inventorystatus"]),
    "last_restock_date": dict(kind="date", required=False, desc="Last restock date", names=["lastrestockdate", "lastreplenishmentdate"]),
    "product_status": dict(kind="text", required=False, desc="Product status", names=["productstatus", "itemstatus"]),
    "standard_unit_cost": dict(kind="number", required=False, desc="Standard product unit cost", names=["standardunitcost", "standardcost"]),
    "preferred_supplier_id": dict(kind="text", required=False, desc="Preferred supplier identifier", names=["preferredsupplierid", "preferredvendorid"]),
    "storage_location": dict(kind="text", required=False, desc="Product storage location", names=["storagelocation", "stocklocation"]),
    "product_description": dict(kind="text", required=False, desc="Product description", names=["description", "productdescription"]),
    "requesting_department": dict(kind="text", required=False, desc="Department requesting goods", names=["requestingdepartment", "requestingdept"]),
    "needed_by_date": dict(kind="date", required=False, desc="Date requisition is needed", names=["neededbydate", "requiredbydate"]),
    "estimated_total_amount": dict(kind="number", required=False, desc="Estimated requisition total", names=["estimatedtotalamount", "estimatedamount"]),
    "requisition_status": dict(kind="text", required=False, desc="Requisition status", names=["requisitionstatus", "requeststatus"]),
    "approved_by": dict(kind="text", required=False, desc="Approver name or identifier", names=["approvedby", "authorisedby", "authorizedby"]),
    "market_price_date": dict(kind="date", required=False, desc="Date of external market-price observation", names=["marketpricedate", "observationdate", "quotedate", "pricedate", "dateobserved"]),
    "market_price": dict(kind="number", required=False, desc="Observed external market unit price", names=["marketprice", "benchmarkprice", "referenceprice", "quotedprice", "unitmarketprice"]),
    "market_region": dict(kind="text", required=False, desc="Market price geography", names=["marketregion", "marketlocation", "region", "state", "location", "market"]),
    "market_source": dict(kind="text", required=False, desc="Publisher/source of market-price observation", names=["marketsource", "pricesource", "source", "publisher", "provider"]),
    "market_source_url": dict(kind="text", required=False, desc="Reference URL for the market-price source or observation", names=["marketsourceurl", "sourceurl", "referenceurl", "citationurl", "sourcewebpage"]),
    "quality_grade": dict(kind="text", required=False, desc="Commodity quality grade/specification", names=["qualitygrade", "grade", "quality", "specification", "commoditygrade"]),
    "budget_id": dict(kind="text", required=False, desc="Approved budget identifier", names=["budgetid", "budgetcode", "budgetnumber", "budgetreference"]),
    "period_start": dict(kind="date", required=False, desc="Start date of budget period", names=["periodstart", "budgetstartdate", "fiscalperiodstart", "budgetperiodstart"]),
    "period_end": dict(kind="date", required=False, desc="End date of budget period", names=["periodend", "budgetenddate", "fiscalperiodend", "budgetperiodend"]),
    "budget_amount": dict(kind="number", required=False, desc="Approved budget amount", names=["budgetamount", "approvedbudget", "allocatedbudget", "budgetvalue"]),
    "budget_status": dict(kind="text", required=False, desc="Budget approval status", names=["budgetstatus", "approvalstatus", "authorizationstatus"]),
    "department": dict(kind="text", required=False, desc="Department or cost centre", names=["department", "dept", "costcentre", "costcenter"]),
    "category": dict(kind="text", required=False, desc="Budget or procurement category", names=["category", "commoditycategory", "productcategory"]),
    "branch_id": dict(kind="text", required=False, desc="Stable branch/site identifier", names=["branchid", "siteid", "locationid", "branchcode", "sitecode", "depotid"]),

}
REQUIRED = ["po_id", "supplier", "po_date", "ordered_qty"]
# Preserve the flat-file contract so new optional entities do not appear as missing
# fields in the existing single-file onboarding screen.
FLAT_FIELDS = ["po_id", "supplier", "supplier_id", "po_date", "ordered_qty", "po_unit_price", "po_total_amount", "currency",
               "branch_id", "branch", "department", "product", "product_id", "unit_of_measure", "promised_date", "received_date",
               "received_qty", "invoice_qty", "invoice_unit_price", "invoice_date", "invoice_amount", "approval_requested_at",
               "approval_completed_at", "approval_event_id", "approval_type", "approval_stage", "approver_id", "approver_name",
               "payment_id", "payment_reference", "payment_date", "payment_amount", "payment_status", "payment_method",
               "contract_id", "contract_start_date", "contract_end_date", "contract_unit_price", "contract_value",
               "contract_status", "quote_id", "quote_date", "quote_unit_price", "return_id", "return_date", "return_qty",
               "return_reason", "budget_id", "period_start", "period_end", "budget_amount", "budget_status", "market_price",
               "market_price_date", "market_source", "market_region"]
TABLE_FIELDS = {
    "orders": ["po_id", "supplier", "supplier_id", "po_date", "ordered_qty", "po_unit_price", "branch_id", "branch", "department", "product", "product_id", "category", "defective_units", "compliance_status", "promised_date", "po_total_amount", "currency", "payment_terms", "po_status", "requisition_id", "contract_id", "created_by", "approved_by", "last_updated"],
    "receipts": ["receipt_id", "po_id", "supplier_id", "product_id", "branch_id", "branch", "received_date", "received_qty", "accepted_qty", "rejected_qty", "delivery_status", "quality_status", "grn_number", "warehouse"],
    "invoices": ["invoice_id", "invoice_number", "po_id", "supplier_id", "product_id", "invoice_qty", "invoice_unit_price", "invoice_amount", "tax_amount", "discount_amount", "invoice_date", "invoice_due_date", "invoice_status", "currency"],
    "approvals": ["approval_event_id", "po_id", "invoice_id", "approval_type", "approval_stage", "approval_requested_at", "approval_completed_at", "approver_id", "approver_name", "approval_status", "rejection_reason"],
    "suppliers": ["supplier_id", "supplier", "supplier_status", "supplier_country", "payment_terms"],
    "products": ["product_id", "sku", "product", "product_description", "category", "unit_of_measure", "standard_unit_cost", "reorder_level", "preferred_supplier_id", "storage_location", "product_status"],
    "inventory": ["inventory_id", "product_id", "branch_id", "sku", "warehouse", "unit_of_measure", "stock_on_hand", "opening_stock", "quantity_received", "quantity_issued", "average_daily_usage", "usage_period_days", "lead_time_days", "safety_stock", "reorder_level", "as_of_date", "stock_value", "stock_status", "last_restock_date"],
    "payments": ["payment_id", "payment_reference", "invoice_id", "po_id", "supplier_id", "payment_date", "payment_amount", "payment_status", "payment_method", "bank_reference", "processed_by", "currency"],
    "requisitions": ["requisition_id", "po_id", "requester", "requesting_department", "department", "product_id", "requisition_date", "requisition_qty", "requisition_unit_price", "estimated_total_amount", "needed_by_date", "requisition_status", "approved_by", "approved_date"],
    "contracts": ["contract_id", "supplier_id", "supplier", "product_id", "product", "contract_title", "contract_category", "contract_start_date", "contract_end_date", "baseline_unit_price", "contract_unit_price", "unit_of_measure", "price_basis", "price_change_requires_amendment", "contract_value", "contract_status", "signed_by", "payment_terms", "currency"],
    "quotations": ["quote_id", "requisition_id", "supplier_id", "supplier", "product_id", "quote_date", "quote_valid_until", "quote_status", "quote_unit_price", "currency", "unit_of_measure", "quality_grade"],
    "returns": ["return_id", "po_id", "product_id", "supplier_id", "return_date", "return_qty", "return_reason"],
    "branches": ["branch_id", "branch", "state", "region", "address", "city", "branch_type", "manager_name", "opened_date", "branch_status"],
    "price_amendments": ["amendment_id", "po_id", "contract_id", "supplier_id", "product_id", "original_unit_price", "amended_unit_price", "effective_date", "amendment_approval_date", "amendment_approved_by", "approval_status", "amendment_reason", "currency"],
    "budgets": ["budget_id", "period_start", "period_end", "budget_amount", "budget_status", "currency", "department", "category", "branch_id"],
    "market_prices": ["product", "product_id", "market_price_date", "market_price", "unit_of_measure", "currency", "market_region", "market_source", "market_source_url", "quality_grade"],
    "approval_limits": ["approval_level", "max_amount", "currency"],
}

# A wide export may contain columns from several procurement entities. Use the
# union of registered canonical fields for the flat-file mapper so a single
# comprehensive table is not artificially restricted to the narrow order view.
FLAT_FIELDS = list(dict.fromkeys(
    field
    for dataset_fields in TABLE_FIELDS.values()
    for field in dataset_fields
    if field in CONTRACT
))

# A purchase-order export may be denormalised and include supplier, receipt,
# invoice and approval measures in the same row. Preserve those columns when
# the user also supplies a supplier master or other supporting tables.
TABLE_FIELDS["orders"] = list(dict.fromkeys([
    *TABLE_FIELDS["orders"],
    *FLAT_FIELDS,
]))
# A general-purpose mapping contract for procurement tables that do not fit a
# narrower registered entity. It uses the same canonical procurement fields.
TABLE_FIELDS["universal"] = list(FLAT_FIELDS)

# Extensible dataset catalogue. These definitions describe the procurement data
# structures the onboarding layer can recognise; optional datasets do not block
# analysis when a company does not maintain them.
DATASET_REGISTRY = {
    "universal": {"label": "General procurement records", "required": [],
                  "signals": ["procurementdata", "procurementrecords", "purchasingdata", "spenddata"]},
    "orders": {"label": "Purchase orders", "required": ["po_id", "supplier", "po_date", "ordered_qty"],
               "signals": ["po", "purchaseorder", "order", "orderedqty", "unitprice", "ordertotal", "poamount"]},
    "receipts": {"label": "Goods receipts / deliveries", "required": ["po_id"],
                 "signals": ["grn", "goodsreceipt", "receipt", "receivedqty", "delivery"]},
    "invoices": {"label": "Supplier invoices", "required": ["po_id"], "mapping_required": ["po_id", "invoice_qty", "invoice_unit_price"],
                 "signals": ["invoice", "bill", "billedqty", "invoicedate"]},
    "approvals": {"label": "Approvals", "required": ["po_id"], "mapping_required": ["po_id", "approval_requested_at", "approval_completed_at"],
                  "signals": ["approval", "approver", "signoff", "approvedon"]},
    "approval_limits": {"label": "Approval authority matrix", "required": ["approval_level", "max_amount", "currency"], "signals": ["approvalmatrix", "authoritymatrix", "delegationofauthority", "approvallevel", "authoritylimit"]},
    "suppliers": {"label": "Supplier master", "required": ["supplier"],
                  "signals": ["supplier", "vendor", "payee", "suppliercode"]},
    "products": {"label": "Products / items", "required": ["product"],
                 "signals": ["product", "item", "sku", "material", "commodity"]},
    "inventory": {"label": "Inventory / stock", "required": ["product_id"],
                   "signals": ["inventory", "stock", "onhand", "reorder", "warehouse"]},
    "payments": {"label": "Payments", "required": ["payment_amount"],
                 "signals": ["payment", "paid", "remittance", "transaction"]},
    "requisitions": {"label": "Purchase requisitions", "required": ["requisition_id"],
                     "signals": ["requisition", "requestor", "requestedby", "purchase request"]},
    "contracts": {"label": "Contracts", "required": ["contract_id"],
                  "signals": ["contract", "agreement", "contractprice", "validfrom"]},
    "quotations": {"label": "Quotations / bids", "required": ["quote_id"],
                   "signals": ["quotation", "quote", "rfq", "bid", "tender"]},
    "returns": {"label": "Returns / disputes", "required": ["return_id"],
                "signals": ["return", "rejected", "dispute", "claim", "creditnote"]},
    "branches": {"label": "Branches / locations", "required": ["branch_id", "branch"],
                 "signals": ["branch", "branchcode", "site", "location", "branchname"]},
    "price_amendments": {"label": "Purchase-order price amendments", "required": ["amendment_id", "po_id"],
                         "signals": ["priceamendment", "amendment", "revisedprice", "newunitprice", "pricechange"]},
    "budgets": {"label": "Approved budgets", "required": ["budget_amount", "period_start", "period_end", "budget_status", "currency"], "signals": ["budget", "budgetamount", "approvedbudget", "fiscalperiod", "budgetperiod"]},
    "market_prices": {"label": "External commodity market prices", "required": ["market_price_date", "market_price", "product", "unit_of_measure", "currency", "market_source"], "signals": ["marketprice", "benchmarkprice", "referenceprice", "marketquote", "commoditypricefeed"]},
}

DEFAULT_CONFIG = dict(
    currency="NGN",
    price_tolerance=0.0,         # every positive invoice-price difference is reviewable
    approval_limit_days=5,       # business-policy deadline; configurable per company
    late_days=0,                 # every day beyond the promised date is late
    min_pattern=1,               # legacy compatibility only; never suppresses transaction findings
    decline_days=2.0,            # supplier delay must worsen by more than this many days
    decline_window=3,            # compare the first and last N months
    min_months=6,                # months of history needed for the decline detector
    defect_high_rate=0.10,       # review severity threshold; configurable per company
    defect_medium_rate=0.03,     # review severity threshold; configurable per company
    accept_score=0.60,           # minimum confidence to accept a column match automatically
    statistical_min_group_size=6, # minimum comparable observations for robust outlier screening
    robust_z_threshold=3.5,      # modified z-score threshold when MAD is non-zero
    iqr_multiplier=1.5,          # Tukey fence multiplier when MAD is zero
)

DETECTORS = {   # fields each detector needs
    "Short delivery": ["supplier", "ordered_qty", "received_qty"],
    "Invoice price above PO price": ["supplier", "po_unit_price", "invoice_unit_price", "invoice_qty"],
    "Slow approvals": ["approval_requested_at", "approval_completed_at"],
    "Late delivery": ["supplier", "promised_date", "received_date"],
    "Overdue order awaiting receipt confirmation": ["supplier", "promised_date"],
    "Supplier performance decline": ["supplier", "po_date", "promised_date", "received_date"],
    "Defective goods": ["ordered_qty", "defective_units"],
    "Procurement compliance exception": ["compliance_status"],
    "Missing delivery date": ["po_status", "received_date"],
    "Missing defect information": ["po_status", "defective_units"],
    "Invalid delivery date sequence": ["po_date", "received_date"],
    "Delivery status inconsistency": ["po_status"],
    "Statistical unit-price outlier": ["po_unit_price"],
    "Unusual order quantity": ["ordered_qty"],
}

# ---------------------------------------------------------------- reading files
def read_any(path, sheet=None):
    """Read CSV / Excel / JSON into a table of raw values, whatever the delimiter or encoding."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        with pd.ExcelFile(path) as xl:
            if sheet is None:   # choose the sheet with the most rows
                sheet = max(xl.sheet_names, key=lambda s: len(xl.parse(s, header=None)))
            df = xl.parse(sheet, dtype=object)
    elif ext == ".json":
        with open(path, "rb") as fh:
            data = json.loads(fh.read().decode("utf-8-sig"), parse_float=Decimal)
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [data])
        df = pd.json_normalize(data).astype(object)
    else:
        with open(path, "rb") as fh:
            raw = fh.read()
        text = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        df = pd.read_csv(io.StringIO(text), sep=None, engine="python", dtype=str)
    df = _fix_header(df)
    df.columns = [str(c).strip() for c in df.columns]
    return df.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)


def _fix_header(df):
    """If the sheet has title rows above the real header, find the header row and use it."""
    unnamed = sum(str(c).startswith("Unnamed") for c in df.columns)
    if unnamed < max(2, len(df.columns) // 2):
        return df
    best, best_i = 0, None
    for i in range(min(15, len(df))):
        texty = sum(isinstance(v, str) for v in df.iloc[i])
        if texty >= 0.6 * len(df.columns) and texty > best:
            best, best_i = texty, i
    if best_i is None:
        return df
    out = df.iloc[best_i + 1:].copy()
    out.columns = [str(v).strip() if not _is_blank(v) else f"Unnamed {k}" for k, v in enumerate(df.iloc[best_i])]
    return out.reset_index(drop=True)


# ---------------------------------------------------------------- cleaning values
# Do not treat legitimate business states such as "Pending" or "TBC" as null text.
# Numeric/date parsers will still reject these as non-values for their respective types.
MISSING = {"", "n/a", "na", "nan", "-", "--", "null", "none", "nil", "#n/a"}


def to_number(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return np.nan
    if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool):
        return float(v)
    s = str(v).strip()
    if s.lower() in MISSING:
        return np.nan
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^\d,.\-]", "", s)         # drop currency symbols, letters and spaces
    if not re.search(r"\d", s):
        return np.nan
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if re.fullmatch(r"-?\d{1,3}(,\d{3})+", s) else s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        x = float(s)
    except ValueError:
        return np.nan
    return -x if neg else x


DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y",
                "%d-%b-%y", "%b %d, %Y", "%d %B %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S",
                "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M", "%d.%m.%Y %H:%M", "%d-%m-%Y %H:%M"]


def to_dates(series, date_format="auto"):
    """Parse mixed dates; date_format may be auto, DMY or MDY."""
    date_format = str(date_format or "auto").strip().upper()
    if date_format not in {"AUTO", "DMY", "MDY"}:
        raise ValueError("date_format must be 'auto', 'DMY', or 'MDY'")
    values = pd.Series(index=series.index, dtype=object)
    todo = pd.Series(False, index=series.index)
    for idx, v in series.items():
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        if isinstance(v, (pd.Timestamp, np.datetime64)) or hasattr(v, "year"):
            try:
                values.at[idx] = pd.Timestamp(v)
            except (ValueError, TypeError, OverflowError):
                continue
        elif isinstance(v, (int, float, np.integer, np.floating)) and 20000 < float(v) < 80000:
            try:
                values.at[idx] = pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(v))
            except (ValueError, TypeError, OverflowError):
                continue
        else:
            s = str(v).strip()
            if s.lower() not in MISSING:
                todo.at[idx] = True

    if todo.any():
        strs = series[todo].astype(str).str.strip()
        formats = ["ISO8601"] + DATE_FORMATS
        if date_format == "MDY":
            formats = ["ISO8601", "%m/%d/%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"] + [
                fmt for fmt in DATE_FORMATS
                if fmt not in {"%d/%m/%Y", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"}
            ]
        elif date_format == "DMY":
            formats = ["ISO8601"] + [
                fmt for fmt in DATE_FORMATS
                if fmt not in {"%m/%d/%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"}
            ]
            formats[1:1] = ["%d/%m/%Y", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"]
        rates = []
        for fmt in formats:
            try:
                parsed = pd.to_datetime(strs, format=fmt, errors="coerce")
            except (ValueError, TypeError, OverflowError):
                continue
            rates.append((parsed.notna().mean(), -formats.index(fmt), parsed))
        remaining = strs.index
        for rate, _, parsed in sorted(rates, key=lambda t: (t[0], t[1]), reverse=True):
            if rate == 0:
                break
            fill = parsed.reindex(remaining).dropna()
            for idx, value in fill.items():
                try:
                    values.at[idx] = pd.Timestamp(value)
                except (ValueError, TypeError, OverflowError):
                    continue
            remaining = remaining.difference(fill.index)
            if len(remaining) == 0:
                break
    return pd.to_datetime(values, errors="coerce")


def ambiguous_numeric_date_count(series):
    """Count numeric dates valid as both DMY and MDY but yielding different dates."""
    count = 0
    for value in series:
        if value is None or (isinstance(value, float) and np.isnan(value)):
            continue
        raw = str(value).strip()
        if not re.fullmatch(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", raw):
            continue
        dmy = pd.to_datetime(raw, dayfirst=True, errors="coerce")
        mdy = pd.to_datetime(raw, dayfirst=False, errors="coerce")
        if pd.notna(dmy) and pd.notna(mdy) and dmy != mdy:
            count += 1
    return count


def _is_blank(v):
    return v is None or v is pd.NA or (isinstance(v, float) and v != v)


def clean_text(series):
    def tidy(v):
        if _is_blank(v):
            return None
        t = " ".join(str(v).split())
        return None if t.lower() in MISSING else t
    return series.astype("object").map(tidy)


def canonical_names(series):
    """Treat 'ACME LTD ', 'Acme Ltd' and 'acme ltd' as one name (use the most common spelling)."""
    key = series.map(lambda v: None if _is_blank(v) else v.casefold())
    best = {}
    for k, grp in series.groupby(key):
        best[k] = grp.value_counts().idxmax()
    return key.map(lambda k: None if _is_blank(k) else best.get(k))


# ---------------------------------------------------------------- column matching
CURRENCY_WORDS = {"kes", "ngn", "usd", "eur", "gbp", "zar", "ghs", "tzs", "ugx", "inr", "naira", "shillings", "cedis"}


def _tokens(name):
    s = re.sub(r"[^a-z0-9]+", " ", str(name).lower())
    return [t for t in s.split() if t not in CURRENCY_WORDS]


def name_score(col, spec):
    toks = _tokens(col)
    n = "".join(toks)
    if not n:
        return 0.0
    best = 0.0
    reordered = {"".join(p) for p in permutations(toks)} if len(toks) <= 3 else set()
    for syn in spec["names"]:
        syn = syn.replace(" ", "")
        if n == syn:
            return 1.0
        if syn in reordered:
            best = max(best, 0.95)
        if syn in toks:
            best = max(best, 0.85)
        if len(syn) >= 5 and syn in n:
            best = max(best, 0.8 * len(syn) / len(n) + 0.15)
        elif len(n) >= 5 and n in syn:
            best = max(best, 0.7 * len(n) / len(syn) + 0.1)
        r = SequenceMatcher(None, n, syn).ratio()
        if r >= 0.8:
            best = max(best, 0.9 * r)
    return min(best, 0.95)


def content_fit(series, kind):
    """Share of non-empty values that look like the expected type (0 to 1)."""
    vals = series.dropna()
    vals = vals[~vals.astype(str).str.strip().str.lower().isin(MISSING)]
    if len(vals) == 0:
        return 0.0
    sample = vals.head(300)
    if kind == "number":
        return float(sample.map(to_number).notna().mean())
    if kind == "date":
        return float(to_dates(sample.reset_index(drop=True)).notna().mean())
    pure = sample.astype(str).str.fullmatch(r"[\s\d.,\-+()%]*\d[\s\d.,\-+()%]*").mean()
    return 0.4 if pure > 0.9 else 1.0     # names are rarely pure numbers (order ids may be)


def mapping_candidates(df, fields=None, top_n=3):
    """Return ranked candidate columns for every canonical field.

    Scores combine header similarity and sampled-value compatibility. This is
    deliberately advisory: ambiguous matches are surfaced instead of silently
    choosing a potentially wrong column.
    """
    fields = fields or FLAT_FIELDS
    ranked = {}
    # Content compatibility depends on a source column and canonical data type,
    # not on the individual field. Calculate it once per (column, type) rather
    # than repeatedly sampling and parsing the same values for every field.
    fit_cache = {}
    columns = list(df.columns)
    for field in fields:
        spec = CONTRACT[field]
        candidates = []
        for col in columns:
            if field == "supplier":
                header_tokens = _tokens(col)
                if header_tokens and header_tokens[-1] in {
                    "id", "code", "number", "no", "ref", "reference", "key"
                }:
                    continue
            ns = name_score(col, spec)
            if ns <= 0:
                continue
            cache_key = (col, spec["kind"])
            if cache_key not in fit_cache:
                fit_cache[cache_key] = content_fit(df[col], spec["kind"])
            fit = fit_cache[cache_key]
            if spec["kind"] in ("number", "date") and fit < 0.7:
                score = ns * 0.3
            else:
                score = ns * (0.6 + 0.4 * fit)
            if field == "po_id":
                score = ns * 0.95 if fit > 0 else 0
            if field == "approval_stage":
                score = ns * 0.9 if fit > 0.5 else 0

            # A flat export can contain both order and invoice fields. Generic
            # headers such as "Quantity" and "Unit Price" describe the PO line
            # unless the header explicitly identifies an invoice/billed value.
            # In multi-file invoice mapping, PO fields are not in the candidate
            # field set, so invoice-specific aliases remain fully available.
            header_key = re.sub(r"[^a-z0-9]", "", str(col).casefold())
            if "ordered_qty" in fields and "invoice_qty" in fields:
                if field == "ordered_qty" and header_key in {"qty", "quantity", "units"}:
                    score = max(score, 1.02)
                elif field == "invoice_qty" and header_key in {"qty", "quantity", "units"}:
                    score *= 0.35
            if "po_unit_price" in fields and "invoice_unit_price" in fields:
                if field == "po_unit_price" and header_key in {"unitprice", "unitcost", "priceperunit", "rate", "price"}:
                    score = max(score, 1.02)
                elif field == "invoice_unit_price" and header_key in {"unitprice", "unitcost", "priceperunit", "rate", "price"}:
                    score *= 0.35
            # Inventory snapshots use quantity_received; PO receipt measures
            # use received_qty. In an order-ledger schema, explicit receipt
            # headers belong to received_qty, not the inventory movement field.
            if "received_qty" in fields and "quantity_received" in fields:
                receipt_headers = {
                    "qtyreceived", "receivedqty", "quantityreceived",
                    "receivedquantity", "qtydelivered", "quantitydelivered",
                }
                if field == "received_qty" and header_key in receipt_headers:
                    score = max(score, 1.02)
                elif field == "quantity_received" and header_key in receipt_headers:
                    score *= 0.35
            # Confidence is a probability-like match score; prioritisation
            # bonuses must never produce an impossible value above 100%.
            score = min(max(float(score), 0.0), 1.0)
            candidates.append({"column": col, "confidence": round(score, 3),
                               "name_score": round(min(max(float(ns), 0.0), 1.0), 3),
                               "content_fit": round(min(max(float(fit), 0.0), 1.0), 3)})
        ranked[field] = sorted(candidates, key=lambda x: x["confidence"], reverse=True)[:top_n]
    return ranked


def suggest_mapping(df, accept_score=0.60, fields=None, ambiguity_margin=0.08):
    """Find a globally consistent one-to-one field/column mapping.

    Unlike the former greedy assignment, this maximises total match quality
    across the whole table. Close alternatives are withheld for user review.
    The three-value return signature is retained for existing callers.
    """
    fields = fields or FLAT_FIELDS
    ranked = mapping_candidates(df, fields=fields, top_n=max(3, len(df.columns)))
    columns = list(df.columns)
    if not fields or not columns:
        return {}, columns, list(fields)

    scores = np.zeros((len(fields), len(columns)), dtype=float)
    for i, field in enumerate(fields):
        for candidate in ranked[field]:
            j = columns.index(candidate["column"])
            scores[i, j] = candidate["confidence"]

    # scipy is already a transitive dependency of the ML stack in normal
    # deployments. Keep a deterministic greedy fallback for lean environments.
    try:
        from scipy.optimize import linear_sum_assignment
        row_idx, col_idx = linear_sum_assignment(-scores)
        assignments = list(zip(row_idx.tolist(), col_idx.tolist()))
    except Exception:
        pairs = sorted(((scores[i, j], i, j) for i in range(len(fields))
                        for j in range(len(columns))), reverse=True)
        used_fields, used_columns, assignments = set(), set(), []
        for score, i, j in pairs:
            if score <= 0 or i in used_fields or j in used_columns:
                continue
            assignments.append((i, j))
            used_fields.add(i)
            used_columns.add(j)

    mapping, used_cols = {}, set()
    assigned_columns = {columns[j] for i, j in assignments if scores[i, j] >= accept_score}
    for i, j in assignments:
        field, col = fields[i], columns[j]
        score = float(scores[i, j])
        if score < accept_score:
            continue
        options = ranked[field]
        next_score = next((x["confidence"] for x in options
                           if x["column"] != col and x["column"] not in assigned_columns), 0.0)
        # A close alternative means the engine must not silently accept it.
        if next_score and score - next_score < ambiguity_margin:
            continue
        mapping[field] = {"column": col, "confidence": round(score, 2),
                          "source": "global name+content match",
                          "alternatives": options[:3], "status": "suggested" if score < 0.8 else "high_confidence"}
        used_cols.add(col)

    unmapped = [c for c in columns if c not in used_cols]
    needs_choice = [f for f in fields if f not in mapping]
    return mapping, unmapped, needs_choice


def detect_dataset_type(df, filename=""):
    """Suggest a procurement dataset type from its filename and column headers.

    Returns a ranked list so the onboarding UI can ask the user to confirm when
    the evidence is weak or two dataset types are similarly plausible.
    """
    header_tokens = {"".join(_tokens(c)) for c in df.columns}
    file_token = "".join(_tokens(os.path.basename(str(filename))))
    results = []
    for kind, spec in DATASET_REGISTRY.items():
        signals = spec["signals"]
        hits = sum(1 for signal in signals
                   if any(signal in h or h in signal for h in header_tokens if h))
        file_hit = sum(1 for signal in signals if signal in file_token)
        score = (hits / max(len(signals), 1)) * 0.85 + (file_hit / max(len(signals), 1)) * 0.15
        # Keep the displayed signal within a valid probability-like range even
        # if future scoring weights or registry definitions change.
        score = min(max(float(score), 0.0), 1.0)
        results.append({"dataset": kind, "label": spec["label"], "confidence": round(score, 3),
                        "header_hits": hits, "filename_hits": file_hit})
    return sorted(results, key=lambda x: x["confidence"], reverse=True)


def nim_suggest_mapping(client, model, df, fields):
    """Optional: ask an LLM to propose matches for fields the rules could not match.
    Suggestions are only kept if the column exists and its content fits the field type."""
    samples = df.head(3).to_dict(orient="records")
    prompt = (
        "Map spreadsheet columns to these fields. Reply with JSON only: {field: column name or null}.\n"
        "Fields: " + json.dumps({f: CONTRACT[f]["desc"] for f in fields}) + "\n"
        "Columns: " + json.dumps(list(df.columns)) + "\nSample rows: " + json.dumps(samples, default=str)[:2500])
    try:
        resp = client.chat.completions.create(
            model=model, messages=[{"role": "user", "content": prompt}], temperature=0, max_tokens=900)
        text = re.sub(r"<think>.*?</think>", "", resp.choices[0].message.content or "", flags=re.S)
        data = json.loads(text[text.find("{"): text.rfind("}") + 1])
    except Exception:
        return {}
    out = {}
    for field, col in data.items():
        min_fit = 0.4 if field == "po_id" else 0.7      # order numbers can be all digits
        if field in fields and col in df.columns and content_fit(df[col], CONTRACT[field]["kind"]) >= min_fit:
            out[field] = col
    return out


# ---------------------------------------------------------------- build the ledger
def apply_mapping(df, mapping, date_format="auto"):
    out = pd.DataFrame(index=df.index)
    for field, info in mapping.items():
        kind, s = CONTRACT[field]["kind"], df[info["column"]]
        if kind == "number":
            out[field] = s.map(to_number)
        elif kind == "date":
            out[field] = to_dates(s, date_format=date_format)
        else:
            t = clean_text(s)
            out[field] = canonical_names(t) if field in ("supplier", "branch", "product", "department") else t
    return out


def finalize_ledger(led):
    """Derive the measures the detectors use. Works on any table that already has contract field names."""
    led = led.copy()
    if "po_unit_price" not in led.columns:
        led["po_unit_price"] = np.nan
    derived_total = led["ordered_qty"] * led["po_unit_price"]
    if "po_total_amount" in led.columns:
        led["po_total"] = led["po_total_amount"].combine_first(derived_total)
    else:
        led["po_total"] = derived_total
    led["po_month"] = led["po_date"].dt.to_period("M").astype(str)
    if {"received_date", "promised_date"} <= set(led.columns):
        led["days_late"] = (led["received_date"] - led["promised_date"]).dt.days
    if {"received_qty", "invoice_qty"} <= set(led.columns):
        led["short_units"] = (led["invoice_qty"] - led["received_qty"]).clip(lower=0)
    if {"invoice_unit_price", "po_unit_price"} <= set(led.columns):
        led["price_gap_pct"] = (led["invoice_unit_price"] - led["po_unit_price"]) / led["po_unit_price"]
    if {"approval_requested_at", "approval_completed_at"} <= set(led.columns):
        led["approval_days"] = (led["approval_completed_at"] - led["approval_requested_at"]).dt.total_seconds() / 86400
    return led


# ---------------------------------------------------------------- data quality
def quality_report(raw_rows, ledger, mapping, dropped, config):
    q = {"rows_in_file": raw_rows, "rows_used": len(ledger), "dropped": dropped, "fields": {}, "warnings": []}
    for f in CONTRACT:
        if f in ledger.columns:
            q["fields"][f] = round(float(ledger[f].notna().mean()), 3)
    for f in REQUIRED:
        if f not in ledger.columns:
            q["warnings"].append(f"Required field '{f}' is not mapped.")
        elif ledger[f].notna().mean() < 0.9:
            q["warnings"].append(f"Required field '{f}' is empty in {1 - ledger[f].notna().mean():.0%} of rows.")
    if {"po_date", "received_date"} <= set(ledger.columns):
        bad = int((ledger["received_date"] < ledger["po_date"]).sum())
        if bad:
            q["warnings"].append(f"{bad} orders show goods received BEFORE the order date.")
    for f in ("ordered_qty", "po_unit_price", "received_qty", "invoice_qty", "invoice_unit_price", "defective_units"):
        if f in ledger.columns and (ledger[f] < 0).any():
            q["warnings"].append(f"{int((ledger[f] < 0).sum())} negative values in '{f}'.")
    if {"defective_units", "ordered_qty"} <= set(ledger.columns):
        invalid_defects = ledger["defective_units"].notna() & ledger["ordered_qty"].gt(0) & (ledger["defective_units"] > ledger["ordered_qty"])
        if invalid_defects.any():
            q["warnings"].append(f"{int(invalid_defects.sum())} orders report more defective units than ordered units; validate these source records.")
    for f, info in mapping.items():
        if f in ledger.columns and info.get("column") is not None:
            pass
    q["detectors"] = {}
    for name, need in DETECTORS.items():
        missing = [f for f in need if f not in ledger.columns or ledger[f].notna().mean() < 0.3]
        if name in {"Statistical unit-price outlier", "Unusual order quantity"}:
            peer_fields = ("product_id", "sku", "product", "category")
            peer_field = next((field for field in peer_fields if field in ledger.columns
                               and ledger[field].notna().sum() >= DEFAULT_CONFIG["statistical_min_group_size"]
                               and ledger.groupby(field, dropna=True).size().max() >= DEFAULT_CONFIG["statistical_min_group_size"]), None)
            if peer_field is None:
                missing.append("at least 6 comparable product/category records")
        q["detectors"][name] = "ready" if not missing else "skipped - needs: " + ", ".join(missing)
    return q


# ---------------------------------------------------------------- detectors
def _severity_by_share(amount, spend, high=0.003, medium=0.0005):
    share = amount / spend if spend else 0
    return "High" if share >= high else "Medium" if share >= medium else "Low"


def detect(led, config=None):
    """Detect qualifying discrepancies at transaction level; pattern frequency never gates findings."""
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    spend = float(led["po_total"].sum()) if "po_total" in led else 0.0
    rows = []

    def available(fields):
        return all(f in led.columns and led[f].notna().any() for f in fields)

    def safe_amount(value):
        """Convert optional numeric values without treating pd.NA as a boolean."""
        try:
            return 0.0 if pd.isna(value) else float(value)
        except (TypeError, ValueError):
            return 0.0

    as_of = pd.Timestamp(cfg.get("as_of_date") or pd.Timestamp.now()).normalize()

    def add_transaction(finding_type, idx, evidence, leakage=0.0, orders_held=0.0, value_for_review=0.0):
        row = led.loc[idx]
        supplier = row.get("supplier")
        entity = supplier if pd.notna(supplier) and str(supplier).strip() else str(row.get("branch", "Unassigned"))
        amount = float(leakage or 0.0)
        severity = _severity_by_share(amount, spend) if amount > 0 else "Low"
        rows.append(dict(
            finding_type=finding_type, entity=str(entity), severity=severity,
            affected_orders=1, leakage=round(amount, 2), orders_held=round(float(orders_held or 0.0), 2),
            value_for_review=round(float(value_for_review or 0.0), 2),
            first_seen=row.get("invoice_date", row.get("po_date")),
            last_seen=row.get("invoice_date", row.get("po_date")),
            po_id=row.get("po_id"), evidence=evidence,
        ))

    # Delivery data-quality controls. Status is used to avoid treating expected
    # missing dates on pending/cancelled orders as exceptions.
    delivered_statuses = {"delivered", "complete", "completed", "received", "fulfilled"}
    partial_statuses = {"partially delivered", "partial", "partially received", "part received"}
    pending_statuses = {"pending", "open", "awaiting delivery", "not delivered", "in progress"}
    cancelled_statuses = {"cancelled", "canceled", "void", "voided"}

    if "po_status" in led.columns and "received_date" in led.columns:
        for idx, row in led.iterrows():
            status_value = row.get("po_status")
            status = "" if pd.isna(status_value) else str(status_value).strip().casefold()
            if status not in delivered_statuses | partial_statuses:
                continue
            if pd.isna(row.get("received_date")):
                add_transaction(
                    "Missing delivery date", idx,
                    f"Order status is '{status_value}' but no delivery/receipt date is recorded. "
                    "Confirm the goods-received record before treating delivery timing as established.",
                )
                rows[-1]["severity"] = "Medium"

    if "defective_units" in led.columns and "po_status" in led.columns:
        for idx, row in led.iterrows():
            status_value = row.get("po_status")
            status = "" if pd.isna(status_value) else str(status_value).strip().casefold()
            if status in delivered_statuses | partial_statuses and pd.isna(row.get("defective_units")):
                add_transaction(
                    "Missing defect information", idx,
                    f"Order status is '{status_value}' but defective-unit information is blank. "
                    "Confirm whether an inspection was completed and record zero only when verified.",
                )
                rows[-1]["severity"] = "Low"

    if "po_date" in led.columns and "received_date" in led.columns:
        for idx, row in led.iterrows():
            po_date, received_date = row.get("po_date"), row.get("received_date")
            if pd.isna(po_date) or pd.isna(received_date):
                continue
            po_ts, received_ts = pd.to_datetime(po_date, errors="coerce"), pd.to_datetime(received_date, errors="coerce")
            if pd.notna(po_ts) and pd.notna(received_ts) and received_ts < po_ts:
                add_transaction(
                    "Invalid delivery date sequence", idx,
                    f"Recorded receipt date {received_ts.date()} is earlier than PO date {po_ts.date()}. "
                    "Verify the source dates and date-format interpretation.",
                )
                rows[-1]["severity"] = "Medium"

    if "po_status" in led.columns:
        for idx, row in led.iterrows():
            status_value = row.get("po_status")
            status = "" if pd.isna(status_value) else str(status_value).strip().casefold()
            received_date = row.get("received_date")
            received_qty = row.get("received_qty")
            ordered_qty = row.get("ordered_qty")
            has_receipt = pd.notna(received_date) or (pd.notna(received_qty) and safe_amount(received_qty) > 0)
            inconsistent = (
                (status in pending_statuses | cancelled_statuses and has_receipt)
                or (status in delivered_statuses and pd.notna(received_qty) and pd.notna(ordered_qty)
                    and safe_amount(received_qty) < safe_amount(ordered_qty))
                or (status in partial_statuses and pd.notna(received_qty) and pd.notna(ordered_qty)
                    and safe_amount(received_qty) >= safe_amount(ordered_qty) > 0)
            )
            if inconsistent:
                add_transaction(
                    "Delivery status inconsistency", idx,
                    f"Recorded order status '{status_value}' conflicts with the available receipt date/quantity. "
                    "Reconcile the order status against the goods-received record.",
                )
                rows[-1]["severity"] = "Medium"

    # Robust statistical screening. Compare like-for-like product/category peers only;
    # do not compare unrelated commodities or treat small samples as reliable baselines.
    def detect_peer_outliers(field, finding_type, description):
        minimum = int(cfg.get("statistical_min_group_size", 6))
        group_field = next((name for name in ("product_id", "sku", "product", "category")
                            if name in led.columns and led[name].notna().sum() >= minimum
                            and led.groupby(name, dropna=True).size().max() >= minimum), None)
        if group_field is None or field not in led.columns:
            return
        z_limit = float(cfg.get("robust_z_threshold", 3.5))
        iqr_multiplier = float(cfg.get("iqr_multiplier", 1.5))
        numeric = pd.to_numeric(led[field], errors="coerce")
        for peer_value, peer_rows in led.groupby(group_field, dropna=True, sort=False):
            values = numeric.loc[peer_rows.index].dropna()
            # Unit prices and order quantities must be positive to define a
            # meaningful like-for-like peer baseline. Invalid values remain
            # available to data-quality checks, not statistical peer scoring.
            values = values[values > 0]
            if len(values) < minimum:
                continue
            median = float(values.median())
            mad = float((values - median).abs().median())
            q1, q3 = float(values.quantile(0.25)), float(values.quantile(0.75))
            iqr = q3 - q1
            if mad > 0:
                scores = 0.67448975 * (numeric.loc[peer_rows.index] - median) / mad
                candidates = scores[scores.abs() >= z_limit]
                for idx, score in candidates.items():
                    value = safe_amount(numeric.loc[idx])
                    severity = "High" if abs(float(score)) >= z_limit * 1.5 else "Medium"
                    add_transaction(
                        finding_type, idx,
                        f"{description} {value:,.4g} is a statistical outlier within {group_field} '{peer_value}': "
                        f"peer median {median:,.4g}, robust z-score {float(score):.2f}, "
                        f"peer sample {len(values)}. Statistical screening only; verify specification, unit and context.",
                    )
                    rows[-1]["severity"] = severity
            else:
                peer_values = numeric.loc[peer_rows.index]
                valid_peer_values = peer_values[peer_values.notna() & peer_values.gt(0)]
                if iqr > 0:
                    lower, upper = q1 - iqr_multiplier * iqr, q3 + iqr_multiplier * iqr
                    candidates = valid_peer_values[(valid_peer_values < lower) | (valid_peer_values > upper)]
                    evidence_method = (
                        f"outside the peer IQR fences [{lower:,.4g}, {upper:,.4g}]"
                    )
                else:
                    # When at least 75% of peers share the same value, both
                    # MAD and IQR can be zero. Retain the majority baseline
                    # and screen only distinct positive observations.
                    candidates = valid_peer_values[valid_peer_values.ne(median)]
                    evidence_method = "differs from a zero-dispersion peer baseline"
                for idx, raw_value in candidates.items():
                    value = safe_amount(raw_value)
                    add_transaction(
                        finding_type, idx,
                        f"{description} {value:,.4g} {evidence_method} for {group_field} "
                        f"'{peer_value}' (median {median:,.4g}; peer sample {len(values)}). "
                        "Verify comparability and source data.",
                    )
                    rows[-1]["severity"] = "Medium"

    # Prices and quantities are screened separately; a price baseline needs a
    # product/category key and enough comparable observations to be meaningful.
    detect_peer_outliers("po_unit_price", "Statistical unit-price outlier", "Unit price")
    detect_peer_outliers("ordered_qty", "Unusual order quantity", "Ordered quantity")

    # Defect and compliance controls. Missing values are unknown, never treated as zero/compliant.
    if available(["ordered_qty", "defective_units"]):
        for idx, row in led.iterrows():
            quantity = safe_amount(row.get("ordered_qty"))
            defects_value = row.get("defective_units")
            if quantity <= 0 or pd.isna(defects_value):
                continue
            defects = safe_amount(defects_value)
            # Do not turn impossible source quantities into quality findings.
            # quality_report separately surfaces these rows for data correction.
            if defects <= 0 or defects > quantity:
                continue
            defect_rate = defects / quantity
            if defect_rate >= float(cfg["defect_high_rate"]):
                severity = "High"
            elif defect_rate >= float(cfg["defect_medium_rate"]):
                severity = "Medium"
            else:
                severity = "Low"
            unit_price = safe_amount(row.get("po_unit_price"))
            # Recorded PO value of affected units for review, not confirmed loss:
            # the source does not establish rejection, payment, credit or replacement.
            value_for_review = (
                defects * unit_price
                if unit_price > 0 and defects <= quantity
                else 0.0
            )
            add_transaction(
                "Defective goods", idx,
                f"{defects:g} defective unit(s) recorded from {quantity:g} ordered "
                f"({defect_rate:.1%} defect rate). Review inspection, receipt, invoice "
                "and any supplier credit/replacement records.",
                value_for_review=value_for_review,
            )
            rows[-1]["severity"] = severity

    if available(["compliance_status"]):
        non_compliant_values = {
            "no", "non-compliant", "non compliant", "noncompliant", "not compliant",
            "failed", "fail", "false", "0", "rejected", "breach", "nonconforming",
        }
        for idx, row in led.iterrows():
            status_value = row.get("compliance_status")
            status = "" if pd.isna(status_value) else str(status_value).strip().casefold()
            if status not in non_compliant_values:
                continue
            add_transaction(
                "Procurement compliance exception", idx,
                f"Source compliance status is '{row.get('compliance_status')}'; "
                "verify the applicable policy, supporting documentation and approval.",
            )
            rows[-1]["severity"] = "Medium"

    # Short receipt and/or overbilling: one finding for each affected purchase order.
    if available(["supplier", "ordered_qty", "received_qty"]):
        for idx, row in led.iterrows():
            received, ordered = row.get("received_qty"), row.get("ordered_qty")
            invoice_qty = row.get("invoice_qty")
            if pd.isna(received) or pd.isna(ordered):
                continue
            promised = row.get("promised_date")
            delivery_due = pd.notna(promised) and pd.Timestamp(promised).normalize() < as_of
            # An unfulfilled order is not labelled a short delivery until its
            # promised date has passed. Invoice overbilling is actionable immediately.
            receipt_confirmed = float(received) > 0 or pd.notna(row.get("received_date"))
            short_vs_order = (
                max(float(ordered) - float(received), 0.0)
                if delivery_due and receipt_confirmed else 0.0
            )
            # Do not infer an undelivered quantity discrepancy from an invoice
            # alone when there is no receipt record to establish what arrived.
            overbilled = (
                max(float(invoice_qty) - float(received), 0.0)
                if pd.notna(invoice_qty) and receipt_confirmed else 0.0
            )
            short_units = max(short_vs_order, overbilled)
            if short_units <= 0:
                continue
            price = row.get("invoice_unit_price")
            if pd.isna(price):
                price = row.get("po_unit_price", 0.0)
            # Only quantities actually invoiced but not received are a direct
            # financial exposure. Ordered-but-not-yet-received quantities remain
            # a quantity exception and are not labelled as money lost.
            leakage = overbilled * float(price) if pd.notna(price) else 0.0
            add_transaction(
                "Short delivery", idx,
                f"Ordered {float(ordered):g}, received {float(received):g}"
                + (f", invoiced {float(invoice_qty):g}" if pd.notna(invoice_qty) else "")
                + f"; {short_units:g} unit(s) remain unreceived.",
                leakage=leakage,
            )

    # Invoice-line overpricing is calculated before aggregation where multiple invoices exist.
    # This prevents a cheaper invoice from averaging away a separate overpriced invoice.
    if "invoice_overpriced_count" in led.columns and available(["supplier", "po_unit_price", "invoice_overpriced_count"]):
        for idx, row in led.iterrows():
            count = safe_amount(row.get("invoice_overpriced_count"))
            if count <= 0:
                continue
            leakage = safe_amount(row.get("invoice_overprice_exposure"))
            ids = row.get("overpriced_invoice_ids")
            id_text = f" (invoice(s): {ids})" if pd.notna(ids) and str(ids).strip() else ""
            add_transaction(
                "Invoice price above PO price", idx,
                f"{int(count)} invoice line(s) were priced above the purchase-order rate{id_text}; "
                f"identified excess amount {leakage:,.2f}.",
                leakage=leakage,
            )
    elif available(["supplier", "po_unit_price", "invoice_unit_price", "invoice_qty"]):
        for idx, row in led.iterrows():
            po_price, invoice_price, qty = row.get("po_unit_price"), row.get("invoice_unit_price"), row.get("invoice_qty")
            if pd.isna(po_price) or pd.isna(invoice_price) or pd.isna(qty) or float(invoice_price) <= float(po_price):
                continue
            difference = float(invoice_price) - float(po_price)
            leakage = difference * float(qty)
            pct = (difference / float(po_price) * 100) if float(po_price) else float("inf")
            add_transaction(
                "Invoice price above PO price", idx,
                f"Invoice unit price {float(invoice_price):,.4f} exceeds agreed unit price "
                f"{float(po_price):,.4f} by {difference:,.4f} ({pct:.4f}%).",
                leakage=leakage,
            )

    # Approval deadline remains a configurable business rule, not a monetary threshold.
    if available(["approval_requested_at", "approval_completed_at"]):
        for idx, row in led.iterrows():
            days = row.get("approval_days")
            if pd.isna(days) or float(days) <= float(cfg["approval_limit_days"]):
                continue
            add_transaction(
                "Slow approvals", idx,
                f"Approval took {float(days):.2f} days; configured deadline is "
                f"{float(cfg['approval_limit_days']):g} days.",
                orders_held=safe_amount(row.get("po_total", 0.0)),
            )

    # Confirmed late deliveries require an actual receipt date. Missing receipt
    # dates are classified separately as overdue orders awaiting confirmation.
    if available(["supplier", "promised_date"]):
        for idx, row in led.iterrows():
            promised = row.get("promised_date")
            if pd.isna(promised):
                continue
            days_overdue = (as_of - pd.Timestamp(promised).normalize()).days
            if days_overdue <= 0:
                continue
            received_date = row.get("received_date")
            if pd.notna(received_date):
                days = row.get("days_late")
                if pd.isna(days) or float(days) <= 0:
                    continue
                evidence = f"Goods arrived {float(days):g} day(s) after the promised delivery date."
                add_transaction("Late delivery", idx, evidence)
            else:
                evidence = (
                    f"Receipt is not recorded. The order is {days_overdue} day(s) past "
                    f"its promised date as of {as_of.date()}; delivery lateness is unconfirmed."
                )
                add_transaction("Overdue order awaiting receipt confirmation", idx, evidence)

    # Supplier deterioration remains an additional trend-level signal, never a gate on late-delivery findings.
    if available(["supplier", "po_date", "promised_date", "received_date"]):
        has_fill = {"received_qty", "ordered_qty"} <= set(led.columns)
        for sup, g in led.dropna(subset=["days_late"]).groupby("supplier"):
            aggregations = {
                "delay": ("days_late", "mean"),
                "rec": ("received_qty", "sum") if has_fill else ("days_late", "size"),
            }
            if has_fill:
                aggregations["ordq"] = ("ordered_qty", "sum")
            m = g.groupby("po_month").agg(**aggregations)
            if len(m) < max(cfg["min_months"], 2 * cfg["decline_window"]):
                continue
            w = cfg["decline_window"]
            early, recent = m["delay"].iloc[:w].mean(), m["delay"].iloc[-w:].mean()
            if recent - early > cfg["decline_days"]:
                ev = f"Average delivery delay rose from {early:.1f} to {recent:.1f} days"
                if has_fill:
                    denominator_early = m["ordq"].iloc[:w].sum()
                    denominator_recent = m["ordq"].iloc[-w:].sum()
                    fe = m["rec"].iloc[:w].sum() / denominator_early if denominator_early else np.nan
                    fr = m["rec"].iloc[-w:].sum() / denominator_recent if denominator_recent else np.nan
                    ev += f"; fill rate went from {fe:.3f} to {fr:.3f}"
                rows.append(dict(finding_type="Supplier performance decline", entity=str(sup),
                                 affected_orders=None, leakage=0.0, orders_held=0.0, value_for_review=0.0,
                                 first_seen=None, last_seen=None, po_id=None, evidence=ev,
                                 severity="High" if recent - early >= 5 else "Medium"))

    cols = ["finding_id", "finding_type", "entity", "severity", "affected_orders", "leakage", "orders_held", "value_for_review",
            "first_seen", "last_seen", "po_id", "po_ids", "supplier_count", "supplier_names", "evidence"]
    if not rows:
        return pd.DataFrame(columns=cols)
    raw = pd.DataFrame(rows)
    # Group transaction rows into one issue per problem type across suppliers.
    # Every affected purchase order remains available in the evidence drill-down.
    transaction_rows = raw[raw["po_id"].notna()].copy()
    trend_rows = raw[raw["po_id"].isna()].copy()
    grouped = []
    severity_rank = {"Low": 1, "Medium": 2, "High": 3}
    for finding_type, group in transaction_rows.groupby(
        "finding_type", dropna=False, sort=False
    ):
        po_ids = list(dict.fromkeys(group["po_id"].dropna().astype(str)))
        supplier_names = sorted(group["entity"].dropna().astype(str).unique())
        entity = supplier_names[0] if len(supplier_names) == 1 else "Multiple suppliers"
        first_values = pd.to_datetime(group["first_seen"], errors="coerce").dropna()
        last_values = pd.to_datetime(group["last_seen"], errors="coerce").dropna()
        grouped.append({
            "finding_type": finding_type, "entity": entity,
            "severity": max(group["severity"], key=lambda value: severity_rank.get(value, 0)),
            "affected_orders": len(po_ids),
            "leakage": round(float(group["leakage"].sum()), 2),
            "orders_held": round(float(group["orders_held"].sum()), 2),
            "value_for_review": round(float(group["value_for_review"].sum()), 2),
            "first_seen": first_values.min() if len(first_values) else None,
            "last_seen": last_values.max() if len(last_values) else None,
            "po_id": None, "po_ids": po_ids, "supplier_count": len(supplier_names),
            "supplier_names": supplier_names,
            "evidence": (
                " ".join(dict.fromkeys(group["evidence"].dropna().astype(str)))
                if len(group) <= 5 else
                f"{len(po_ids):,} affected purchase order(s) across {len(supplier_names):,} supplier(s); supporting records are attached."
            ),
        })
    for row in trend_rows.to_dict("records"):
        row["po_ids"] = []
        row["supplier_count"] = 1
        row["supplier_names"] = [str(row.get("entity", ""))]
        grouped.append(row)
    f = pd.DataFrame(grouped)
    if f.empty:
        return pd.DataFrame(columns=cols)
    f = f.sort_values(["leakage", "orders_held"], ascending=False).reset_index(drop=True)
    f.insert(0, "finding_id", [f"TRQ-{i + 1:05d}" for i in range(len(f))])
    return f[cols]

def to_trace(findings, config=None):
    """Convert findings to the decision_trace layout used by the NIM explanation script."""
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    method = {
        "Short delivery": "Transaction rule: ordered or invoiced quantity exceeds recorded received quantity",
        "Invoice price above PO price": "Transaction rule: any positive invoice unit-price difference is reported",
        "Slow approvals": f"Transaction rule: finance approval exceeded {cfg['approval_limit_days']} days",
        "Late delivery": "Confirmed transaction rule: actual received date is later than promised date",
        "Overdue order awaiting receipt confirmation": "Overdue purchase order without a recorded goods-received date; lateness is unconfirmed",
        "Supplier performance decline": f"Trend rule: average delivery delay rose by more than {cfg['decline_days']:g} days "
                                        f"between the first and last {cfg['decline_window']} months",
        "Defective goods": f"Quality review rule: defect rate is defective units divided by ordered quantity; High >= {cfg['defect_high_rate']:.0%}, Medium >= {cfg['defect_medium_rate']:.0%}.",
        "Procurement compliance exception": "Compliance review rule: source status explicitly indicates non-compliance; verify against the applicable policy and records.",
        "Missing delivery date": "Data-quality rule: a delivered or partially delivered order has no recorded receipt date; pending and cancelled orders are excluded.",
        "Missing defect information": "Data-quality rule: a delivered or partially delivered order has no recorded defect inspection value; blank is unknown, not zero.",
        "Invalid delivery date sequence": "Data-quality rule: recorded receipt date precedes the purchase-order date.",
        "Delivery status inconsistency": "Data-quality rule: recorded fulfilment status conflicts with receipt date or quantity.",
        "Duplicate invoice": "Document control: repeated supplier invoice identifier with matching available material fields; review candidate only",
        "Duplicate purchase order": "Document control: repeated purchase-order identifier and matching available material fields; review candidate only",
        "Contract price violation": "Contract control: purchase-order unit price exceeds the matched contract rate within its supplied validity period",
        "Purchase from unapproved supplier": "Supplier-master control: purchase order is linked to a supplier explicitly recorded as non-approved",
        "Inventory at or below reorder level": "Inventory control: recorded stock is at or below the supplied reorder threshold; review demand and replenishment lead time",
        "Duplicate payment reference": "Payment-ledger control: repeated payment references with matching transaction context require bank-record verification",
        "Payments exceed invoice amount": "Payment reconciliation: aggregated non-void payments exceed the matched invoice total",
        "Payment without matching invoice": "Payment reconciliation: payment reference is missing or cannot be matched to the supplied invoice register",
    }
    return pd.DataFrame({
        "trace_id": [f"TR-{i + 1:05d}" for i in range(len(findings))],
        "source": "RULE_ENGINE", "record_ref": findings["finding_id"], "entity": findings["entity"],
        "decision": findings["finding_type"], "method": findings["finding_type"].map(method),
        "evidence": findings["evidence"], "severity": findings["severity"], "risk_score": np.nan,
        "key_drivers": None,
        "amount": np.where(findings["leakage"] > 0, findings["leakage"],
                               np.where(findings["orders_held"] > 0, findings["orders_held"], np.nan)),
        "amount_basis": np.where(findings["leakage"] > 0, "leakage",
                                 np.where(findings["orders_held"] > 0, "orders held", None)),
        "later_outcome": pd.NA, "affected_orders": findings["affected_orders"], "currency": cfg["currency"]})


# ---------------------------------------------------------------- per-company risk model (ML)
def _prior_history(led, cfg, window_days=90):
    """For each order: how this supplier's EARLIER deliveries went (only orders that arrived before this one
    was placed, so the model never sees the future)."""
    n = len(led)
    po = led["po_date"].values.astype("datetime64[D]")
    rec = led["received_date"].values.astype("datetime64[D]") if "received_date" in led else np.full(n, np.datetime64("NaT"))
    late = (led["days_late"].values > cfg["late_days"]) if "days_late" in led else np.full(n, np.nan)
    fill = (led["received_qty"] / led["ordered_qty"]).values if "received_qty" in led else np.full(n, np.nan)
    pl, pf, pn = np.full(n, np.nan), np.full(n, np.nan), np.zeros(n)
    sup = led["supplier"].values
    for s_name in pd.unique(sup):
        pos = np.where(sup == s_name)[0]
        for i in pos:
            m = ~np.isnat(rec[pos]) & (rec[pos] < po[i]) & (rec[pos] >= po[i] - np.timedelta64(window_days, "D"))
            sel = pos[m]
            pn[i] = len(sel)
            if len(sel):
                with np.errstate(all="ignore"):
                    pl[i] = np.nanmean(late[sel].astype(float)) if not np.all(np.isnan(late[sel].astype(float))) else np.nan
                    pf[i] = np.nanmean(fill[sel]) if not np.all(np.isnan(fill[sel])) else np.nan
    return pl, pf, pn


def risk_model(led, config=None, top_n=8):
    """Train a simple, explainable model on this company's own history to predict which orders will arrive
    late or short, test it on the most recent orders, and explain each high-risk order."""
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    out = dict(metrics=None, scored=pd.DataFrame(), skipped=None)
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import accuracy_score, precision_score, recall_score, roc_auc_score
        from sklearn.preprocessing import StandardScaler
    except ImportError:
        out["skipped"] = "scikit-learn is not installed (pip install scikit-learn)"
        return out
    led = led.sort_values("po_date").reset_index(drop=True)
    parts = []
    if "days_late" in led:
        parts.append(led["days_late"] > cfg["late_days"])
    if {"received_qty", "ordered_qty"} <= set(led.columns):
        parts.append(led["received_qty"] < 0.95 * led["ordered_qty"])
    known = (led["received_date"].notna() if "received_date" in led else False) | \
            (led["received_qty"].notna() if "received_qty" in led else False)
    if not parts or not np.any(known):
        out["skipped"] = "needs delivery results (received date with promised date, or received quantity)"
        return out
    label = parts[0].fillna(False) if len(parts) == 1 else (parts[0].fillna(False) | parts[1].fillna(False))
    led["label"] = np.where(known, label.astype(int), np.nan)
    pl, pf, pn = _prior_history(led, cfg)
    X = pd.DataFrame({"ordered_qty": led["ordered_qty"], "log_po_total": np.log1p(led["po_total"]),
                      "prior_deliveries_90d": pn})
    if "days_late" in led:
        X["prior_late_rate_90d"] = pl
    if "received_qty" in led:
        X["prior_fill_rate_90d"] = pf
    if "approval_days" in led and led["approval_days"].notna().mean() > 0.3:
        X["fin_approval_days"] = led["approval_days"]
    for cat, name in (("supplier", "supplier"), ("branch", "branch")):
        if cat in led and 1 < led[cat].nunique() <= 40:
            X = X.join(pd.get_dummies(led[cat], prefix=name, prefix_sep="=").astype(float))
    lab = led["label"]
    cutoff = led["po_date"].quantile(0.75)
    train = lab.notna() & (led["po_date"] < cutoff)
    test = lab.notna() & (led["po_date"] >= cutoff)
    if lab.notna().sum() < 300 or lab[train].sum() < 25 or lab[test].sum() < 5 or lab[train].nunique() < 2:
        out["skipped"] = (f"not enough history ({int(lab.notna().sum())} orders with results, "
                          f"{int(lab[train].sum())} problem orders in training); needs about 300 orders and 25 problems")
        return out
    med = X[train].median()
    X = X.fillna(med).fillna(0)
    sc = StandardScaler().fit(X[train])
    Xs = pd.DataFrame(sc.transform(X), columns=X.columns, index=X.index)
    model = LogisticRegression(class_weight="balanced", max_iter=2000).fit(Xs[train], lab[train].astype(int))
    prob = model.predict_proba(Xs[test])[:, 1]
    y = lab[test].astype(int).values
    pred = (prob >= 0.5).astype(int)
    metrics = dict(
        trained_on=int(train.sum()), tested_on=int(test.sum()), test_from=str(cutoff.date()),
        problem_rate_test=round(float(y.mean()), 3), precision=round(float(precision_score(y, pred, zero_division=0)), 3),
        recall=round(float(recall_score(y, pred, zero_division=0)), 3), accuracy=round(float(accuracy_score(y, pred)), 3),
        auc=round(float(roc_auc_score(y, prob)), 3) if len(set(y)) > 1 else None)
    contrib = Xs[test] * model.coef_[0]
    groups = {}
    for c in contrib.columns:
        key = "supplier_profile" if c.startswith("supplier=") else "branch_profile" if c.startswith("branch=") else c
        groups.setdefault(key, []).append(c)
    gc = pd.DataFrame({k: contrib[v].sum(axis=1) for k, v in groups.items()})
    drivers = gc.apply(lambda r: ", ".join(f"{k} ({v:.2f})" for k, v in r.nlargest(3).items() if v > 0), axis=1)
    scored = led.loc[test, [c for c in ("po_id", "supplier", "branch", "po_date", "ordered_qty") if c in led]].copy()
    scored["risk_score"], scored["key_drivers"], scored["actual_problem"] = prob, drivers.values, y
    out.update(metrics=metrics, scored=scored.sort_values("risk_score", ascending=False).reset_index(drop=True))
    flagged = out["scored"][out["scored"]["risk_score"] >= 0.5]
    # show a spread of suppliers (best 2 per supplier), not just the single worst one
    out["top"] = flagged.groupby("supplier").head(2).sort_values("risk_score", ascending=False).head(top_n)
    return out


def ml_trace(top, cutoff_text, start=1, metrics=None):
    rows = []
    metrics = metrics or {}
    for i, r in enumerate(top.itertuples(), start=start):
        branch = f", {r.branch} branch" if hasattr(r, "branch") and isinstance(r.branch, str) else ""
        rows.append(dict(trace_id=f"TR-{i:05d}", source="ML_MODEL", record_ref=r.po_id, entity=r.supplier,
                         decision="Predicted late or short delivery",
                         method=f"ML: logistic regression trained on this company's orders before {cutoff_text}",
                         evidence=f"Order of {r.ordered_qty:g} units{branch}, placed {r.po_date.date()}",
                         severity="High" if r.risk_score >= 0.8 else "Medium", risk_score=float(r.risk_score),
                         key_drivers=r.key_drivers, amount=np.nan, amount_basis=None, later_outcome=int(r.actual_problem),
                         affected_orders=np.nan, model_precision=metrics.get("precision"),
                         model_recall=metrics.get("recall")))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- the pipelines
def _map_table(raw, fields, cfg, overrides=None, label=""):
    mapping, unmapped, needs = suggest_mapping(raw, cfg["accept_score"], fields)
    for field, col in (overrides or {}).items():            # your corrections always win
        if col is None:
            mapping.pop(field, None)
        elif col in raw.columns:
            mapping = {f: i for f, i in mapping.items() if i["column"] != col or f == field}
            mapping[field] = dict(column=col, confidence=1.0, source="you")
        else:
            print(f"  note: column '{col}' (for {label}{field}) is not in the file; ignored")
    return mapping


def _ai_fill(raw, mapping, fields, client, model):
    gaps = [f for f in fields if f not in mapping]
    free = raw[[c for c in raw.columns if c not in {i["column"] for i in mapping.values()}]]
    if gaps and len(free.columns) and client is not None and model:
        for field, col in nim_suggest_mapping(client, model, free, gaps).items():
            mapping[field] = dict(column=col, confidence=0.7, source="AI suggestion - please confirm")
    return mapping


def _analyze(typed, shown_mapping, unmapped, needs, raw_rows, dropped, cfg, verbose, with_ml, extra_warnings=()):
    missing_required = [f for f in REQUIRED if f not in typed.columns]
    has_order_value = any(f in typed.columns and typed[f].notna().any() for f in ("po_unit_price", "po_total_amount"))
    if not has_order_value:
        missing_required.append("po_unit_price or po_total_amount")
    if missing_required:
        report = quality_report(raw_rows, typed, shown_mapping, dropped, cfg)
        report["warnings"] = list(extra_warnings) + report["warnings"]
        if verbose:
            print_summary(shown_mapping, unmapped, needs, report, None)
        return dict(mapping=shown_mapping, unmapped=unmapped, needs_choice=needs, quality=report, ledger=typed,
                    findings=pd.DataFrame(), trace_all=pd.DataFrame(), risk=None,
                    stopped=f"Required fields not mapped: {missing_required}")
    dropped = dict(dropped or {})
    valid_po_date = typed["po_date"].notna()
    valid_ordered_qty = typed["ordered_qty"].notna()
    missing_core_fields = ~(valid_po_date & valid_ordered_qty)
    dropped["rows_without_valid_po_date"] = int((~valid_po_date).sum())
    dropped["rows_without_valid_ordered_quantity"] = int((~valid_ordered_qty).sum())
    dropped["rows_excluded_missing_required_transaction_fields"] = int(missing_core_fields.sum())
    typed = typed.loc[~missing_core_fields].copy().reset_index(drop=True)
    if "po_unit_price" not in typed.columns:
        typed["po_unit_price"] = np.nan
    if "po_total_amount" not in typed.columns:
        typed["po_total_amount"] = np.nan
    has_order_value = typed["po_unit_price"].notna() | typed["po_total_amount"].notna()
    dropped["rows_without_valid_order_value"] = int((~has_order_value).sum())
    typed = typed.loc[has_order_value].copy().reset_index(drop=True)
    led = finalize_ledger(typed)
    report = quality_report(raw_rows, led, shown_mapping, dropped, cfg)
    report["warnings"] = list(extra_warnings) + report["warnings"]
    required_excluded = dropped["rows_excluded_missing_required_transaction_fields"]
    if required_excluded:
        noun = "row" if required_excluded == 1 else "rows"
        verb = "was" if required_excluded == 1 else "were"
        report["warnings"].append(
            f"{required_excluded} {noun} {verb} excluded because its purchase-order date "
            "or ordered quantity could not be parsed."
        )
    price_excluded = dropped["rows_without_valid_order_value"]
    if price_excluded:
        noun = "row" if price_excluded == 1 else "rows"
        verb = "was" if price_excluded == 1 else "were"
        report["warnings"].append(
            f"{price_excluded} {noun} {verb} excluded because neither a valid unit price "
            "nor a valid order total was available."
        )
    findings = detect(led, cfg)
    trace = to_trace(findings, cfg) if len(findings) else pd.DataFrame()
    risk = None
    if with_ml:
        risk = risk_model(led, cfg)
        if risk["metrics"] and len(risk.get("top", [])):
            mt = ml_trace(risk["top"], risk["metrics"]["test_from"], start=len(trace) + 1, metrics=risk["metrics"])
            mt["currency"] = cfg["currency"]
            trace = pd.concat([trace, mt], ignore_index=True)
    result = dict(mapping=shown_mapping, unmapped=unmapped, needs_choice=needs, quality=report, ledger=led,
                  findings=findings, trace_all=trace, risk=risk, config=cfg)
    if verbose:
        print_summary(shown_mapping, unmapped, needs, report, findings, cfg, risk)
    return result


def onboard(path=None, df=None, sheet=None, overrides=None, config=None, client=None, model=None,
            verbose=True, with_ml=True):
    """ONE file with one row per order. Read -> match columns -> clean -> quality -> detect -> ML risk."""
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    raw = df if df is not None else read_any(path, sheet)
    mapping = _map_table(raw, FLAT_FIELDS, cfg, overrides)
    mapping = _ai_fill(raw, mapping, FLAT_FIELDS, client, model)
    # When a source has only a stable supplier ID, retain that ID as the
    # supplier display label rather than blocking the entire order analysis.
    supplier_id_fallback = "supplier" not in mapping and "supplier_id" in mapping
    if supplier_id_fallback:
        mapping["supplier"] = {
            **mapping["supplier_id"],
            "source": "supplier ID fallback - no supplier display name supplied",
        }
    geographic_profile = _generic_location_profile(raw)
    geographic_columns = {item["source_column"] for item in geographic_profile.values()}
    unmapped = [c for c in raw.columns if c not in {i["column"] for i in mapping.values()} and c not in geographic_columns]
    needs = [f for f in FLAT_FIELDS if f not in mapping]
    typed = apply_mapping(raw, mapping, date_format=cfg.get("date_format", "auto"))
    flat_warnings = []
    ambiguous_fields = []
    for field, info in mapping.items():
        if CONTRACT[field]["kind"] == "date":
            ambiguous_count = ambiguous_numeric_date_count(raw[info["column"]])
            if ambiguous_count:
                ambiguous_fields.append(f"{field}: {ambiguous_count}")
    if ambiguous_fields and str(cfg.get("date_format", "auto")).lower() == "auto":
        flat_warnings.append(
            "Ambiguous numeric dates were interpreted day-first by default. "
            "Select DMY or MDY in the Connect upload workflow to match the source file. "
            "Affected fields: " + ", ".join(ambiguous_fields) + "."
        )
    if supplier_id_fallback:
        flat_warnings.append(
            "No supplier display-name column was supplied; supplier IDs are used as labels until a supplier master can resolve them."
        )
    dropped = {}
    if "po_id" in typed.columns:
        n0 = len(typed)
        typed = typed[typed["po_id"].notna()].reset_index(drop=True)
        dropped["rows_without_order_number"] = n0 - len(typed)
        typed, merge_details = combine_dataset_frames("orders", [typed])
        dropped["duplicate_orders_removed"] = (
            merge_details["exact_duplicate_rows_removed"]
            + merge_details["duplicate_order_ids_removed"]
        )
        dropped["order_merge_details"] = merge_details
    result = _analyze(typed, mapping, unmapped, needs, len(raw), dropped, cfg, verbose, with_ml, flat_warnings)
    result["location_dimensions"] = {"orders": geographic_profile}
    # A wide single-file export can contain several procurement entities in
    # columns. Materialise those logical tables from the same rows so payment,
    # supplier, contract and other registered controls are not silently ignored.
    if not result.get("stopped"):
        inline_tables = _extract_inline_procurement_tables(typed)
        if len(inline_tables) > 1:
            control_findings, control_warnings = _multi_table_control_findings(
                inline_tables, {"orders": typed.copy()}, cfg
            )
            if control_warnings:
                result["quality"]["warnings"].extend(control_warnings)
            if len(control_findings):
                existing = result.get("findings", pd.DataFrame())
                result["findings"] = pd.concat(
                    [existing, control_findings], ignore_index=True, sort=False
                ).reset_index(drop=True)
                result["findings"]["finding_id"] = [
                    f"TRQ-{i + 1:05d}" for i in range(len(result["findings"]))
                ]
                result["trace_all"] = to_trace(result["findings"], cfg)
            result["quality"].setdefault("detectors", {}).update(
                _supplemental_control_readiness(inline_tables)
            )
            result["supplemental_tables"] = {
                name: table.copy()
                for name, table in inline_tables.items()
                if name not in ("orders", "receipts", "invoices", "approvals")
            }
            result["dataset_types_received"] = list(inline_tables)
        else:
            result["supplemental_tables"] = {}
    # Keep the mapped, validated source rows available for durable ingestion.
    result["normalized_tables"] = {
        name: table.copy()
        for name, table in (
            inline_tables.items() if not result.get("stopped") and len(inline_tables) > 1
            else {"orders": typed}.items()
        )
    }
    result["source_tables"] = {"orders": raw.copy()}
    return result


def _id_key(series):
    """Normalise case and separators; preserve leading zeroes in prefixed IDs."""
    def k(v):
        if _is_blank(v):
            return None
        # Identifiers are strings, not quantities: leading zeroes can be significant.
        # Remove presentation separators and normalise case, but never equate "001" with "1".
        return re.sub(r"[^A-Za-z0-9]", "", str(v)).upper()
    return series.map(k)


def combine_dataset_frames(dataset_name, frames):
    """Combine same-type canonical tables without silently losing conflicting records.

    Exact duplicate rows are removed. Purchase orders additionally require one
    unambiguous row per normalised PO ID; conflicting rows for the same PO stop
    the merge. Other entity/transaction tables retain repeated business keys
    because invoice, receipt and payment identifiers may legitimately have
    multiple line-level records.
    """
    if dataset_name not in TABLE_FIELDS:
        raise ValueError(f"Unsupported procurement dataset: {dataset_name}")
    if not isinstance(frames, (list, tuple)) or not frames:
        raise ValueError("At least one mapped dataset file is required.")
    if any(not isinstance(frame, pd.DataFrame) for frame in frames):
        raise TypeError("Every mapped dataset file must be a DataFrame.")

    columns = list(dict.fromkeys(
        column for frame in frames for column in frame.columns
    ))
    combined = pd.concat(
        [frame.reindex(columns=columns) for frame in frames],
        ignore_index=True,
        sort=False,
    )
    input_rows = len(combined)
    combined = combined.drop_duplicates(keep="first").reset_index(drop=True)
    exact_duplicates_removed = input_rows - len(combined)
    duplicate_order_ids_removed = 0

    if dataset_name == "orders" and "po_id" in combined.columns:
        keys = _id_key(combined["po_id"])
        duplicate_mask = keys.notna() & keys.duplicated(keep=False)
        if duplicate_mask.any():
            # Files exported from different procurement modules often contain
            # overlapping PO headers with different column coverage. A blank
            # value in one export is not a contradiction of a populated value
            # in another. Coalesce those complementary rows, but never choose
            # between two different non-empty values for the same PO field.
            conflicts = []
            merged_rows = []
            for key, rows in combined.loc[duplicate_mask].groupby(keys[duplicate_mask], sort=False):
                conflict_fields = []
                for column in combined.columns:
                    if column == "po_id":
                        continue
                    values = rows[column].dropna()
                    values = values[values.astype(str).str.strip().ne("")]
                    if len(values.astype(str).drop_duplicates()) > 1:
                        conflict_fields.append(column)
                if conflict_fields:
                    conflicts.append(
                        f"{rows['po_id'].iloc[0]} [{', '.join(conflict_fields[:4])}]"
                    )
                    if len(conflicts) >= 5:
                        break
                else:
                    merged = rows.iloc[0].copy()
                    for column in combined.columns:
                        if column == "po_id":
                            continue
                        values = rows[column].dropna()
                        values = values[values.astype(str).str.strip().ne("")]
                        if len(values):
                            merged[column] = values.iloc[0]
                    merged_rows.append((key, merged))
            if conflicts:
                examples = "; ".join(conflicts)
                raise ValueError(
                    "The purchase-order files contain conflicting rows with genuinely different values for the same "
                    f"PO number: {examples}. Check the named fields before combining. "
                    "Seepsight will not overwrite a populated value automatically."
                )
            before_key_dedup = len(combined)
            source_rows = combined.copy()
            replacements = {key: row for key, row in merged_rows}
            output_rows = []
            seen = set()
            for position, row in source_rows.iterrows():
                key = keys.loc[position]
                if pd.notna(key) and key in replacements:
                    if key not in seen:
                        output_rows.append(replacements[key])
                        seen.add(key)
                else:
                    output_rows.append(row)
            combined = pd.DataFrame(output_rows, columns=columns).reset_index(drop=True)
            duplicate_order_ids_removed = before_key_dedup - len(combined)

    return combined, {
        "files_combined": len(frames),
        "rows_before_deduplication": input_rows,
        "exact_duplicate_rows_removed": exact_duplicates_removed,
        "duplicate_order_ids_removed": duplicate_order_ids_removed,
        "rows_after_deduplication": len(combined),
    }


def _ambiguous_date_warnings(raw, mapping, dataset_name, date_format="auto"):
    """Flag slash dates whose day/month interpretation cannot be inferred safely."""
    warnings = []
    if str(date_format or "auto").strip().lower() != "auto":
        return warnings
    for field, info in mapping.items():
        if CONTRACT[field]["kind"] != "date":
            continue
        col = info.get("column")
        if col not in raw.columns:
            continue
        values = raw[col].dropna().astype(str).str.strip().head(1000)
        ambiguous = values.str.match(r"^\d{1,2}/\d{1,2}/\d{4}(?:\s|$)")
        if ambiguous.any():
            parts = values[ambiguous].str.extract(r"^(\d{1,2})/(\d{1,2})/(\d{4})")
            both_valid = parts[0].astype(int).between(1, 12) & parts[1].astype(int).between(1, 12)
            if both_valid.any():
                warnings.append(f"{dataset_name}: '{col}' contains date values such as {values[ambiguous].iloc[0]!r} that may mean either day/month or month/day. Confirm the source date convention before relying on date-based findings.")
                break
    return warnings


def _table_key_fields(name, table):
    candidates = {
        "orders": ["po_id"], "suppliers": ["supplier_id", "supplier"],
        "products": ["product_id", "sku", "product"], "invoices": ["invoice_id"],
        "payments": ["payment_id"], "requisitions": ["requisition_id"],
        "contracts": ["contract_id"], "quotations": ["quote_id"], "returns": ["return_id"],
        "approvals": ["approval_event_id"], "receipts": ["receipt_id"],
        "branches": ["branch_id"], "inventory": ["inventory_id"], "price_amendments": ["amendment_id"],
        "universal": ["po_id", "invoice_id", "payment_id", "requisition_id", "contract_id",
                      "quote_id", "return_id", "receipt_id", "amendment_id", "budget_id", "inventory_id"],
    }.get(name, [])
    return next(([c] for c in candidates if c in table.columns), [])


def _relationship_quality(tables):
    """Report cross-dataset key coverage without dropping unmatched source records."""
    report = {}
    warnings = []
    orders = tables.get("orders")
    suppliers = tables.get("suppliers")
    products = tables.get("products")
    if orders is not None and "po_id" in orders:
        order_keys = set(_id_key(orders["po_id"]).dropna())
        for name, table in tables.items():
            if name == "orders" or "po_id" not in table.columns:
                continue
            keys = set(_id_key(table["po_id"]).dropna())
            matched = len(keys & order_keys)
            coverage = matched / max(len(keys), 1)
            report[f"{name}_to_orders"] = {"matched_keys": matched, "source_keys": len(keys), "coverage": round(coverage, 3)}
            if coverage < 0.8:
                warnings.append(f"Only {coverage:.0%} of distinct purchase-order references in {name} matched the orders dataset. Unmatched rows were retained for review, not joined into order analysis.")
    if suppliers is not None and orders is not None:
        if "supplier_id" in suppliers.columns and "supplier_id" in orders.columns:
            parent = set(_id_key(suppliers["supplier_id"]).dropna())
            child = set(_id_key(orders["supplier_id"]).dropna())
            if child:
                coverage = len(parent & child) / len(child)
                report["orders_to_suppliers"] = {"matched_keys": len(parent & child), "source_keys": len(child), "coverage": round(coverage, 3)}
                if coverage < 0.8:
                    warnings.append(f"Only {coverage:.0%} of supplier IDs in orders matched the supplier master. Check supplier identifiers.")
        elif "supplier" in suppliers.columns and "supplier" in orders.columns:
            parent = set(clean_text(suppliers["supplier"]).dropna().str.casefold())
            child = set(clean_text(orders["supplier"]).dropna().str.casefold())
            if child:
                coverage = len(parent & child) / len(child)
                report["orders_to_suppliers"] = {"matched_keys": len(parent & child), "source_keys": len(child), "coverage": round(coverage, 3), "key_type": "supplier_name"}
                if coverage < 0.8:
                    warnings.append(f"Only {coverage:.0%} of supplier names in orders matched the supplier master. Check spelling or use stable supplier IDs.")
    if products is not None and orders is not None:
        key = "product_id" if "product_id" in products.columns and "product_id" in orders.columns else None
        if key:
            parent, child = set(_id_key(products[key]).dropna()), set(_id_key(orders[key]).dropna())
            if child:
                coverage = len(parent & child) / len(child)
                report["orders_to_products"] = {"matched_keys": len(parent & child), "source_keys": len(child), "coverage": round(coverage, 3)}
                if coverage < 0.8:
                    warnings.append(f"Only {coverage:.0%} of product IDs in orders matched the product master.")
    branches = tables.get("branches")
    if branches is not None and orders is not None:
        if "branch_id" in branches.columns and "branch_id" in orders.columns:
            parent = set(_id_key(branches["branch_id"]).dropna())
            child = set(_id_key(orders["branch_id"]).dropna())
            if child:
                coverage = len(parent & child) / len(child)
                report["orders_to_branches"] = {"matched_keys": len(parent & child), "source_keys": len(child), "coverage": round(coverage, 3)}
                if coverage < 0.8:
                    warnings.append(f"Only {coverage:.0%} of branch IDs in orders matched the branch master.")
        elif "branch" in branches.columns and "branch" in orders.columns:
            parent = set(clean_text(branches["branch"]).dropna().str.casefold())
            child = set(clean_text(orders["branch"]).dropna().str.casefold())
            if child:
                coverage = len(parent & child) / len(child)
                report["orders_to_branches"] = {"matched_keys": len(parent & child), "source_keys": len(child), "coverage": round(coverage, 3), "key_type": "branch_name"}
                if coverage < 0.8:
                    warnings.append(f"Only {coverage:.0%} of branch names in orders matched the branch master.")
    # Validate all declared foreign-key relationships whenever both sides are present.
    # Diagnostics never discard or rewrite unmatched source records.
    foreign_keys = [
        ("orders", "supplier_id", "suppliers", "supplier_id"),
        ("orders", "product_id", "products", "product_id"),
        ("orders", "branch_id", "branches", "branch_id"),
        ("orders", "requisition_id", "requisitions", "requisition_id"),
        ("orders", "contract_id", "contracts", "contract_id"),
        ("receipts", "po_id", "orders", "po_id"),
        ("receipts", "supplier_id", "suppliers", "supplier_id"),
        ("receipts", "product_id", "products", "product_id"),
        ("receipts", "branch_id", "branches", "branch_id"),
        ("invoices", "po_id", "orders", "po_id"),
        ("invoices", "supplier_id", "suppliers", "supplier_id"),
        ("invoices", "product_id", "products", "product_id"),
        ("approvals", "po_id", "orders", "po_id"),
        ("approvals", "invoice_id", "invoices", "invoice_id"),
        ("payments", "invoice_id", "invoices", "invoice_id"),
        ("payments", "po_id", "orders", "po_id"),
        ("payments", "supplier_id", "suppliers", "supplier_id"),
        ("requisitions", "branch_id", "branches", "branch_id"),
        ("requisitions", "product_id", "products", "product_id"),
        ("inventory", "product_id", "products", "product_id"),
        ("inventory", "branch_id", "branches", "branch_id"),
        ("contracts", "supplier_id", "suppliers", "supplier_id"),
        ("contracts", "product_id", "products", "product_id"),
        ("price_amendments", "po_id", "orders", "po_id"),
        ("price_amendments", "contract_id", "contracts", "contract_id"),
        ("price_amendments", "supplier_id", "suppliers", "supplier_id"),
        ("price_amendments", "product_id", "products", "product_id"),
    ]
    for child_name, child_field, parent_name, parent_field in foreign_keys:
        child_table, parent_table = tables.get(child_name), tables.get(parent_name)
        if child_table is None or parent_table is None:
            continue
        if child_field not in child_table.columns or parent_field not in parent_table.columns:
            continue
        child_normalized = _id_key(child_table[child_field])
        child_keys = set(child_normalized.dropna())
        parent_keys = set(_id_key(parent_table[parent_field]).dropna())
        matched = child_keys & parent_keys
        orphaned = child_keys - parent_keys
        missing_reference_rows = int(child_normalized.isna().sum())
        coverage = len(matched) / max(len(child_keys), 1)
        relation = f"{child_name}.{child_field}_to_{parent_name}.{parent_field}"
        report[relation] = {
            "matched_keys": len(matched),
            "source_keys": len(child_keys),
            "orphan_keys": len(orphaned),
            "missing_reference_rows": missing_reference_rows,
            "coverage": round(coverage, 3),
        }
        if orphaned:
            examples = ", ".join(sorted(str(v) for v in list(orphaned)[:5]))
            warnings.append(
                f"{relation}: {len(orphaned)} distinct reference value(s) do not match the supplied "
                f"{parent_name} dataset (examples: {examples}). Source rows were retained."
            )
        if missing_reference_rows:
            warnings.append(
                f"{relation}: {missing_reference_rows} source row(s) have no {child_field} reference. "
                "These rows were retained but cannot be reconciled to the supplied master dataset."
            )
    # Discover additional explicit shared identifier columns across supplied tables.
    # These are candidate links only: no fuzzy matching, implicit joins or row removal.
    table_items = [(name, table) for name, table in tables.items() if table is not None and not table.empty]
    for index, (left_name, left_table) in enumerate(table_items):
        for right_name, right_table in table_items[index + 1:]:
            for column in sorted(set(left_table.columns) & set(right_table.columns), key=str):
                normalized_column = re.sub(r"[^a-z0-9]+", "", str(column).lower())
                header_tokens = re.sub(r"[^a-z0-9]+", " ", str(column).lower()).split()
                has_identifier_label = any(
                    token in {"id", "key", "reference", "ref", "number", "code"}
                    for token in header_tokens
                ) or normalized_column.endswith(("id", "reference", "ref", "number", "code", "key"))
                if not has_identifier_label:
                    continue
                if len(header_tokens) == 1 and header_tokens[0] in {"id", "key", "code", "number", "reference", "ref"}:
                    continue
                relation = f"{left_name}.{column}_candidate_to_{right_name}.{column}"
                if relation in report:
                    continue
                left_values = _id_key(left_table[column])
                right_values = _id_key(right_table[column])
                left_keys, right_keys = set(left_values.dropna()), set(right_values.dropna())
                if not left_keys or not right_keys:
                    continue
                matched = left_keys & right_keys
                report[relation] = {
                    "matched_keys": len(matched),
                    "left_distinct_keys": len(left_keys),
                    "right_distinct_keys": len(right_keys),
                    "left_coverage": round(len(matched) / len(left_keys), 3),
                    "right_coverage": round(len(matched) / len(right_keys), 3),
                    "relationship_type": "candidate_shared_identifier",
                }
                if not matched:
                    warnings.append(
                        f"{relation}: the identically named identifier columns have no matching values. "
                        "This is a candidate link only; source records were not joined or removed."
                    )
    return report, warnings


def _supplemental_quality(name, raw, table, mapping):
    key_fields = _table_key_fields(name, table)
    duplicate_rows = int(table.duplicated().sum()) if len(table) else 0
    duplicate_keys = 0
    if key_fields:
        duplicate_keys = int(table.duplicated(subset=key_fields, keep=False).sum())
    invalid_numbers = {}
    for field in table.columns:
        if field in CONTRACT and CONTRACT[field]["kind"] == "number":
            invalid_numbers[field] = int(table[field].isna().sum())
    required = DATASET_REGISTRY.get(name, {}).get("required", [])
    missing_required = [field for field in required if field not in table.columns or table[field].notna().sum() == 0]
    # Alternative identifiers are acceptable where a dataset can use either a
    # stable code or a human-readable name/reference.
    alternatives = {"orders": [["po_unit_price", "po_total_amount"]],
                    "suppliers": [["supplier_id", "supplier"]],
                    "products": [["product_id", "sku", "product"]],
                    "inventory": [["product_id", "sku"]],
                    "payments": [["payment_id", "po_id"]],
                    "contracts": [["contract_id", "supplier_id"]],
                    "quotations": [["quote_id", "requisition_id"]],
                    "returns": [["return_id", "po_id"]]}
    for group in alternatives.get(name, []):
        if any(field in table.columns and table[field].notna().any() for field in group):
            missing_required = [field for field in missing_required if field not in group]
    return {
        "rows_in_file": int(len(raw)), "rows_normalised": int(len(table)),
        "mapped_fields": list(mapping), "unmapped_columns": [str(c) for c in raw.columns if c not in {v["column"] for v in mapping.values()}],
        "key_field": key_fields[0] if key_fields else None,
        "duplicate_rows": duplicate_rows, "duplicate_key_rows": duplicate_keys,
        "missing_numeric_values": invalid_numbers,
        "missing_required_fields": missing_required,
        "readiness": "ready for relationship review" if not missing_required else "incomplete - required fields missing",
    }


def _link_supplier_master(orders, suppliers):
    """Enrich order supplier identity from a supplier master without guessing.

    Stable supplier IDs are preferred. Name-based linking is used only when a
    normalised supplier name maps to exactly one master ID. Conflicting master
    records are excluded and reported rather than arbitrarily selected.
    """
    linked = orders.copy() if isinstance(orders, pd.DataFrame) else pd.DataFrame()
    master = suppliers.copy() if isinstance(suppliers, pd.DataFrame) else pd.DataFrame()
    stats = {
        "status": "not linked", "order_rows": int(len(linked)),
        "supplier_ids_in_orders": 0, "matched_supplier_ids": 0,
        "supplier_names_filled": 0, "supplier_name_conflicts": 0,
        "ambiguous_master_ids": 0, "unmatched_supplier_ids": 0,
        "supplier_ids_filled_from_names": 0,
    }
    warnings = []
    if linked.empty:
        return linked, stats, warnings
    if master.empty:
        if "supplier_id" in linked.columns:
            if "supplier" not in linked.columns:
                linked["supplier"] = pd.Series(pd.NA, index=linked.index, dtype="object")
            current = linked["supplier"].astype("string").str.strip()
            ids = linked["supplier_id"].astype("string").str.strip()
            fallback = (current.isna() | current.eq("")) & ids.notna() & ids.ne("")
            linked.loc[fallback, "supplier"] = ids.loc[fallback]
            if fallback.any():
                warnings.append(
                    f"{int(fallback.sum())} order row(s) use supplier IDs as display labels because no supplier master was supplied."
                )
        return linked, stats, warnings

    if "supplier_id" in master.columns and "supplier" in master.columns:
        lookup = master[["supplier_id", "supplier"]].copy()
        lookup["_supplier_key"] = _id_key(lookup["supplier_id"])
        lookup["_name_key"] = (
            lookup["supplier"].astype("string").str.strip().str.casefold()
        )
        lookup = lookup[
            lookup["_supplier_key"].notna()
            & lookup["_name_key"].notna()
            & lookup["_name_key"].ne("")
        ]
        name_counts = lookup.groupby("_supplier_key")["_name_key"].nunique()
        ambiguous = set(name_counts[name_counts > 1].index)
        stats["ambiguous_master_ids"] = len(ambiguous)
        lookup = lookup[~lookup["_supplier_key"].isin(ambiguous)].drop_duplicates(
            "_supplier_key"
        )
        name_by_id = lookup.set_index("_supplier_key")["supplier"]

        if "supplier_id" in linked.columns:
            order_keys = _id_key(linked["supplier_id"])
            mapped_names = order_keys.map(name_by_id)
            stats["supplier_ids_in_orders"] = int(order_keys.notna().sum())
            stats["matched_supplier_ids"] = int(
                (order_keys.notna() & mapped_names.notna()).sum()
            )
            if "supplier" not in linked.columns:
                linked["supplier"] = pd.Series(pd.NA, index=linked.index, dtype="object")
            current = linked["supplier"].astype("string").str.strip()
            blank = current.isna() | current.eq("")
            fill = blank & mapped_names.notna()
            linked.loc[fill, "supplier"] = mapped_names.loc[fill]
            stats["supplier_names_filled"] = int(fill.sum())
            current_after = linked["supplier"].astype("string").str.strip().str.casefold()
            mapped_key = mapped_names.astype("string").str.strip().str.casefold()
            conflict = current_after.notna() & current_after.ne("") & mapped_key.notna() & mapped_key.ne("") & current_after.ne(mapped_key)
            stats["supplier_name_conflicts"] = int(conflict.sum())
            unmatched = order_keys.notna() & mapped_names.isna()
            stats["unmatched_supplier_ids"] = int(unmatched.sum())
            if stats["supplier_name_conflicts"]:
                warnings.append(
                    f"{stats['supplier_name_conflicts']} order row(s) have supplier names that conflict with the supplier master for the same ID. Original order names were preserved; review the supplier master."
                )
            if stats["unmatched_supplier_ids"]:
                warnings.append(
                    f"{stats['unmatched_supplier_ids']} order row(s) contain supplier IDs that did not match an unambiguous supplier-master record."
                )

        # Fill missing order-side IDs from names only when each master name maps
        # to exactly one supplier ID.
        if "supplier" in linked.columns:
            reverse = lookup.copy()
            reverse["_name_key"] = reverse["supplier"].astype("string").str.strip().str.casefold()
            reverse_counts = reverse.groupby("_name_key")["_supplier_key"].nunique()
            ambiguous_names = set(reverse_counts[reverse_counts > 1].index)
            reverse = reverse[~reverse["_name_key"].isin(ambiguous_names)].drop_duplicates("_name_key")
            id_by_name = reverse.set_index("_name_key")["_supplier_key"]
            if "supplier_id" not in linked.columns:
                linked["supplier_id"] = pd.Series(pd.NA, index=linked.index, dtype="object")
            current_ids = linked["supplier_id"].astype("string").str.strip()
            missing_ids = current_ids.isna() | current_ids.eq("")
            name_keys = linked["supplier"].astype("string").str.strip().str.casefold()
            inferred_ids = name_keys.map(id_by_name)
            fill_ids = missing_ids & inferred_ids.notna()
            linked.loc[fill_ids, "supplier_id"] = inferred_ids.loc[fill_ids]
            stats["supplier_ids_filled_from_names"] = int(fill_ids.sum())

        # If the source only contains an ID and the master has no unambiguous
        # display name for it, retain the record under its stable ID.
        if "supplier" not in linked.columns:
            linked["supplier"] = pd.Series(pd.NA, index=linked.index, dtype="object")
        current = linked["supplier"].astype("string").str.strip()
        blank = current.isna() | current.eq("")
        if "supplier_id" in linked.columns:
            ids = linked["supplier_id"].astype("string").str.strip()
            fallback = blank & ids.notna() & ids.ne("")
            linked.loc[fallback, "supplier"] = ids.loc[fallback]
            if fallback.any():
                warnings.append(
                    f"{int(fallback.sum())} order row(s) use supplier IDs as display labels because no unambiguous supplier name was available."
                )

        stats["status"] = "linked" if stats["matched_supplier_ids"] or stats["supplier_ids_filled_from_names"] else "no matching supplier keys"
    elif "supplier" in master.columns and "supplier" in linked.columns:
        parent = master["supplier"].astype("string").str.strip().str.casefold()
        child = linked["supplier"].astype("string").str.strip().str.casefold()
        available = set(parent.dropna()) - {""}
        stats["matched_supplier_ids"] = int(child.isin(available).sum())
        stats["status"] = "matched by supplier name"

    # Keep an ID-only supplier export usable for attribution when no display
    # name can be resolved. The ID is clearly retained as the display label.
    if "supplier_id" in linked.columns:
        if "supplier" not in linked.columns:
            linked["supplier"] = pd.Series(pd.NA, index=linked.index, dtype="object")
        current = linked["supplier"].astype("string").str.strip()
        ids = linked["supplier_id"].astype("string").str.strip()
        fallback = (current.isna() | current.eq("")) & ids.notna() & ids.ne("")
        linked.loc[fallback, "supplier"] = ids.loc[fallback]
        if fallback.any():
            warnings.append(
                f"{int(fallback.sum())} order row(s) use supplier IDs as display labels because no unambiguous supplier name was available."
            )
    return linked, stats, warnings

def _extract_inline_procurement_tables(order_frame):
    """Split a wide, one-row-per-PO export into logical entity views.

    This does not change or duplicate the source records. It creates filtered
    DataFrame views for registered controls so a single wide upload can use
    the same reconciliation logic as separately uploaded tables.
    """
    if not isinstance(order_frame, pd.DataFrame) or order_frame.empty:
        return {"orders": pd.DataFrame()}

    specs = {
        "suppliers": (
            ["supplier_id", "supplier", "supplier_legal_name", "supplier_status", "supplier_country",
             "supplier_registration_id", "supplier_tax_id", "supplier_email", "supplier_phone",
             "supplier_bank_account", "payment_terms"],
            ["supplier_id", "supplier", "supplier_status", "supplier_country", "payment_terms"],
        ),
        "receipts": (
            ["receipt_id", "po_id", "supplier_id", "product_id", "branch_id", "branch",
             "received_date", "received_qty", "accepted_qty", "rejected_qty",
             "delivery_status", "quality_status", "grn_number", "warehouse"],
            ["receipt_id", "received_date", "received_qty", "accepted_qty",
             "rejected_qty", "delivery_status", "quality_status", "grn_number"],
        ),
        "invoices": (
            ["invoice_id", "invoice_number", "po_id", "supplier_id", "supplier",
             "product_id", "invoice_qty", "invoice_unit_price", "invoice_amount",
             "tax_amount", "discount_amount", "invoice_date", "invoice_due_date",
             "invoice_status", "currency"],
            ["invoice_id", "invoice_number", "invoice_qty", "invoice_unit_price",
             "invoice_amount", "invoice_date", "invoice_status"],
        ),
        "payments": (
            ["payment_id", "payment_reference", "invoice_id", "po_id", "supplier_id",
             "payment_date", "payment_amount", "payment_status", "payment_method",
             "bank_reference", "processed_by", "currency"],
            ["payment_id", "payment_reference", "payment_amount", "payment_date", "payment_status"],
        ),
        "approvals": (
            ["approval_event_id", "po_id", "invoice_id", "approval_type", "approval_stage",
             "approval_requested_at", "approval_completed_at", "approver_id",
             "approver_name", "approval_status", "rejection_reason"],
            ["approval_event_id", "approval_type", "approval_stage",
             "approval_requested_at", "approval_completed_at", "approver_id",
             "approver_name", "approval_status"],
        ),
        "approval_limits": (
            ["approval_level", "max_amount", "currency"],
            ["approval_level", "max_amount"],
        ),
        "contracts": (
            ["contract_id", "supplier_id", "supplier", "product_id", "product",
             "contract_title", "contract_category", "contract_start_date",
             "contract_end_date", "contract_unit_price", "price_basis",
             "price_change_requires_amendment", "contract_value", "contract_status",
             "signed_by", "payment_terms", "currency"],
            ["contract_id", "contract_unit_price", "contract_start_date",
             "contract_end_date", "contract_status", "contract_value"],
        ),
        "inventory": (
            ["inventory_id", "product_id", "branch_id", "sku", "warehouse", "unit_of_measure",
             "stock_on_hand", "opening_stock", "quantity_received", "quantity_issued",
             "average_daily_usage", "usage_period_days", "lead_time_days",
             "safety_stock", "reorder_level", "as_of_date", "stock_value",
             "stock_status", "last_restock_date"],
            ["inventory_id", "stock_on_hand", "reorder_level", "as_of_date",
             "stock_value", "stock_status", "average_daily_usage",
             "usage_period_days", "lead_time_days", "safety_stock"],
        ),
        "requisitions": (
            ["requisition_id", "po_id", "requester", "requesting_department",
             "department", "product_id", "requisition_date", "requisition_qty",
             "requisition_unit_price", "estimated_total_amount", "needed_by_date",
             "requisition_status", "approved_by", "approved_date"],
            ["requisition_id", "requisition_status", "requisition_date",
             "requisition_qty", "estimated_total_amount"],
        ),
        "returns": (
            ["return_id", "po_id", "product_id", "supplier_id", "return_date",
             "return_qty", "return_reason"],
            ["return_id", "return_date", "return_qty", "return_reason"],
        ),
        "budgets": (
            ["budget_id", "period_start", "period_end", "budget_amount",
             "budget_status", "currency", "department", "category", "branch_id"],
            ["budget_id", "budget_amount", "period_start", "period_end", "budget_status"],
        ),
        "market_prices": (
            ["product", "product_id", "market_price_date", "market_price",
             "unit_of_measure", "currency", "market_region", "market_source",
             "market_source_url", "quality_grade"],
            ["market_price", "market_price_date", "market_source"],
        ),
    }

    tables = {"orders": order_frame.copy()}
    for name, (columns, markers) in specs.items():
        available = [column for column in columns if column in order_frame.columns]
        marker_columns = [column for column in markers if column in order_frame.columns]
        if not available or not marker_columns:
            continue
        marker_values = order_frame[marker_columns]
        present = marker_values.notna() & marker_values.astype("string").apply(
            lambda values: values.str.strip().ne("")
        )
        mask = present.any(axis=1)
        if not mask.any():
            continue
        entity = order_frame.loc[mask, available].copy()
        if name in {"suppliers", "contracts", "budgets", "market_prices", "approval_limits"}:
            entity = entity.drop_duplicates().reset_index(drop=True)
        tables[name] = entity.reset_index(drop=True)
    return tables



def _generic_source_indicator_profile(raw, cfg):
    """Profile every usable source column, including fields not in the PO contract.

    This is deliberately descriptive: unknown indicators are never silently
    re-labelled as spend, prices, or transaction-level financial exposure.
    """
    numeric, checks, outliers = {}, [], []
    min_group = max(6, int(cfg.get("statistical_min_group_size", 6)))
    for column in raw.columns:
        source = raw[column]
        parsed = source.map(to_number)
        valid = parsed.dropna()
        coverage = float(valid.size / max(len(source), 1))
        if len(valid) < 2:
            continue
        name = re.sub(r"[^a-z0-9]+", " ", str(column).lower()).strip()
        # Infer only a broad semantic family from the header. These hints
        # describe likely meaning; they do not establish currency, unit, or
        # whether a value is comparable across rows.
        header_words = set(name.split())
        is_percent = (
            "%" in str(column)
            or bool(header_words & {"percent", "percentage", "pct"})
            or (
                bool(header_words & {"share", "ratio", "rate"})
                and bool(header_words & {
                    "adoption", "participation", "sme", "direct", "open",
                    "award", "value", "tender", "contract", "spend", "procurement",
                })
            )
        )
        is_year = bool(header_words & {"year", "fiscalyear", "calendar"}) or name in {"fy", "yr"}
        is_duration = bool(header_words & {
            "duration", "days", "day", "hours", "hour", "weeks", "week",
            "months", "month", "leadtime", "turnaround"
        })
        is_money = bool(header_words & {
            "amount", "value", "expenditure", "spend", "cost", "price",
            "budget", "payment", "revenue", "saving", "savings"
        })
        is_count = bool(header_words & {
            "count", "number", "quantity", "qty", "tenders", "tender",
            "contracts", "contract", "bidders", "bidder", "complaints",
            "complaint", "awards", "award", "transactions", "records",
            "orders", "order", "units", "cases"
        }) or "number of" in name
        inferred_kind = (
            "percentage_or_ratio" if is_percent else
            "time_period" if is_year else
            "duration" if is_duration else
            "monetary_value" if is_money else
            "count" if is_count else
            "numeric_indicator"
        )
        # Procurement-domain labels help users navigate unfamiliar schemas.
        # These are descriptive header classifications, not proof of metric units.
        semantic_families = []
        family_rules = (
            ("competition_and_bidding", {"bidder", "bidders", "competition", "competitive", "tenderer", "tenderers", "bid", "bids"}),
            ("procurement_methods", {"method", "procedure", "direct", "open", "restricted", "framework", "single", "source"}),
            ("sme_participation", {"sme", "msme", "small", "medium", "enterprise"}),
            ("complaints_and_review", {"complaint", "complaints", "appeal", "appeals", "challenge", "review", "dispute"}),
            ("e_procurement", {"electronic", "eprocurement", "digital", "online", "platform", "transaction"}),
            ("contract_and_award_activity", {"contract", "contracts", "award", "awards", "tender", "tenders"}),
            ("financial_and_budget", {"amount", "value", "expenditure", "spend", "cost", "price", "budget", "payment", "saving", "savings"}),
            ("delivery_and_efficiency", {"duration", "days", "day", "hours", "hour", "leadtime", "turnaround", "cycle", "delivery", "efficiency", "savings"}),
            ("sustainability", {"sustainable", "sustainability", "green", "environmental", "carbon", "social"}),
        )
        for family, tokens in family_rules:
            if header_words & tokens or any(token in name for token in ("e-procurement", "e procurement")) and family == "e_procurement":
                semantic_families.append(family)
        if is_percent:
            semantic_families.append("percentage_or_ratio")
        if is_count:
            semantic_families.append("activity_or_volume")
        if not semantic_families:
            semantic_families.append("general_indicator")
        numeric[column] = {
            "semantic_families": list(dict.fromkeys(semantic_families)),
            "observations": int(len(valid)),
            "coverage": round(coverage, 4),
            "total": float(valid.sum()),
            "mean": float(valid.mean()),
            "median": float(valid.median()),
            "minimum": float(valid.min()),
            "maximum": float(valid.max()),
            "inferred_kind": inferred_kind,
        }
        if is_percent:
            invalid = valid[(valid < 0) | (valid > 100)]
            if len(invalid):
                checks.append({
                    "type": "Percentage outside expected range", "field": str(column),
                    "rows": int(len(invalid)), "minimum": float(invalid.min()),
                    "maximum": float(invalid.max()),
                    "evidence": "Values were interpreted as percentages on a 0–100 scale; confirm the source definition.",
                    "severity": "Medium",
                })
        if is_count:
            negative = valid[valid < 0]
            if len(negative):
                checks.append({
                    "type": "Negative count indicator", "field": str(column),
                    "rows": int(len(negative)), "minimum": float(negative.min()),
                    "evidence": "A count-like source indicator contains negative values; validate its definition and source records.",
                    "severity": "Medium",
                })
        # Statistical outliers are descriptive review prompts, not misconduct findings.
        if len(valid) >= min_group:
            median = float(valid.median())
            mad = float((valid - median).abs().median())
            if mad > 0:
                flagged = (0.6745 * (valid - median) / mad).abs() > float(cfg.get("robust_z_threshold", 3.5))
            else:
                q1, q3 = valid.quantile([0.25, 0.75])
                spread = float(q3 - q1)
                flagged = valid.ne(median) if spread == 0 else ((valid < q1 - 1.5 * spread) | (valid > q3 + 1.5 * spread))
            for row_index in valid.index[flagged][:20]:
                outliers.append({
                    "type": "Statistical indicator outlier", "field": str(column),
                    "row_index": int(raw.index.get_loc(row_index)),
                    "observed_value": float(parsed.loc[row_index]), "peer_median": median,
                    "peer_observations": int(len(valid)),
                    "evidence": "Compared with other non-missing observations in this same source column; check comparability and definitions.",
                    "severity": "Review",
                })
    return numeric, checks, outliers


def _generic_dimension_comparisons(raw, source_numeric, max_dimensions=8, max_indicators=15):
    """Summarise numeric indicators across safe, low-cardinality source dimensions.

    This is descriptive group comparison only. Identifier-like columns and
    near-unique text fields are excluded; no causal or like-for-like claim is made.
    """
    if raw is None or raw.empty or not source_numeric:
        return {}
    row_count = len(raw)
    max_groups = min(30, max(5, int(row_count * 0.25)))
    dimensions = []
    for column in raw.columns:
        name = re.sub(r"[^a-z0-9]+", " ", str(column).lower()).strip()
        compact = name.replace(" ", "")
        if any(token in name.split() for token in ("id", "identifier", "reference", "ref", "uuid", "email", "phone")):
            continue
        if compact.endswith(("id", "code", "number")) and compact not in {"year", "fiscalyear"}:
            continue
        series = raw[column]
        kind = source_numeric.get(column, {}).get("inferred_kind")
        if kind == "time_period":
            values = pd.to_numeric(series, errors="coerce")
            candidate = values.notna()
        elif not pd.api.types.is_numeric_dtype(series):
            values = series.astype("string").str.strip()
            values = values.mask(values.eq("") | values.str.lower().isin(
                {"nan", "none", "null", "n/a", "na", "unknown", "not available"}
            ))
            candidate = values.notna()
        else:
            continue
        distinct = int(values[candidate].nunique(dropna=True))
        if 2 <= distinct <= max_groups:
            dimensions.append((column, values))
        if len(dimensions) >= max_dimensions:
            break

    # Time fields are useful grouping dimensions, not meaningful numeric
    # measures. Excluding them avoids summaries such as the average year by
    # country and prevents a year dimension from being compared against itself.
    indicators = []
    for field, profile in source_numeric.items():
        name = re.sub(r"[^a-z0-9]+", " ", str(field).lower()).strip()
        compact = name.replace(" ", "")
        identifier_like = (
            bool(set(name.split()) & {"id", "identifier", "reference", "ref", "uuid", "email", "phone"})
            or compact.endswith(("code", "number"))
        )
        if profile.get("inferred_kind") == "time_period" or identifier_like:
            continue
        indicators.append(field)
        if len(indicators) >= max_indicators:
            break
    comparisons = {}
    for dimension, values in dimensions:
        groups = []
        work = pd.DataFrame({"_dimension": values})
        for indicator in indicators:
            if indicator == dimension:
                continue
            metric = raw[indicator].map(to_number)
            work["_metric"] = metric
            valid = work.dropna(subset=["_dimension", "_metric"])
            if valid.empty:
                continue
            grouped = valid.groupby("_dimension", dropna=True)["_metric"].agg(
                observations="count", mean="mean", median="median",
                total="sum", minimum="min", maximum="max",
            )
            for label, stats in grouped.iterrows():
                groups.append({
                    "indicator": str(indicator),
                    "group": str(label),
                    "observations": int(stats["observations"]),
                    "mean": float(stats["mean"]),
                    "median": float(stats["median"]),
                    "total": float(stats["total"]),
                    "minimum": float(stats["minimum"]),
                    "maximum": float(stats["maximum"]),
                    "inferred_kind": source_numeric[indicator].get("inferred_kind", "numeric_indicator"),
                })
        if groups:
            comparisons[str(dimension)] = groups
    return comparisons



def _generic_categorical_relationships(raw, max_dimensions=8, max_pairs=20):
    """Describe repeated categorical co-occurrence without asserting causal or key relationships."""
    if raw is None or raw.empty:
        return []
    candidates = []
    excluded_tokens = {"id", "identifier", "reference", "ref", "uuid", "email", "phone", "code"}
    for column in raw.columns:
        if pd.api.types.is_numeric_dtype(raw[column]):
            continue
        name = re.sub(r"[^a-z0-9]+", " ", str(column).lower()).strip()
        compact = name.replace(" ", "")
        if set(name.split()) & excluded_tokens or compact.endswith(("id", "code", "number")):
            continue
        values = raw[column].astype("string").str.strip()
        values = values.mask(values.eq("") | values.str.lower().isin(
            {"nan", "none", "null", "n/a", "na", "unknown", "not available"}
        ))
        distinct = int(values.nunique(dropna=True))
        if 2 <= distinct <= min(30, max(5, int(len(raw) * 0.25))):
            candidates.append((column, values))
        if len(candidates) >= max_dimensions:
            break

    relationships = []
    for i, (left_name, left_values) in enumerate(candidates):
        for right_name, right_values in candidates[i + 1:]:
            paired = pd.DataFrame({"left": left_values, "right": right_values}).dropna()
            if paired.empty:
                continue
            grouped = paired.groupby("left", dropna=True)["right"].nunique()
            relationships.append({
                "left_dimension": str(left_name),
                "right_dimension": str(right_name),
                "paired_observations": int(len(paired)),
                "distinct_pairs": int(paired.drop_duplicates().shape[0]),
                "left_distinct_values": int(paired["left"].nunique()),
                "right_distinct_values": int(paired["right"].nunique()),
                "left_values_with_multiple_right_values": int((grouped > 1).sum()),
                "maximum_right_values_per_left": int(grouped.max()) if not grouped.empty else 0,
                "interpretation": "Descriptive co-occurrence only; multiple values may reflect time, geography, category definitions or source design, not an error.",
            })
            if len(relationships) >= max_pairs:
                return relationships
    return relationships

def _generic_location_profile(raw):
    """Recognise and summarise geographic dimensions without assuming a country list."""
    aliases = {
        "country": {
            "country", "countryname", "nation", "nationname", "countrycode",
            "iso2", "iso3", "countryofoperation", "procurementcountry",
            "suppliercountry", "vendorcountry", "buyercountry", "organizationcountry",
            "procuringentitycountry", "procuremententitycountry", "buyerorganizationcountry",
            "countryterritory", "countryiso2", "countryiso3", "nationcode", "sovereignstate",
        },
        "state": {
            "state", "statename", "statecode", "province", "provincename",
            "provincecode", "stateprovince", "territory", "territoryname",
            "admin1", "admin1name", "adminlevel1", "adminlevel1name",
            "administrativearea1", "administrativelevel1", "firstleveladministrativearea",
        },
        "region": {"region", "regionname", "geographicregion", "macroregion"},
        "city": {"city", "cityname", "town", "municipality", "localgovernmentarea", "lga"},
    }
    profiles = {}
    normalised = {
        column: re.sub(r"[^a-z0-9]+", "", str(column).lower())
        for column in raw.columns
    }
    for dimension, names in aliases.items():
        candidates = [column for column, name in normalised.items() if name in names]
        if not candidates:
            continue
        # Prefer a plain semantic name over an identifier/code when both exist.
        candidates.sort(key=lambda column: (
            normalised[column].endswith("code"),
            len(normalised[column]),
        ))
        column = candidates[0]
        values = raw[column].astype("string").str.strip()
        values = values.mask(values.eq("") | values.str.lower().isin(
            {"nan", "none", "null", "n/a", "na", "unknown", "not available"}
        ))
        counts = values.dropna().value_counts()
        profiles[dimension] = {
            "source_column": str(column),
            "observations": int(values.notna().sum()),
            "coverage": round(float(values.notna().mean()) if len(values) else 0.0, 4),
            "distinct_values": int(values.nunique(dropna=True)),
            "missing_values": int(values.isna().sum()),
            "top_values": [
                {"value": str(value), "records": int(count)}
                for value, count in counts.head(20).items()
            ],
        }
    return profiles



def _contract_payment_review(typed_tables):
    """Compare recorded contract ceilings with linked payments only on exact IDs and currency."""
    contracts = typed_tables.get("contracts")
    payments = typed_tables.get("payments")
    if not isinstance(contracts, pd.DataFrame) or not isinstance(payments, pd.DataFrame):
        return [], ["Contract-to-payment review skipped: both contracts and payments datasets are required."]
    required_contract = {"contract_id", "contract_value", "currency"}
    required_payment = {"contract_id", "payment_amount", "currency"}
    if not required_contract.issubset(contracts.columns) or not required_payment.issubset(payments.columns):
        return [], ["Contract-to-payment review skipped: exact contract ID, amount and currency fields are required in both datasets."]

    contract_rows, payment_rows = contracts.copy(), payments.copy()
    contract_rows["_contract_key"] = _id_key(contract_rows["contract_id"])
    payment_rows["_contract_key"] = _id_key(payment_rows["contract_id"])
    contract_rows["_currency_key"] = contract_rows["currency"].astype("string").str.strip().str.upper()
    payment_rows["_currency_key"] = payment_rows["currency"].astype("string").str.strip().str.upper()
    contract_rows["_amount"] = contract_rows["contract_value"].map(to_number)
    payment_rows["_amount"] = payment_rows["payment_amount"].map(to_number)
    contract_rows = contract_rows.dropna(subset=["_contract_key", "_currency_key", "_amount"])
    payment_rows = payment_rows.dropna(subset=["_contract_key", "_currency_key", "_amount"])
    if "payment_status" in payment_rows:
        status = payment_rows["payment_status"].astype("string").str.strip().str.casefold()
        excluded = status.str.contains(r"cancel|void|revers|fail|reject|declin", regex=True, na=False)
        payment_rows = payment_rows.loc[~excluded].copy()

    reviews, warnings = [], []
    for (contract_key, currency), contract_group in contract_rows.groupby(["_contract_key", "_currency_key"]):
        distinct_values = contract_group["_amount"].dropna().unique()
        if len(distinct_values) != 1:
            warnings.append(f"Contract {contract_key} has conflicting recorded contract values for {currency}; payment comparison skipped.")
            continue
        matching = payment_rows[
            payment_rows["_contract_key"].eq(contract_key)
            & payment_rows["_currency_key"].eq(currency)
        ]
        if matching.empty:
            continue
        contract_value = float(distinct_values[0])
        paid = float(matching["_amount"].sum())
        if paid > contract_value:
            reviews.append({
                "type": "Payments exceed recorded contract value — review",
                "contract_id": str(contract_key), "currency": str(currency),
                "recorded_contract_value": contract_value, "linked_payments": paid,
                "difference_for_review": paid - contract_value,
                "payment_records": int(len(matching)),
                "evidence_basis": "Exact contract ID and matching currency; cancelled, void, reversed, failed, rejected and declined statuses excluded where supplied.",
                "interpretation": "Review signal only. Confirm amendments, taxes, scope changes, timing and source completeness before treating this as an exception.",
            })
    return reviews, warnings

def _onboard_without_orders(typed_tables, raw_tables, shown, unmapped_all, warnings, dataset_quality, cfg):
    """Analyse mapped procurement datasets when no PO ledger is supplied."""
    analysis_tables = {
        name: frame.drop(columns=["_key"], errors="ignore").copy()
        for name, frame in typed_tables.items()
    }
    value_fields = (
        "po_total_amount", "invoice_amount", "payment_amount",
        "estimated_total_amount", "contract_value", "budget_amount",
        "stock_value", "market_price",
    )
    price_fields = (
        "po_unit_price", "invoice_unit_price", "contract_unit_price",
        "quote_unit_price", "market_price", "standard_unit_cost",
        "baseline_unit_price", "requisition_unit_price",
    )
    date_fields = (
        "po_date", "invoice_date", "payment_date", "requisition_date",
        "quote_date", "return_date", "market_price_date", "effective_date",
        "period_start", "as_of_date",
    )
    datasets, insights = {}, []
    contract_payment_reviews, contract_payment_warnings = _contract_payment_review(analysis_tables)
    insights.extend(contract_payment_reviews)
    warnings.extend(contract_payment_warnings)
    outlier_insights_count = 0
    generic_outlier_count = 0
    for name, frame in analysis_tables.items():
        quality = dataset_quality.get(name, {})
        datasets[name] = {
            "rows": int(len(frame)),
            "columns": list(frame.columns),
            "quality": quality,
            "numeric": {},
            "currency_totals": {},
            "time_trends": {},
            "price_outliers": [], "price_outlier_count": 0,
        }
        # Profile the original source schema as well as mapped canonical fields.
        # This is what lets aggregate, institutional and unfamiliar procurement
        # datasets contribute intelligence without pretending to be PO ledgers.
        source = raw_tables.get(name, frame)
        source_numeric, source_checks, source_outliers = _generic_source_indicator_profile(source, cfg)
        datasets[name]["dimension_comparisons"] = _generic_dimension_comparisons(
            source, source_numeric
        )
        datasets[name]["categorical_relationships"] = _generic_categorical_relationships(source)
        datasets[name]["location_dimensions"] = _generic_location_profile(source)
        datasets[name]["source_numeric"] = source_numeric
        datasets[name]["source_column_count"] = int(len(source.columns))
        mapped_source_columns = {
            info.get("column") for key, info in shown.items()
            if (key == info.get("field") if name == "orders" else key.startswith(name + "."))
            and info.get("column") in source.columns
        }
        geographic_source_columns = {
            item["source_column"] for item in datasets[name]["location_dimensions"].values()
        }
        datasets[name]["recognised_source_columns"] = int(
            len(mapped_source_columns | geographic_source_columns)
        )
        datasets[name]["source_checks"] = source_checks
        datasets[name]["source_outlier_count"] = int(len(source_outliers))
        datasets[name]["source_outliers"] = source_outliers[:100]
        insights.extend(source_checks)
        for item in source_outliers:
            if generic_outlier_count < 200:
                insights.append(item)
            generic_outlier_count += 1
        for field in frame.columns:
            if field in CONTRACT and CONTRACT[field].get("kind") == "number":
                values = pd.to_numeric(frame[field], errors="coerce").dropna()
                if len(values):
                    datasets[name]["numeric"][field] = {
                        "observations": int(len(values)),
                        "total": float(values.sum()),
                        "mean": float(values.mean()),
                        "median": float(values.median()),
                        "minimum": float(values.min()),
                        "maximum": float(values.max()),
                    }
        amount_field = next((
            field for field in value_fields
            if field in frame.columns and pd.to_numeric(frame[field], errors="coerce").notna().any()
        ), None)
        if amount_field:
            amounts = pd.to_numeric(frame[amount_field], errors="coerce")
            currencies = (
                frame["currency"].fillna("Unspecified").astype(str).str.upper()
                if "currency" in frame.columns
                else pd.Series(str(cfg.get("currency", "Unspecified")).upper(), index=frame.index)
            )
            for currency, indexes in currencies.groupby(currencies).groups.items():
                valid = amounts.loc[indexes].dropna()
                currency_statistic = "mean" if amount_field in price_fields else "sum"
                currency_value = float(valid.mean()) if currency_statistic == "mean" and len(valid) else float(valid.sum())
                datasets[name]["currency_totals"][str(currency)] = {
                    "field": amount_field, "observations": int(len(valid)),
                    "statistic": currency_statistic, "value": currency_value,
                }
            # Supplier concentration is a spend measure, not a commodity
            # price measure. Never label market/unit-price observations as spend.
            spend_fields = {
                "po_total_amount", "invoice_amount", "payment_amount",
                "estimated_total_amount", "contract_value", "budget_amount",
                "stock_value",
            }
            supplier_field = next((field for field in ("supplier", "supplier_id")
                                   if field in frame.columns and frame[field].notna().any()), None)
            if supplier_field and amount_field in spend_fields:
                spend_frame = pd.DataFrame({
                    "supplier": frame[supplier_field].fillna("Unassigned").astype(str),
                    "currency": currencies, "amount": amounts,
                }).dropna(subset=["amount"])
                for currency, group in spend_frame.groupby("currency", dropna=False):
                    spend = group.groupby("supplier")["amount"].sum().sort_values(ascending=False)
                    total = float(spend.sum())
                    if total > 0:
                        shares = spend / total
                        insights.append({
                            "type": "Supplier spend concentration", "dataset": name,
                            "currency": str(currency), "supplier_count": int(len(spend)),
                            "top_supplier": str(spend.index[0]),
                            "top_supplier_share": float(shares.iloc[0]),
                            "top_three_share": float(shares.head(3).sum()),
                            "hhi": float((shares ** 2).sum()), "basis_field": amount_field,
                        })
        for date_field in date_fields:
            if date_field not in frame.columns:
                continue
            dates = pd.to_datetime(frame[date_field], errors="coerce")
            if dates.notna().any():
                trend = pd.DataFrame({"period": dates.dt.to_period("M").astype(str)})
                trend = trend.loc[dates.notna()].copy()
                if amount_field:
                    trend["value"] = pd.to_numeric(frame[amount_field], errors="coerce")
                    trend = trend.dropna(subset=["value"])
                    statistic = "mean" if amount_field in price_fields else "sum"
                    periods = trend.groupby("period")["value"].agg([statistic, "count"]).reset_index()
                    datasets[name]["time_trends"][date_field] = {
                        "value_field": amount_field, "statistic": statistic,
                        "periods": json.loads(periods.tail(120).to_json(orient="records")),
                    }
                else:
                    periods = trend.dropna(subset=["period"]).groupby("period").size().rename("records").reset_index()
                    datasets[name]["time_trends"][date_field] = {"periods": json.loads(periods.tail(120).to_json(orient="records"))}
        for price_field in price_fields:
            if price_field not in frame.columns:
                continue
            prices = pd.to_numeric(frame[price_field], errors="coerce")
            valid = prices.notna() & prices.gt(0)
            if int(valid.sum()) < int(cfg.get("statistical_min_group_size", 6)):
                continue
            dimensions = [field for field in ("product_id", "product", "product_description", "category", "unit_of_measure", "currency")
                          if field in frame.columns]
            work = frame.copy()
            if not dimensions:
                work["_all_records"] = "all"
                dimensions = ["_all_records"]
            for _, group in work.loc[valid].groupby(dimensions, dropna=False):
                sample = pd.to_numeric(group[price_field], errors="coerce").dropna()
                if len(sample) < int(cfg.get("statistical_min_group_size", 6)):
                    continue
                median = float(sample.median())
                mad = float((sample - median).abs().median())
                if mad > 0:
                    flagged = (0.6745 * (sample - median) / mad).abs() > float(cfg.get("robust_z_threshold", 3.5))
                else:
                    q1, q3 = sample.quantile([0.25, 0.75])
                    spread = float(q3 - q1)
                    if spread <= 0:
                        # A zero-dispersion peer group still provides a valid
                        # baseline: distinct positive observations are reviewable.
                        flagged = sample.ne(median)
                    else:
                        flagged = (sample < q1 - float(cfg.get("iqr_multiplier", 1.5)) * spread) | (sample > q3 + float(cfg.get("iqr_multiplier", 1.5)) * spread)
                for index in sample.index[flagged]:
                    item = {
                        "type": "Statistical price outlier", "dataset": name,
                        "field": price_field, "row_index": int(frame.index.get_loc(index)),
                        "observed_value": float(prices.loc[index]), "peer_median": median,
                        "peer_observations": int(len(sample)), "comparison_dimensions": dimensions,
                    }
                    datasets[name]["price_outlier_count"] += 1
                    # Keep the persisted workspace summary compact on large uploads.
                    if len(datasets[name]["price_outliers"]) < 100:
                        datasets[name]["price_outliers"].append(item)
                    if outlier_insights_count < 250:
                        insights.append(item)
                    outlier_insights_count += 1
    # Run the registered document controls that are supported by the
    # supplied non-PO datasets (e.g. duplicate invoices/payments, invoice
    # overpayments, rejected receipts and inventory reorder risks).
    control_findings, control_warnings = _multi_table_control_findings(
        analysis_tables, {}, cfg
    )
    warnings.extend(control_warnings)
    if isinstance(control_findings, pd.DataFrame) and not control_findings.empty:
        for finding in control_findings.to_dict("records"):
            insights.append({
                "type": finding.get("finding_type", "Procurement control signal"),
                "dataset": "cross-dataset control",
                "entity": finding.get("entity"),
                "severity": finding.get("severity"),
                "evidence": finding.get("evidence"),
                "amount_for_review": max(
                    float(finding.get("review_amount", 0.0) or 0.0),
                    float(finding.get("leakage", 0.0) or 0.0),
                ),
                "amount_basis": "calculated from supplied records; not confirmed loss",
                "basis": "source-record control check; verify supporting documents before action",
            })
    relationships, relation_warnings = _relationship_quality(analysis_tables)
    warnings.extend(relation_warnings)
    rows_in = sum(len(frame) for frame in raw_tables.values())
    rows_used = sum(len(frame) for frame in typed_tables.values())
    quality = {
        "rows_in_file": int(rows_in), "rows_used": int(rows_used), "dropped": {},
        "fields": {}, "detectors": _supplemental_control_readiness(analysis_tables),
        "warnings": warnings, "analysis_mode": "universal procurement dataset analysis",
        "dataset_count": len(typed_tables),
    }
    return {
        "mapping": shown, "unmapped": unmapped_all, "needs_choice": [],
        "quality": quality, "ledger": pd.DataFrame(), "findings": pd.DataFrame(),
        "trace_all": pd.DataFrame(), "risk": None, "config": cfg,
        "supplemental_tables": {name: frame.copy() for name, frame in analysis_tables.items()},
        "normalized_tables": {name: frame.copy() for name, frame in analysis_tables.items()},
        "source_tables": {name: frame.copy() for name, frame in raw_tables.items()},
        "dataset_quality": dataset_quality, "relationships": relationships,
        "dataset_types_received": list(analysis_tables),
        "universal_analysis": {
            "mode": "universal_procurement", "datasets": datasets, "insights": insights,
            "dataset_count": len(datasets), "record_count": int(rows_used),
            "relationships": relationships,
            "contract_payment_reviews": contract_payment_reviews,
            "principles": [
                "All source columns are retained and descriptively profiled, including unmapped indicators.",
                "Unknown numeric indicators are not assumed to be spend, unit prices or financial exposure.",
                "Statistical indicator outliers are review prompts and require comparable definitions and context.",
                "Only mapped source evidence is analysed.",
                "Amounts are not combined across currencies.",
                "Price comparisons use available product, unit and currency context.",
                "Purchase-order relationships are never assumed when no PO ledger is supplied.",
            ],
        },
    }



def onboard_tables(files, sheets=None, overrides=None, config=None, client=None, model=None, verbose=True, with_ml=True):
    """Ingest multiple procurement datasets.

    The four core datasets (orders, receipts, invoices, approvals) feed the
    established order ledger and its evidence-gated transaction detectors.
    Additional registered datasets are mapped, normalised, retained in
    supplemental_tables, and checked for duplicate keys and relationships;
    dedicated multi-table controls consume them only when their required source
    tables and fields are available. They are not silently folded into unrelated
    detector calculations.
    """
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    unknown = sorted(set(files) - set(TABLE_FIELDS))
    if unknown:
        raise ValueError(f"Unsupported procurement dataset(s): {unknown}. Supported dataset keys: {sorted(TABLE_FIELDS)}")

    shown, unmapped_all, warnings, dropped = {}, [], [], {}
    typed_tables, raw_tables, dataset_quality = {}, {}, {}
    control_source_tables = {}
    for name in TABLE_FIELDS:
        if name not in files:
            continue
        raw = files[name] if isinstance(files[name], pd.DataFrame) else read_any(files[name], (sheets or {}).get(name))
        raw = _fix_header(raw.copy())
        raw_tables[name] = raw
        fields = TABLE_FIELDS[name]
        if name == "orders":
            # Dedicated transaction files take precedence for their own measures.
            # Otherwise retain inline receipt, invoice and approval columns from
            # a wide PO export instead of silently dropping them.
            separate_fields = set()
            if "receipts" in files:
                separate_fields.update({"received_date", "received_qty"})
            if "invoices" in files:
                separate_fields.update({"invoice_qty", "invoice_unit_price", "invoice_date"})
            if "approvals" in files:
                separate_fields.update({"approval_requested_at", "approval_completed_at"})
            fields = [field for field in fields if field not in separate_fields]
        mp = _map_table(raw, fields, cfg, (overrides or {}).get(name), label=f"{name}.")
        mp = _ai_fill(raw, mp, fields, client, model)
        for field, info in mp.items():
            shown[field if name == "orders" else f"{name}.{field}"] = info
        geographic_profile = _generic_location_profile(raw)
        geographic_columns = {item["source_column"] for item in geographic_profile.values()}
        unmapped_all.extend([f"{name}: {c}" for c in raw.columns if c not in {i["column"] for i in mp.values()} and c not in geographic_columns])
        warnings.extend(_ambiguous_date_warnings(raw, mp, name, cfg.get("date_format", "auto")))
        typed = apply_mapping(raw, mp, date_format=cfg.get("date_format", "auto"))
        control_source_tables[name] = typed.copy()
        if name == "orders" and "po_id" in typed:
            typed = typed[typed["po_id"].notna()].copy().reset_index(drop=True)
            # Enforce the same PO identity rules for direct multi-table
            # onboarding as for files uploaded through the Connect page.
            typed, _ = combine_dataset_frames("orders", [typed])
        if "po_id" in typed.columns:
            typed["_key"] = _id_key(typed["po_id"])
        typed_tables[name] = typed
        dataset_quality[name] = _supplemental_quality(name, raw, typed, mp)
        dataset_quality[name]["location_dimensions"] = geographic_profile
        if not dataset_quality[name]["key_field"]:
            if not dataset_quality[name]["missing_required_fields"]:
                dataset_quality[name]["readiness"] = "needs review - no stable identifier"
            warnings.append(
                f"{name}: no stable record identifier was recognised. Rows were retained, but "
                "duplicate detection and record-level reconciliation are limited until a key or "
                "valid composite key is mapped."
            )
        elif dataset_quality[name]["duplicate_key_rows"]:
            if not dataset_quality[name]["missing_required_fields"]:
                dataset_quality[name]["readiness"] = "needs review - duplicate key values"
            warnings.append(
                f"{name}: {dataset_quality[name]['duplicate_key_rows']} row(s) share a recognised "
                f"key field ({dataset_quality[name]['key_field']}). Rows were retained; review the "
                "identifier or define a valid composite key before relying on record-level results."
            )

    if "orders" not in typed_tables:
        return _onboard_without_orders(typed_tables, raw_tables, shown, unmapped_all, warnings, dataset_quality, cfg)

    orders = typed_tables.get("orders", pd.DataFrame())
    orders, supplier_linkage, supplier_link_warnings = _link_supplier_master(
        orders, typed_tables.get("suppliers", pd.DataFrame())
    )
    if not orders.empty:
        typed_tables["orders"] = orders
        if "orders" in dataset_quality:
            dataset_quality["orders"]["supplier_master_linkage"] = supplier_linkage
            order_required = DATASET_REGISTRY["orders"]["required"]
            missing_after_link = [
                field for field in order_required
                if field not in orders.columns or not orders[field].notna().any()
            ]
            if not any(
                field in orders.columns and orders[field].notna().any()
                for field in ("po_unit_price", "po_total_amount")
            ):
                missing_after_link.append("po_unit_price or po_total_amount")
            dataset_quality["orders"]["missing_required_fields"] = missing_after_link
            dataset_quality["orders"]["readiness"] = (
                "ready for relationship review"
                if not missing_after_link
                else "incomplete - required fields missing"
            )
    warnings.extend(supplier_link_warnings)
    raw_order_controls = control_source_tables.get("orders", pd.DataFrame())
    if not raw_order_controls.empty:
        raw_order_controls, _, raw_link_warnings = _link_supplier_master(
            raw_order_controls, typed_tables.get("suppliers", pd.DataFrame())
        )
        control_source_tables["orders"] = raw_order_controls

    if "po_id" not in orders.columns or orders["po_id"].notna().sum() == 0:
        return dict(mapping=shown, unmapped=unmapped_all, needs_choice=["po_id"],
                    quality=dict(rows_in_file=len(raw_tables.get("orders", [])), rows_used=0, dropped={}, fields={}, detectors={}, warnings=warnings),
                    ledger=pd.DataFrame(), findings=pd.DataFrame(), trace_all=pd.DataFrame(), risk=None,
                    supplemental_tables={k: v for k, v in typed_tables.items() if k not in ("orders", "receipts", "invoices", "approvals")},
                    dataset_quality=dataset_quality, relationships={}, stopped="The orders file has no matched order-number column")

    # Preserve historical order deduplication behaviour for detector calculations,
    # but report duplicate records explicitly in the dataset quality section.
    o = orders.copy()
    n0 = len(o)
    o = o.drop_duplicates(subset="_key", keep="first")
    dropped["duplicate_orders_removed"] = n0 - len(o)
    order_keys = set(o["_key"].dropna())

    def _apply_order_aggregates(order_frame, aggregate_frame):
        """Attach one row per PO without creating pandas _x/_y measure columns."""
        if aggregate_frame is None or aggregate_frame.empty:
            return order_frame
        lookup = aggregate_frame.set_index("_key")
        for column in lookup.columns:
            incoming = order_frame["_key"].map(lookup[column])
            if column in order_frame.columns:
                # A mapped transaction table is the more granular source. Use
                # its aggregate where present, retaining the order export value
                # only when the transaction table has no value for that PO.
                order_frame[column] = incoming.combine_first(order_frame[column])
            else:
                order_frame[column] = incoming
        return order_frame

    if "receipts" in typed_tables:
        r = typed_tables["receipts"]
        if "_key" in r and ({"received_date", "received_qty"} & set(r.columns)):
            agg = {}
            if "received_date" in r.columns:
                agg["received_date"] = ("received_date", "max")
            if "received_qty" in r.columns:
                agg["received_qty"] = ("received_qty", "sum")
            if agg:
                receipt_aggregates = r.groupby("_key").agg(**agg).reset_index()
                o = _apply_order_aggregates(o, receipt_aggregates)

    if "invoices" in typed_tables:
        v = typed_tables["invoices"].copy()
        agg = {}
        if "_key" in v and "invoice_qty" in v:
            agg["invoice_qty"] = ("invoice_qty", "sum")
        if "_key" in v and "invoice_date" in v:
            agg["invoice_date"] = ("invoice_date", "min")
        if "_key" in v and {"invoice_qty", "invoice_unit_price"} <= set(v.columns):
            v["_val"] = v["invoice_qty"] * v["invoice_unit_price"]
            agg["_val"] = ("_val", "sum")
        elif "_key" in v and "invoice_unit_price" in v:
            agg["invoice_unit_price"] = ("invoice_unit_price", "mean")

        # Preserve line-level exceptions before weighted-average aggregation.
        if "_key" in v and "invoice_unit_price" in v and "po_unit_price" in o.columns:
            price_lookup = o[["_key", "po_unit_price"]].drop_duplicates("_key")
            v = v.merge(price_lookup, on="_key", how="left")
            v["_price_over_po"] = (
                v["invoice_unit_price"].notna() & v["po_unit_price"].notna()
                & (v["invoice_unit_price"] > v["po_unit_price"])
            )
            if "invoice_qty" in v:
                v["_line_overprice_exposure"] = (
                    (v["invoice_unit_price"] - v["po_unit_price"]).clip(lower=0)
                    * v["invoice_qty"].fillna(0)
                )
            else:
                v["_line_overprice_exposure"] = 0.0
            agg["_overprice_exposure"] = ("_line_overprice_exposure", "sum")
            agg["_overpriced_count"] = ("_price_over_po", "sum")
            if "invoice_id" in v:
                v["_overpriced_id"] = v["invoice_id"].where(v["_price_over_po"], "")
                agg["_overpriced_ids"] = ("_overpriced_id", lambda values: ", ".join(dict.fromkeys(str(x) for x in values if str(x).strip())))
        if agg:
            g = v.groupby("_key").agg(**agg).reset_index()
            if "_val" in g:
                g["invoice_unit_price"] = g["_val"] / g["invoice_qty"].where(g["invoice_qty"] > 0)
                g = g.drop(columns="_val")
            g = g.rename(columns={
                "_overprice_exposure": "invoice_overprice_exposure",
                "_overpriced_count": "invoice_overpriced_count",
                "_overpriced_ids": "overpriced_invoice_ids",
            })
            o = _apply_order_aggregates(o, g)
        else:
            warnings.append("The invoices dataset was recognised but contained no mapped invoice measures to aggregate.")

    if "approvals" in typed_tables:
        a = typed_tables["approvals"].copy()
        if "_key" in a and {"approval_requested_at", "approval_completed_at"} <= set(a.columns):
            if "approval_stage" in a and a["approval_stage"].astype(str).str.contains("financ", case=False, na=False).any():
                a = a[a["approval_stage"].astype(str).str.contains("financ", case=False, na=False)]
            a = a.sort_values("approval_completed_at").groupby("_key").tail(1)
            approval_aggregates = (
                a[["_key", "approval_requested_at", "approval_completed_at"]]
                .drop_duplicates("_key", keep="last")
            )
            o = _apply_order_aggregates(o, approval_aggregates)

    # Relationship coverage is diagnostic only: unmatched source rows are kept.
    rel_tables = {k: v.drop(columns=["_key"], errors="ignore") for k, v in typed_tables.items()}
    relationships, rel_warnings = _relationship_quality(rel_tables)
    warnings.extend(rel_warnings)
    supplemental = {k: v.drop(columns=["_key"], errors="ignore").copy()
                    for k, v in typed_tables.items() if k not in ("orders", "receipts", "invoices", "approvals")}

    o = o.drop(columns=["_key"], errors="ignore")
    needs = [f for f in TABLE_FIELDS["orders"] if f in ("po_id", "supplier", "po_date", "ordered_qty", "po_unit_price") and f not in shown and f not in o.columns]
    if "po_total_amount" in o.columns and o["po_total_amount"].notna().any():
        needs = [field for field in needs if field != "po_unit_price"]
    result = _analyze(o, shown, unmapped_all, needs, len(raw_tables["orders"]), dropped, cfg, verbose, with_ml, warnings)
    control_findings, control_warnings = _multi_table_control_findings(
        typed_tables, control_source_tables, cfg
    )
    if control_warnings:
        result["quality"]["warnings"].extend(control_warnings)
    if len(control_findings):
        existing = result.get("findings", pd.DataFrame())
        result["findings"] = pd.concat([existing, control_findings], ignore_index=True, sort=False)
        result["findings"] = result["findings"].reset_index(drop=True)
        result["findings"]["finding_id"] = [
            f"TRQ-{i + 1:05d}" for i in range(len(result["findings"]))
        ]
        result["trace_all"] = to_trace(result["findings"], cfg)
    result["quality"].setdefault("detectors", {}).update(
        _supplemental_control_readiness(typed_tables)
    )
    result["supplemental_tables"] = supplemental
    result["normalized_tables"] = {
        name: table.drop(columns=["_key"], errors="ignore").copy()
        for name, table in typed_tables.items()
    }
    result["source_tables"] = {
        name: table.copy() for name, table in raw_tables.items()
    }
    result["dataset_quality"] = dataset_quality
    result["location_dimensions"] = {
        name: quality.get("location_dimensions", {})
        for name, quality in dataset_quality.items()
    }
    result["relationships"] = relationships
    result["dataset_types_received"] = list(typed_tables)
    return result


def save_outputs(result, folder="traceiq_output"):
    """Write everything to CSV/JSON so it can be uploaded to BigQuery or shared."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for name in ("ledger", "findings", "trace_all"):
        df = result.get(name)
        if df is not None and len(df):
            path = os.path.join(folder, f"{name}.csv")
            df.to_csv(path, index=False)
            paths.append(path)
    meta = dict(mapping={k: v["column"] for k, v in result["mapping"].items()}, quality=result["quality"],
                ml=(result.get("risk") or {}).get("metrics"))
    path = os.path.join(folder, "run_summary.json")
    with open(path, "w") as fh:
        json.dump(meta, fh, indent=2, default=str)
    return paths + [path]


def print_summary(mapping, unmapped, needs, report, findings, cfg=None, risk=None):
    print("\nCOLUMN MATCHES (confirm these):")
    for f, i in mapping.items():
        flag = "" if i["confidence"] >= 0.8 else "   <-- check"
        print(f"  {f:28s} <- {i['column']!r:30s} confidence {i['confidence']:.2f} ({i['source']}){flag}")
    still = [f for f in needs if f in CONTRACT and CONTRACT[f]["required"]]
    if "po_unit_price" in still and "po_total_amount" in mapping:
        still.remove("po_unit_price")
    if still:
        print("\nREQUIRED FIELDS STILL NEEDING YOUR CHOICE:", ", ".join(still))
    if unmapped:
        print("Columns not used:", ", ".join(map(str, unmapped)))
    print(f"\nDATA QUALITY: {report['rows_used']} of {report['rows_in_file']} rows used; {report['dropped']}")
    for w in report["warnings"]:
        print("  warning:", w)
    print("DETECTORS:")
    for k, v in report["detectors"].items():
        print(f"  {k:32s} {v}")
    if findings is not None:
        cur = (cfg or {}).get("currency", "")
        print(f"\nFINDINGS ({len(findings)}):")
        for _, r in findings.iterrows():
            amt = f"{cur} {r['leakage']:,.0f} leakage" if r["leakage"] else (
                f"{cur} {r['orders_held']:,.0f} orders held" if r["orders_held"] else "")
            n = "" if pd.isna(r["affected_orders"]) else f"{int(r['affected_orders'])} orders, "
            print(f"  {r['finding_id']} [{r['severity']}] {r['finding_type']}: {r['entity']} - {n}{amt}")
            print(f"           {r['evidence']}")
    if risk is not None:
        print("\nRISK MODEL (predicts late or short deliveries; trained on this company's own history):")
        if risk["metrics"]:
            m = risk["metrics"]
            print(f"  trained on {m['trained_on']} orders, tested on {m['tested_on']} orders from {m['test_from']} onward "
                  f"({m['problem_rate_test']:.0%} were problems)")
            print(f"  precision {m['precision']}, recall {m['recall']}, accuracy {m['accuracy']}, AUC {m['auc']}")
        else:
            print("  skipped:", risk["skipped"])


# ---------------------------------------------------------------- dashboard data pack
ENGINE_VERSION = "1.3"

# Answer keys for the simulated test companies (the leaks that were planted on purpose).
ANSWER_KEYS = {
    "company_a": [("Short delivery", "Sahel Agro Inputs Ltd"), ("Invoice price above PO price", "CleanWave Chemicals Ltd"),
                  ("Slow approvals", "Kano branch finance approvals"), ("Supplier performance decline", "Trans-Niger Equipment Ltd")],
    "company_b": [("Short delivery", "Mombasa Grain Traders"), ("Invoice price above PO price", "Rift Valley Cleaning Co"),
                  ("Slow approvals", "Kisumu branch finance approvals"), ("Supplier performance decline", "Nyali Handling Equipment")],
}
EVIDENCE_COLUMNS = ["po_id", "supplier", "branch", "product", "po_date", "promised_date", "received_date", "defective_units",
                    "ordered_qty", "received_qty", "invoice_qty", "po_unit_price", "invoice_unit_price",
                    "approval_days", "days_late", "po_total", "invoice_overpriced_count", "overpriced_invoice_ids", "invoice_overprice_exposure"]


def build_evidence(led, findings, cfg):
    """Return evidence scoped to each transaction finding (or its aggregate trend)."""
    parts = []
    base_cols = [c for c in EVIDENCE_COLUMNS if c in led.columns]
    for f in findings.itertuples():
        po_ids = getattr(f, "po_ids", None)
        if isinstance(po_ids, (list, tuple, set)) and len(po_ids):
            d = led[led["po_id"].astype(str).isin({str(value) for value in po_ids})].copy()
        elif getattr(f, "po_id", None) is not None and pd.notna(getattr(f, "po_id", None)):
            d = led[led["po_id"].astype(str) == str(f.po_id)].copy()
        elif f.finding_type == "Supplier performance decline":
            d = led[(led["supplier"] == f.entity) & led["days_late"].notna()].copy()
            months = sorted(d["po_month"].unique())[-cfg["decline_window"]:]
            d = d[d["po_month"].isin(months) & (d["days_late"] > cfg["late_days"])]
        else:
            d = pd.DataFrame(columns=led.columns)
        if f.finding_type == "Short delivery" and len(d):
            short_vs_order = (d["ordered_qty"] - d["received_qty"]).clip(lower=0)
            overbilled = ((d["invoice_qty"] - d["received_qty"]).clip(lower=0)
                          if "invoice_qty" in d else pd.Series(0.0, index=d.index))
            unit_price = (d["invoice_unit_price"] if "invoice_unit_price" in d else d["po_unit_price"])
            if "po_unit_price" in d:
                unit_price = unit_price.fillna(d["po_unit_price"])
            d["exposure"] = overbilled * unit_price
            basis = "identified exposure"
        elif f.finding_type == "Invoice price above PO price" and len(d):
            if "invoice_overprice_exposure" in d.columns:
                d["exposure"] = d["invoice_overprice_exposure"].fillna(0.0)
            else:
                d["exposure"] = (d["invoice_unit_price"] - d["po_unit_price"]).clip(lower=0) * d["invoice_qty"]
            basis = "identified exposure"
        elif f.finding_type == "Defective goods" and len(d):
            defects = pd.to_numeric(
                d.get("defective_units", pd.Series(float("nan"), index=d.index)),
                errors="coerce",
            )
            ordered = pd.to_numeric(
                d.get("ordered_qty", pd.Series(float("nan"), index=d.index)),
                errors="coerce",
            )
            unit_price = pd.to_numeric(
                d.get("po_unit_price", pd.Series(float("nan"), index=d.index)),
                errors="coerce",
            )
            valid_value = (
                defects.gt(0) & ordered.gt(0) & defects.le(ordered)
                & unit_price.gt(0)
            )
            d["value_for_review"] = (defects * unit_price).where(valid_value, 0.0)
            d["exposure"] = 0.0
            basis = "defective goods purchase value for review (not confirmed loss)"
        elif f.finding_type == "Slow approvals" and len(d):
            d["exposure"] = d["po_total"]
            basis = "order value held up"
        elif f.finding_type in ("Late delivery", "Overdue order awaiting receipt confirmation") and len(d):
            d["exposure"] = 0.0
            basis = "delivery delay" if f.finding_type == "Late delivery" else "receipt confirmation outstanding"
        elif f.finding_type == "Supplier performance decline" and len(d):
            d["exposure"] = 0.0
            basis = "late orders in the most recent months"
        else:
            basis = "supporting record"
            d = d.copy()
            d["exposure"] = 0.0
        if "value_for_review" not in d.columns:
            d["value_for_review"] = 0.0
        cols = [c for c in base_cols if c in d.columns]
        d = d[cols + ["exposure", "value_for_review"]].copy()
        d.insert(0, "exposure_basis", basis)
        d.insert(0, "finding_id", f.finding_id)
        parts.append(d)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(
        columns=["finding_id", "exposure_basis"] + base_cols + ["exposure", "value_for_review"])


def scorecard(findings, key):
    """Compare the leaks that were planted with the leaks that were found."""
    found = set()
    if len(findings):
        for row in findings.itertuples():
            names = getattr(row, "supplier_names", None)
            if isinstance(names, (list, tuple, set)) and names:
                found.update((row.finding_type, str(name)) for name in names)
            else:
                found.add((row.finding_type, row.entity))
    planted = set(key)
    rows = [dict(finding_type=t, entity=e, planted=True, found=(t, e) in found) for t, e in key]
    rows += [dict(finding_type=t, entity=e, planted=False, found=True) for t, e in sorted(found - planted)]
    detail = pd.DataFrame(rows)
    summary = dict(planted=len(planted), found=len(planted & found), missed=len(planted - found),
                   false_alarms=len(found - planted))
    return summary, detail


def build_data_pack(result, company, source_file="", answer_key=None, explanations=None, out_dir=None, zip_it=True):
    """Save everything the dashboard needs for ONE company: findings, the orders behind each finding, a detection
    scorecard (when an answer key exists), trends, risky orders and a run log. Returns the folder path."""
    import shutil
    from datetime import datetime, timezone
    if result.get("stopped") or "config" not in result:
        raise ValueError(f"Cannot build a pack yet: {result.get('stopped', 'the engine did not finish')}. "
                         "Fix the column matches first (use overrides) and run onboard again.")
    cfg, led, findings = result["config"], result["ledger"], result["findings"].copy()
    slug = re.sub(r"[^a-z0-9]+", "_", company.lower()).strip("_")
    if result.get("universal_analysis"):
        os.makedirs(out_dir, exist_ok=True) if out_dir else None
        if out_dir is None:
            out_dir = f"seepsight_pack_{slug}"
            os.makedirs(out_dir, exist_ok=True)
        empty_tables = (
            "findings.csv", "evidence.csv", "exposure_by_supplier.csv",
            "monthly_trend.csv", "supplier_month.csv", "commodity_month.csv",
            "risk_orders.csv", "explanations.csv", "scorecard.csv",
        )
        for filename in empty_tables:
            pd.DataFrame().to_csv(os.path.join(out_dir, filename), index=False)
        supplemental_dir = os.path.join(out_dir, "supplemental_tables")
        os.makedirs(supplemental_dir, exist_ok=True)
        for dataset_name, frame in result.get("supplemental_tables", {}).items():
            if isinstance(dataset_name, str) and dataset_name.replace("_", "").isalnum() and isinstance(frame, pd.DataFrame):
                frame.to_csv(os.path.join(supplemental_dir, f"{dataset_name}.csv"), index=False)
        from datetime import datetime, timezone
        universal_log = {
            "company": company,
            "source_file": os.path.basename(source_file),
            "analysed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "engine_version": ENGINE_VERSION,
            "currency": cfg.get("currency", "NGN"),
            "rows_in_file": result["quality"].get("rows_in_file", 0),
            "rows_used": result["quality"].get("rows_used", 0),
            "dropped": result["quality"].get("dropped", {}),
            "warnings": result["quality"].get("warnings", []),
            "detectors": result["quality"].get("detectors", {}),
            "column_matches": {
                key: dict(column=value.get("column"), confidence=value.get("confidence", 0), source=value.get("source", "mapping"))
                for key, value in result.get("mapping", {}).items()
            },
            "findings": 0,
            "evidence_rows": 0,
            "total_identified_exposure": 0.0,
            "total_order_value_held_up": 0.0,
            "universal_analysis": result["universal_analysis"],
            "note": "No purchase-order ledger was supplied. PO-specific controls and exposure calculations were not run.",
        }
        with open(os.path.join(out_dir, "run_log.json"), "w", encoding="utf-8") as fh:
            json.dump(universal_log, fh, indent=2, default=str)
        if zip_it:
            zip_path = shutil.make_archive(out_dir, "zip", out_dir)
            try:
                from google.colab import files
                files.download(zip_path)
            except ImportError:
                pass
        return out_dir
    out_dir = out_dir or f"seepsight_pack_{slug}"
    os.makedirs(out_dir, exist_ok=True)
    cur = cfg["currency"]

    # 1. findings (confirmed discrepancies), with case-tracking columns the dashboard fills in
    findings.insert(
        2, "category",
        findings["finding_type"].map(
            lambda value: "Needs verification"
            if value == "Overdue order awaiting receipt confirmation"
            else "Confirmed discrepancy"
        ),
    )
    findings = findings.rename(columns={"leakage": "identified_exposure", "orders_held": "order_value_held_up"})
    findings["currency"] = cur
    findings["status"], findings["owner"], findings["note"] = "Open", "", ""
    findings.to_csv(os.path.join(out_dir, "findings.csv"), index=False)

    # 2. evidence: the orders behind each finding (and a check that the counts agree)
    ev = build_evidence(led, result["findings"], cfg)
    ev.to_csv(os.path.join(out_dir, "evidence.csv"), index=False)
    counts_ok = True
    for f in result["findings"].itertuples():
        if pd.notna(f.affected_orders) and int((ev["finding_id"] == f.finding_id).sum()) != int(f.affected_orders):
            counts_ok = False

    # 3. exposure by supplier
    leak = ev[ev["exposure_basis"] == "identified exposure"]
    exposure_rows = []
    if len(leak):
        leak = leak.merge(result["findings"][["finding_id", "finding_type"]], on="finding_id")
        exposure_rows.extend(leak[["supplier", "finding_type", "exposure"]].to_dict("records"))

    # Include additional controls only when the calculated amount is positive
    # and supplier attribution is unambiguous. Review-only amounts are not
    # included in identified financial exposure.
    base_exposure_types = {"Short delivery", "Invoice price above PO price"}
    for finding in result["findings"].itertuples():
        if finding.finding_type in base_exposure_types:
            continue
        amount = pd.to_numeric(pd.Series([getattr(finding, "leakage", 0.0)]), errors="coerce").iloc[0]
        if pd.isna(amount) or float(amount) <= 0:
            continue
        names = getattr(finding, "supplier_names", None)
        if isinstance(names, (list, tuple, set)):
            names = [str(value).strip() for value in names if str(value).strip()]
        else:
            names = []
        if len(names) == 1:
            supplier_name = names[0]
        elif getattr(finding, "entity", None) and str(finding.entity) != "Multiple suppliers":
            supplier_name = str(finding.entity)
        else:
            continue
        exposure_rows.append({
            "supplier": supplier_name,
            "finding_type": finding.finding_type,
            "exposure": float(amount),
        })

    if exposure_rows:
        exposure_frame = pd.DataFrame(exposure_rows)
        (exposure_frame.pivot_table(index="supplier", columns="finding_type", values="exposure",
                                    aggfunc="sum", fill_value=0)
             .assign(total=lambda t: t.sum(axis=1)).sort_values("total", ascending=False).reset_index()
             .to_csv(os.path.join(out_dir, "exposure_by_supplier.csv"), index=False))

    # 4. trends
    def agg(g):
        known = g["received_qty"].notna() if "received_qty" in g else pd.Series(False, index=g.index)
        ordered = pd.to_numeric(g.get("ordered_qty", pd.Series(np.nan, index=g.index)), errors="coerce")
        received = pd.to_numeric(g.get("received_qty", pd.Series(np.nan, index=g.index)), errors="coerce")
        today = pd.Timestamp.now().normalize()
        if "promised_date" in g:
            promised = pd.to_datetime(g["promised_date"], errors="coerce")
            due = promised.notna() & (promised < today)
        else:
            due = pd.Series(False, index=g.index)
        received_date = pd.to_datetime(g.get("received_date", pd.Series(pd.NaT, index=g.index)), errors="coerce")
        receipt_confirmed = known & (received.fillna(0).gt(0) | received_date.notna())
        eligible_receipts = due & receipt_confirmed
        short_units = (ordered.fillna(0) - received.fillna(0)).clip(lower=0).where(eligible_receipts, 0.0)
        days_late = pd.to_numeric(g.get("days_late", pd.Series(np.nan, index=g.index)), errors="coerce")
        known_late = days_late.notna()
        late_orders = days_late.gt(cfg["late_days"]) & known_late
        invoice_price = pd.to_numeric(g.get("invoice_unit_price", pd.Series(np.nan, index=g.index)), errors="coerce")
        po_price = pd.to_numeric(g.get("po_unit_price", pd.Series(np.nan, index=g.index)), errors="coerce")
        invoice_qty = pd.to_numeric(g.get("invoice_qty", pd.Series(np.nan, index=g.index)), errors="coerce")
        price_variance_orders = invoice_price.gt(po_price) & invoice_price.notna() & po_price.notna()
        price_variance_exposure = pd.to_numeric(
            g.get("invoice_overprice_exposure", (invoice_price - po_price).clip(lower=0) * invoice_qty),
            errors="coerce",
        ).fillna(0.0)
        short_price = invoice_price.combine_first(po_price)
        # Exposure follows the same due-and-confirmed receipt eligibility as short_units.
        short_delivery_exposure = (short_units * short_price).fillna(0.0)
        potential_exposure = pd.concat([short_delivery_exposure, price_variance_exposure], axis=1).max(axis=1)
        approval_days = pd.to_numeric(g.get("approval_days", pd.Series(np.nan, index=g.index)), errors="coerce")
        known_approvals = approval_days.notna()
        slow_approvals = approval_days.gt(cfg["approval_limit_days"]) & known_approvals
        ordered_known = ordered[known]
        received_known = received[known]
        fill_rate = (float(received_known.sum()) / float(ordered_known.sum())) if known.any() and ordered_known.sum() > 0 else np.nan
        return pd.Series(dict(
            orders=len(g), spend=pd.to_numeric(g.get("po_total", pd.Series(0.0, index=g.index)), errors="coerce").fillna(0).sum(),
            # Keep source identifiers beside supplier-month aggregates so each
            # displayed metric can be traced to the purchase-order records.
            source_po_ids=json.dumps(source_order_ids(g)),
            delivery_evidence_po_ids=json.dumps(source_order_ids(g, known_late)),
            fill_rate_evidence_po_ids=json.dumps(source_order_ids(g, known)),
            receipt_evidence_po_ids=json.dumps(source_order_ids(g, received_date.notna() | received.notna())),
            receipt_observed_orders=int((received_date.notna() | received.notna()).sum()),
            avg_days_late=days_late[known_late].mean() if known_late.any() else np.nan,
            late_rate=float(late_orders.sum() / known_late.sum()) if known_late.any() else np.nan,
            late_orders=int(late_orders.sum()),
            delivery_observed_orders=int(known_late.sum()),
            fill_rate=fill_rate,
            avg_approval_days=approval_days[known_approvals].mean() if known_approvals.any() else np.nan,
            short_units=float(short_units.sum()), orders_with_shortage=int(short_units.gt(0).sum()),
            eligible_receipt_orders=int(eligible_receipts.sum()),
            shortfall_rate=float(short_units.gt(0).sum() / eligible_receipts.sum()) if eligible_receipts.any() else np.nan,
            short_delivery_exposure=float(short_delivery_exposure.sum()),
            price_variance_orders=int(price_variance_orders.sum()),
            price_variance_exposure=float(price_variance_exposure.sum()),
            slow_approval_orders=int(slow_approvals.sum()),
            approval_delay_rate=float(slow_approvals.sum() / known_approvals.sum()) if known_approvals.any() else np.nan,
            potential_exposure=float(potential_exposure.sum()),
        ))
    trend_metrics = [
        "orders", "spend", "avg_days_late", "late_rate", "late_orders",
        "delivery_observed_orders", "fill_rate", "avg_approval_days", "short_units",
        "orders_with_shortage", "eligible_receipt_orders", "shortfall_rate", "short_delivery_exposure",
        "price_variance_orders", "price_variance_exposure", "slow_approval_orders",
        "approval_delay_rate", "potential_exposure",
    ]
    # Source IDs are retained on supplier-month records only; putting every PO
    # identifier into company-wide monthly trends would needlessly inflate files.
    supplier_trend_metrics = [
        *trend_metrics, "source_po_ids", "delivery_evidence_po_ids",
        "fill_rate_evidence_po_ids", "receipt_evidence_po_ids",
        "receipt_observed_orders",
    ]
    monthly_rows = [
        dict(po_month=k, **agg(g).to_dict())
        for k, g in led.groupby("po_month")
    ]
    supplier_month_rows = [
        dict(supplier=k[0], po_month=k[1], **agg(g).to_dict())
        for k, g in led.groupby(["supplier", "po_month"])
    ]
    # Keep a readable CSV schema even when every source order is rejected
    # during validation. A headerless empty CSV makes pandas.read_csv raise
    # EmptyDataError and prevents the company workspace from loading.
    pd.DataFrame(
        monthly_rows, columns=["po_month", *trend_metrics]
    ).to_csv(os.path.join(out_dir, "monthly_trend.csv"), index=False)
    pd.DataFrame(
        supplier_month_rows, columns=["supplier", "po_month", *supplier_trend_metrics]
    ).to_csv(os.path.join(out_dir, "supplier_month.csv"), index=False)

    # 4b. commodity/product trends. These are calculated from the full validated
    # order ledger, not only from flagged findings, so rates have a meaningful
    # order denominator. Missing product mappings produce an empty, readable table.
    commodity_columns = [
        "product", "po_month", "branch", "unit_of_measure", "orders", "spend", "ordered_qty", "received_qty",
        "avg_po_unit_price", "price_observations",
        "short_units", "orders_with_shortage", "late_orders", "late_rate",
        "fill_rate", "shortfall_rate", "avg_days_late", "short_delivery_exposure",
        "price_variance_orders", "price_variance_exposure", "slow_approval_orders",
        "approval_delay_rate", "potential_exposure",
    ]
    commodity_rows = []
    if "product" in led.columns:
        commodity_source = led[led["product"].notna()].copy()
        if not commodity_source.empty:
            commodity_group_keys = ["product", "po_month"]
            # Preserve branch/location as a comparison dimension when it exists;
            # otherwise retain the original company-wide commodity aggregation.
            if "branch" in commodity_source.columns and commodity_source["branch"].notna().any():
                commodity_group_keys.append("branch")
            for group_key, group in commodity_source.groupby(commodity_group_keys, dropna=False):
                product_name, month_name = group_key[:2]
                branch_name = group_key[2] if len(group_key) > 2 else None
                ordered = pd.to_numeric(group.get("ordered_qty", pd.Series(np.nan, index=group.index)), errors="coerce")
                po_unit_price = pd.to_numeric(group.get("po_unit_price", pd.Series(np.nan, index=group.index)), errors="coerce")
                valid_price = po_unit_price.notna() & ordered.gt(0) & po_unit_price.gt(0)
                priced_quantity = float(ordered[valid_price].sum())
                avg_po_unit_price = (
                    float((po_unit_price[valid_price] * ordered[valid_price]).sum() / priced_quantity)
                    if priced_quantity > 0 else np.nan
                )
                uom_values = (
                    group["unit_of_measure"].fillna("").astype(str).str.strip()
                    .map(lambda value: value if value else "Not recorded").unique().tolist()
                    if "unit_of_measure" in group else ["Not recorded"]
                )
                # Never blend prices recorded in different units of measure.
                if len(uom_values) > 1:
                    avg_po_unit_price = np.nan
                unit_of_measure = uom_values[0] if len(uom_values) == 1 else (
                    "Mixed units" if len(uom_values) > 1 else "Not recorded"
                )
                received = pd.to_numeric(group.get("received_qty", pd.Series(np.nan, index=group.index)), errors="coerce")
                known_receipts = received.notna()
                received_total = float(received[known_receipts].sum()) if known_receipts.any() else 0.0
                ordered_total = float(ordered[known_receipts].fillna(0).sum()) if known_receipts.any() else 0.0
                promised = pd.to_datetime(group.get("promised_date", pd.Series(pd.NaT, index=group.index)), errors="coerce")
                due = promised.notna() & (promised < pd.Timestamp.now().normalize())
                receipt_confirmed = known_receipts & (
                    received.fillna(0).gt(0)
                    | pd.to_datetime(group.get("received_date", pd.Series(pd.NaT, index=group.index)), errors="coerce").notna()
                )
                short_units = (ordered.fillna(0) - received.fillna(0)).clip(lower=0).where(
                    due & receipt_confirmed, 0.0
                )
                invoice_price = pd.to_numeric(group.get("invoice_unit_price", pd.Series(np.nan, index=group.index)), errors="coerce")
                po_price = pd.to_numeric(group.get("po_unit_price", pd.Series(np.nan, index=group.index)), errors="coerce")
                price = invoice_price.combine_first(po_price)
                # Do not estimate exposure for undelivered orders that are not yet due
                # or whose receipt quantity has not been confirmed.
                short_delivery_exposure = (short_units * price).fillna(0.0)
                price_variance_exposure = pd.to_numeric(
                    group.get("invoice_overprice_exposure", pd.Series(0.0, index=group.index)),
                    errors="coerce",
                ).fillna(0.0)
                days_late = pd.to_numeric(
                    group.get("days_late", pd.Series(dtype=float)), errors="coerce"
                )
                known_late = days_late.notna()
                late_flags = days_late.gt(cfg["late_days"]) & known_late
                row_short = short_units.gt(0)
                eligible_count = int((due & receipt_confirmed).sum()) if "promised_date" in group else 0
                shortfall_rate = float(row_short.sum() / eligible_count) if eligible_count else np.nan
                invoice_price = pd.to_numeric(group.get("invoice_unit_price", pd.Series(np.nan, index=group.index)), errors="coerce")
                po_price = pd.to_numeric(group.get("po_unit_price", pd.Series(np.nan, index=group.index)), errors="coerce")
                price_variance_orders = invoice_price.gt(po_price) & invoice_price.notna() & po_price.notna()
                approval_days = pd.to_numeric(group.get("approval_days", pd.Series(np.nan, index=group.index)), errors="coerce")
                known_approvals = approval_days.notna()
                slow_approvals = approval_days.gt(cfg["approval_limit_days"]) & known_approvals
                short_exp = float(short_delivery_exposure.sum())
                price_exp = float(price_variance_exposure.sum())
                # Use the larger per-order exposure component to avoid adding
                # overlapping quantity and price exceptions for the same PO.
                conservative_exposure = pd.concat(
                    [short_delivery_exposure, price_variance_exposure], axis=1
                ).max(axis=1).sum()
                commodity_rows.append({
                    "product": str(product_name),
                    "po_month": str(month_name),
                    "branch": str(branch_name) if branch_name is not None else None,
                    "unit_of_measure": unit_of_measure,
                    "orders": int(len(group)),
                    "avg_po_unit_price": avg_po_unit_price,
                    "price_observations": int(valid_price.sum()),
                    "spend": float(pd.to_numeric(group.get("po_total", pd.Series(0.0, index=group.index)), errors="coerce").fillna(0).sum()),
                    "ordered_qty": float(ordered.fillna(0).sum()),
                    "received_qty": received_total,
                    "short_units": float(short_units.sum()),
                    "orders_with_shortage": int(row_short.sum()),
                    "late_orders": int(late_flags.sum()),
                    "late_rate": float(late_flags.sum() / known_late.sum()) if known_late.any() else np.nan,
                    "fill_rate": float(received_total / ordered_total) if ordered_total > 0 else np.nan,
                    "shortfall_rate": shortfall_rate,
                    "avg_days_late": float(days_late[known_late].mean()) if known_late.any() else np.nan,
                    "short_delivery_exposure": short_exp,
                    "price_variance_orders": int(price_variance_orders.sum()),
                    "price_variance_exposure": price_exp,
                    "slow_approval_orders": int(slow_approvals.sum()),
                    "approval_delay_rate": float(slow_approvals.sum() / known_approvals.sum()) if known_approvals.any() else np.nan,
                    "potential_exposure": float(conservative_exposure),
                })
    pd.DataFrame(commodity_rows, columns=commodity_columns).to_csv(
        os.path.join(out_dir, "commodity_month.csv"), index=False
    )

    # 5. predicted risk (kept separate from confirmed findings)
    tr = result.get("trace_all")
    metrics = (result.get("risk") or {}).get("metrics")
    if tr is not None and len(tr) and (tr["source"] == "ML_MODEL").any():
        ml = tr[tr["source"] == "ML_MODEL"].copy()
        ml["key_drivers"] = ml["key_drivers"].astype(str).map(lambda s: ", ".join(re.findall(r"([A-Za-z_][A-Za-z_0-9=]*)\s*\(", s)))
        ml[["record_ref", "entity", "severity", "risk_score", "key_drivers", "evidence", "later_outcome",
            "model_precision", "model_recall"]].rename(columns={"record_ref": "po_id", "later_outcome": "actual_problem"}) \
            .assign(category="Predicted risk", currency=cur).to_csv(os.path.join(out_dir, "risk_orders.csv"), index=False)

    # 6. detection scorecard (only when we know the planted leaks)
    score = None
    key = ANSWER_KEYS.get(answer_key) if isinstance(answer_key, str) else answer_key
    if key:
        score, detail = scorecard(result["findings"], key)
        detail.to_csv(os.path.join(out_dir, "scorecard.csv"), index=False)

    # 7. optional AI explanations
    if explanations is not None:
        ex = pd.read_csv(explanations) if isinstance(explanations, str) else explanations
        ex.to_csv(os.path.join(out_dir, "explanations.csv"), index=False)

    # 8. run log
    log = dict(
        company=company, source_file=os.path.basename(source_file), analysed_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        engine_version=ENGINE_VERSION, currency=cur, rows_in_file=result["quality"]["rows_in_file"],
        rows_used=result["quality"]["rows_used"], dropped=result["quality"]["dropped"],
        warnings=result["quality"]["warnings"], detectors=result["quality"]["detectors"],
        thresholds={k: cfg[k] for k in ("price_tolerance", "approval_limit_days", "late_days", "min_pattern", "decline_days", "decline_window")},
        column_matches={k: dict(column=v["column"], confidence=v["confidence"], source=v["source"]) for k, v in result["mapping"].items()},
        findings=len(findings), evidence_rows=len(ev), evidence_counts_match_findings=counts_ok,
        total_identified_exposure=float(findings["identified_exposure"].sum()) if len(findings) else 0.0,
        total_order_value_held_up=float(findings["order_value_held_up"].sum()) if len(findings) else 0.0,
        risk_model=metrics, scorecard=score,
        location_dimensions=result.get("location_dimensions", {}),
        note="Amounts are identified exposure, not recovered money, until the business confirms recovery.")
    with open(os.path.join(out_dir, "run_log.json"), "w") as fh:
        json.dump(log, fh, indent=2, default=str)

    print(f"\nDATA PACK for {company} -> {out_dir}/")
    print(f"  findings: {len(findings)} | evidence rows: {len(ev)} | counts agree with findings: {counts_ok}")
    print(f"  identified exposure: {cur} {log['total_identified_exposure']:,.0f} | order value held up: {cur} {log['total_order_value_held_up']:,.0f}")
    if score:
        print(f"  scorecard: {score['planted']} planted, {score['found']} found, {score['missed']} missed, {score['false_alarms']} false alarms")
    else:
        print("  scorecard: no answer key for this company (normal for real data)")
    print("  files:", ", ".join(sorted(os.listdir(out_dir))))
    if zip_it:
        zip_path = shutil.make_archive(out_dir, "zip", out_dir)
        print(f"  zipped: {zip_path}")
        try:
            from google.colab import files
            files.download(zip_path)
        except ImportError:
            pass
    return out_dir

# Public helpers for the company onboarding layer.
__all__ = [
    "CONTRACT", "REQUIRED", "FLAT_FIELDS", "TABLE_FIELDS", "DATASET_REGISTRY",
    "DEFAULT_CONFIG", "DETECTORS", "ENGINE_VERSION", "read_any",
    "suggest_mapping", "mapping_candidates", "detect_dataset_type",
    "onboard", "onboard_tables", "apply_mapping", "quality_report",
    "detect", "to_trace", "build_data_pack", "build_evidence",
]



def _supplemental_control_readiness(typed_tables):
    """Report readiness from each control's actual mapped source fields.

    "ready" means the required dataset fields are mapped, not that a finding
    exists or that every source row contains valid evidence. Missing inputs are
    explicitly reported as skipped rather than being represented as clean.
    """
    def fields(dataset):
        frame = typed_tables.get(dataset)
        return set(frame.columns) if frame is not None else set()

    def has(dataset, *required):
        return dataset in typed_tables and set(required).issubset(fields(dataset))

    def any_field(dataset, *choices):
        return dataset in typed_tables and bool(fields(dataset).intersection(choices))

    orders = fields("orders")
    invoices = fields("invoices")
    suppliers = fields("suppliers")
    payments = fields("payments")
    receipts = fields("receipts")
    contracts = fields("contracts")
    returns = fields("returns")
    requisitions = fields("requisitions")
    inventory = fields("inventory")
    budgets = fields("budgets")
    price_amendments = fields("price_amendments")
    quotations = fields("quotations")
    payment_supplier_fields = payments.intersection({"supplier_id", "supplier"})
    invoice_supplier_fields = invoices.intersection({"supplier_id", "supplier"})
    supplier_context_compatible = (
        not payment_supplier_fields and not invoice_supplier_fields
        or "supplier_id" in payment_supplier_fields and "supplier_id" in invoice_supplier_fields
        or "supplier" in payment_supplier_fields and "supplier" in invoice_supplier_fields
    )
    payment_currency_context_compatible = ("currency" in payments) == ("currency" in invoices)
    payment_invoice_context_compatible = (
        supplier_context_compatible and payment_currency_context_compatible
    )

    invoice_supplier_link = (
        "supplier" in invoices
        or ({"supplier_id"} <= invoices and {"supplier_id", "supplier"} <= suppliers)
        or ({"po_id"} <= invoices and {"po_id", "supplier"} <= orders)
    )
    supplier_status_link = (
        {"supplier", "supplier_status"} <= orders
        or ({"supplier_id"} <= orders and {"supplier_id", "supplier_status"} <= suppliers)
        or ({"supplier"} <= orders and {"supplier", "supplier_status"} <= suppliers)
    )
    return_supplier_link = (
        "supplier_id" in returns
        or ({"po_id"} <= returns and {"po_id", "supplier_id"} <= orders)
    )
    receipt_quantity = bool(receipts.intersection({"accepted_qty", "received_qty"}))
    receipt_supplier_fields = receipts.intersection({"supplier_id", "supplier"})
    invoice_supplier_fields_for_receipts = invoices.intersection({"supplier_id", "supplier"})
    receipt_supplier_compatible = (
        not receipt_supplier_fields and not invoice_supplier_fields_for_receipts
        or "supplier_id" in receipt_supplier_fields
        and "supplier_id" in invoice_supplier_fields_for_receipts
        or "supplier" in receipt_supplier_fields
        and "supplier" in invoice_supplier_fields_for_receipts
    )
    receipt_currency_compatible = ("currency" in invoices) == ("currency" in receipts)
    receipt_uom_compatible = ("unit_of_measure" in invoices) == ("unit_of_measure" in receipts)
    receipt_product_compatible = ("product_id" in invoices) == ("product_id" in receipts)
    receipt_context_compatible = (
        receipt_supplier_compatible and receipt_currency_compatible
        and receipt_uom_compatible and receipt_product_compatible
    )
    budget_amount = (
        "po_total_amount" in orders
        or {"ordered_qty", "po_unit_price"} <= orders
    )
    contract_savings_supplier_compatible = (
        {"supplier_id"} <= orders and {"supplier_id"} <= contracts
        or {"supplier"} <= orders and {"supplier"} <= contracts
    )

    checks = {
        "Duplicate invoices": (
            any_field("invoices", "invoice_id", "invoice_number") and invoice_supplier_link,
            "needs invoice ID/number and a reliable supplier link",
        ),
        "Duplicate purchase orders": (
            has("orders", "po_id", "supplier"),
            "needs purchase-order ID and supplier",
        ),
        "Contract price violations": (
            has("orders", "contract_id", "po_unit_price")
            and has("contracts", "contract_id", "contract_unit_price"),
            "needs linked order/contract IDs and both PO and contract unit prices",
        ),
        "Negotiated savings estimates": (
            has("orders", "contract_id", "supplier", "product_id", "po_date", "ordered_qty", "po_unit_price", "currency", "unit_of_measure")
            and has("contracts", "contract_id", "product_id", "baseline_unit_price", "contract_unit_price", "currency", "unit_of_measure")
            and contract_savings_supplier_compatible,
            "needs a dated PO and an unambiguous matching contract with an explicit pre-negotiation baseline, negotiated rate, supplier, product, currency and unit context",
        ),
        "Unapproved price amendments": (
            has("price_amendments", "approval_status", "amended_unit_price"),
            "needs price amendment records, amended unit prices and explicit approval status",
        ),
        "Supplier quotation comparison": (
            has("quotations", "requisition_id", "quote_unit_price", "currency")
            and any_field("quotations", "product_id", "product")
            and any_field("quotations", "supplier_id", "supplier"),
            "needs requisition-linked quotes with product, supplier, price and currency; unit and comparable quote dates improve matching",
        ),
        "Purchases against expired contracts": (
            has("orders", "contract_id", "po_date")
            and has("contracts", "contract_id", "contract_end_date"),
            "needs linked contract IDs, PO dates and contract expiry dates",
        ),
        "Repeated supplier returns or disputes": (
            "return_id" in returns and return_supplier_link,
            "needs return IDs and supplier IDs or a PO-to-supplier link",
        ),
        "Rejected or poor-quality receipts": (
            "quality_status" in receipts,
            "needs receipts with an explicit quality status",
        ),
        "Purchases from unapproved suppliers": (
            "supplier" in orders and supplier_status_link,
            "needs purchase orders and an explicit supplier-master status",
        ),
        "Inventory at or below reorder level": (
            has("inventory", "stock_on_hand", "reorder_level", "as_of_date"),
            "needs stock-on-hand, reorder-level quantities and an inventory snapshot date",
        ),
        "Duplicate payment reference": (
            any_field("payments", "payment_reference", "payment_id"),
            "needs payment reference or payment ID",
        ),
        "Payments exceed invoice amount": (
            has("payments", "invoice_id", "payment_amount")
            and has("invoices", "invoice_id", "invoice_amount")
            and payment_invoice_context_compatible,
            "needs invoice/payment IDs and amounts, with matching supplier and currency context whenever either source provides those fields",
        ),
        "Payment without matching purchase order": (
            has("payments", "po_id") and has("orders", "po_id")
            and (
                not payments.intersection({"supplier_id", "supplier"})
                and not orders.intersection({"supplier_id", "supplier"})
                or "supplier_id" in payments and "supplier_id" in orders
                or "supplier" in payments and "supplier" in orders
            )
            and (("currency" in payments) == ("currency" in orders)),
            "needs payment and PO identifiers, with comparable supplier and currency context whenever supplied",
        ),
        "Payment without matching invoice": (
            has("payments", "invoice_id") and has("invoices", "invoice_id")
            and payment_invoice_context_compatible,
            "needs invoice identifiers and comparable supplier/currency context across both datasets",
        ),
        "Purchases against rejected requisitions": (
            has("orders", "requisition_id")
            and has("requisitions", "requisition_id", "requisition_status"),
            "needs PO requisition IDs and requisition IDs/status",
        ),
        "Invoice quantity exceeds accepted receipt": (
            has("invoices", "po_id", "invoice_qty")
            and has("receipts", "po_id") and receipt_quantity
            and receipt_context_compatible,
            "needs invoice PO IDs/quantities and receipt PO IDs/accepted or received quantities, with comparable supplier, currency, unit and product context whenever supplied",
        ),
        "Purchase commitments exceed approved budget": (
            has("orders", "po_date", "currency") and budget_amount
            and has("budgets", "budget_amount", "period_start", "period_end", "budget_status", "currency"),
            "needs dated PO commitments, comparable currency and approved dated budgets",
        ),
        "Approval limit monitoring": (
            has("orders", "po_id", "po_total_amount", "currency")
            and has("approvals", "po_id", "approval_stage")
            and has("approval_limits", "approval_level", "max_amount", "currency"),
            "needs PO totals and currency, approval events with an explicitly mapped stage/level, and a company-supplied authority matrix with limits by level and currency",
        ),
        "Possible split purchasing around approval limits": (
            has("orders", "po_id", "po_date", "supplier_id", "po_total_amount", "currency", "department")
            and any_field("orders", "category", "product_id", "product")
            and has("approvals", "po_id", "approval_stage")
            and has("approval_limits", "approval_level", "max_amount", "currency"),
            "needs dated PO totals, exact supplier IDs, comparable currency, department and product/category context, mapped approval stages and a company-supplied authority matrix",
        ),
    }
    return {
        name: "ready" if ready else f"skipped - {reason}"
        for name, (ready, reason) in checks.items()
    }


def _multi_table_control_findings(typed_tables, control_source_tables, config):
    """Run document/master-data controls only when their source tables are supplied."""
    from seepsight.control_detectors import (
        detect_duplicate_invoices, detect_duplicate_purchase_orders,
        detect_contract_price_violations, detect_purchases_against_expired_contracts,
        detect_unapproved_supplier_purchases,
        detect_inventory_reorder_risks, detect_duplicate_payments,
        detect_invoice_payment_overages, detect_payments_without_matching_invoice,
        detect_payments_without_matching_purchase_order,
        detect_repeated_supplier_returns,
        detect_rejected_or_poor_quality_receipts,
        detect_purchases_against_rejected_requisitions,
        detect_invoice_quantity_overbilling,
        detect_purchase_commitments_over_budget,
        detect_unapproved_price_amendments, compare_supplier_quotations,
        calculate_negotiated_savings,
    )

    rows, warnings = [], []
    orders = typed_tables.get("orders", pd.DataFrame()).copy()
    suppliers = typed_tables.get("suppliers", pd.DataFrame()).copy()
    invoices = typed_tables.get("invoices", pd.DataFrame()).copy()
    contracts = typed_tables.get("contracts", pd.DataFrame()).copy()
    inventory = typed_tables.get("inventory", pd.DataFrame()).copy()
    receipts = typed_tables.get("receipts", pd.DataFrame()).copy()
    budgets = typed_tables.get("budgets", pd.DataFrame()).copy()
    price_amendments = typed_tables.get("price_amendments", pd.DataFrame()).copy()
    quotations = typed_tables.get("quotations", pd.DataFrame()).copy()
    approvals = typed_tables.get("approvals", pd.DataFrame()).copy()
    approval_limits = typed_tables.get("approval_limits", pd.DataFrame()).copy()

    def add(control, entity, evidence, po_id=None, first_seen=None,
            leakage=0.0, orders_held=0.0, review_amount=0.0, severity="Low",
            estimated_savings=0.0):
        rows.append({
            "finding_type": control, "entity": str(entity or "Unassigned"),
            "severity": severity, "affected_orders": 1 if po_id else 0,
            "leakage": float(leakage or 0.0), "orders_held": float(orders_held or 0.0),
            "review_amount": float(review_amount or 0.0),
            "estimated_savings": float(estimated_savings or 0.0),
            "first_seen": first_seen, "last_seen": first_seen,
            "po_id": po_id, "po_ids": [po_id] if po_id else [],
            "supplier_count": 1 if entity else 0,
            "supplier_names": [str(entity)] if entity else [],
            "evidence": str(evidence),
        })

    supplier_name_by_id = {}
    if {"supplier_id", "supplier"}.issubset(suppliers.columns):
        supplier_lookup = suppliers[["supplier_id", "supplier"]].copy()
        supplier_lookup["_supplier_key"] = _id_key(supplier_lookup["supplier_id"])
        supplier_lookup["_supplier_name"] = supplier_lookup["supplier"].astype("string").str.strip()
        supplier_lookup = supplier_lookup[
            supplier_lookup["_supplier_key"].notna()
            & supplier_lookup["_supplier_name"].notna()
            & supplier_lookup["_supplier_name"].ne("")
        ]
        name_counts = supplier_lookup.groupby("_supplier_key")["_supplier_name"].nunique()
        ambiguous_supplier_keys = set(name_counts[name_counts > 1].index)
        supplier_lookup = supplier_lookup[
            ~supplier_lookup["_supplier_key"].isin(ambiguous_supplier_keys)
        ].drop_duplicates("_supplier_key")
        supplier_name_by_id = supplier_lookup.set_index("_supplier_key")["_supplier_name"].to_dict()

    def _supplier_label(supplier_id):
        if supplier_id is None or pd.isna(supplier_id):
            return "Unlinked supplier"
        key = _id_key(pd.Series([supplier_id])).iloc[0]
        return supplier_name_by_id.get(key, str(supplier_id))

    raw_orders = control_source_tables.get("orders", pd.DataFrame())
    if not raw_orders.empty:
        duplicates = detect_duplicate_purchase_orders(raw_orders)
        for item in duplicates.itertuples():
            add("Duplicate purchase order", item.supplier,
                f"{item.evidence}; document {item.document_id} appears in {item.record_count} matching source rows.",
                first_seen=None)

    if not invoices.empty:
        if "supplier" not in invoices.columns and not suppliers.empty:
            if {"supplier_id", "supplier"} <= set(suppliers.columns) and "supplier_id" in invoices.columns:
                lookup = suppliers[["supplier_id", "supplier"]].copy()
                lookup["_supplier_key"] = lookup["supplier_id"].astype("string").str.strip().str.casefold()
                lookup["_supplier_name"] = lookup["supplier"].astype("string").str.strip().str.casefold()
                lookup = lookup[lookup["_supplier_key"].notna() & lookup["_supplier_key"].ne("")
                                & lookup["_supplier_name"].notna() & lookup["_supplier_name"].ne("")]
                name_counts = lookup.groupby("_supplier_key")["_supplier_name"].nunique()
                ambiguous = set(name_counts[name_counts > 1].index)
                lookup = lookup[~lookup["_supplier_key"].isin(ambiguous)].drop_duplicates("_supplier_key")
                lookup = lookup[["_supplier_key", "supplier"]]
                invoices["_supplier_key"] = invoices["supplier_id"].astype("string").str.strip().str.casefold()
                invoices = invoices.merge(lookup, on="_supplier_key", how="left", validate="many_to_one")
                if ambiguous:
                    warnings.append(
                        f"Duplicate-invoice supplier linking excluded {len(ambiguous)} supplier master key(s) with conflicting names."
                    )
        if "supplier" not in invoices.columns and "po_id" in invoices.columns and "supplier" in orders.columns:
            lookup = orders[["po_id", "supplier"]].copy()
            lookup["_po_key"] = lookup["po_id"].astype("string").str.strip().str.casefold()
            lookup["_supplier_name"] = lookup["supplier"].astype("string").str.strip().str.casefold()
            lookup = lookup[lookup["_po_key"].notna() & lookup["_po_key"].ne("")
                            & lookup["_supplier_name"].notna() & lookup["_supplier_name"].ne("")]
            supplier_counts = lookup.groupby("_po_key")["_supplier_name"].nunique()
            ambiguous = set(supplier_counts[supplier_counts > 1].index)
            lookup = lookup[~lookup["_po_key"].isin(ambiguous)].drop_duplicates("_po_key")
            lookup = lookup[["_po_key", "supplier"]]
            invoices["_po_key"] = invoices["po_id"].astype("string").str.strip().str.casefold()
            invoices = invoices.merge(lookup, on="_po_key", how="left", validate="many_to_one")
            if ambiguous:
                warnings.append(
                    f"Duplicate-invoice supplier linking excluded {len(ambiguous)} purchase-order key(s) with conflicting suppliers."
                )
        if "supplier" in invoices.columns:
            duplicates = detect_duplicate_invoices(invoices)
            for item in duplicates.itertuples():
                add("Duplicate invoice", item.supplier,
                    f"{item.evidence}; invoice {item.document_id} appears in {item.record_count} matching source rows.",
                    first_seen=None)
        else:
            warnings.append("Duplicate invoice control skipped: invoice supplier could not be reliably linked to a supplier master or purchase order.")

    if not orders.empty and not suppliers.empty:
        supplier_orders = orders.copy()
        master_key = (
            "supplier_id"
            if "supplier_id" in supplier_orders.columns and "supplier_id" in suppliers.columns
            else "supplier"
            if "supplier" in supplier_orders.columns and "supplier" in suppliers.columns
            else None
        )
        if master_key and "supplier_status" in suppliers.columns:
            master = suppliers[[master_key, "supplier_status"]].copy()
            master["_join_key"] = master[master_key].astype("string").str.strip().str.casefold()
            master["_status_key"] = master["supplier_status"].astype("string").str.strip().str.casefold()
            master = master[
                master["_join_key"].notna() & master["_join_key"].ne("")
                & master["_status_key"].notna() & master["_status_key"].ne("")
            ]
            status_counts = master.groupby("_join_key")["_status_key"].nunique()
            ambiguous_keys = set(status_counts[status_counts > 1].index)
            master = master[~master["_join_key"].isin(ambiguous_keys)].drop_duplicates("_join_key")
            master = master[["_join_key", "supplier_status"]].rename(
                columns={"supplier_status": "_supplier_master_status"}
            )
            supplier_orders["_join_key"] = supplier_orders[master_key].astype("string").str.strip().str.casefold()
            supplier_orders = supplier_orders.drop(columns=["supplier_status"], errors="ignore").merge(
                master, on="_join_key", how="left", validate="many_to_one",
            ).rename(columns={"_supplier_master_status": "supplier_status"})
            if ambiguous_keys:
                warnings.append(
                    f"Unapproved-supplier control excluded {len(ambiguous_keys)} supplier master key(s) with conflicting status records; resolve the supplier master before assessing those purchases."
                )
        if "supplier_status" in supplier_orders.columns:
            findings = detect_unapproved_supplier_purchases(supplier_orders)
            for item in findings.itertuples():
                add("Purchase from unapproved supplier", item.supplier,
                    item.evidence + f"; recorded status: {item.supplier_status}.",
                    po_id=item.po_id or None)

    if not quotations.empty:
        quote_comparisons = compare_supplier_quotations(quotations)
        for item in quote_comparisons.itertuples():
            add(
                "Supplier quotation comparison",
                f"Requisition {item.requisition_id} / Product {item.product_key}",
                item.evidence,
                first_seen=item.quote_date,
                severity="Low",
            )

    if not price_amendments.empty:
        amendment_findings = detect_unapproved_price_amendments(price_amendments)
        for item in amendment_findings.itertuples():
            supplier = _supplier_label(item.supplier_id) if item.supplier_id else "Unassigned supplier"
            price_change = (
                f"; original unit price {item.original_unit_price:g}, amended unit price "
                f"{item.amended_unit_price:g}, difference {item.difference_per_unit:g} per unit"
                if pd.notna(item.original_unit_price) and pd.notna(item.difference_per_unit)
                else f"; amended unit price {item.amended_unit_price:g}; original price not recorded"
            )
            add(
                "Unapproved price amendment", supplier,
                item.evidence + price_change,
                po_id=item.po_id or None,
                first_seen=item.effective_date,
                severity="High",
            )

    if not orders.empty and not contracts.empty:
        # A contract ID alone is not sufficient when the source also supplies
        # product, supplier, currency or unit context. Match every comparable
        # context field, and skip rather than silently apply a mismatched master.
        join_keys = ["contract_id"] if "contract_id" in orders.columns and "contract_id" in contracts.columns else []
        context_problem = None
        for key in ("product_id",):
            left, right = key in orders.columns, key in contracts.columns
            if left != right:
                context_problem = f"{key} is present on only one side"
                break
            if left and key not in join_keys:
                join_keys.append(key)
        supplier_key = None
        if "supplier_id" in orders.columns or "supplier_id" in contracts.columns:
            if "supplier_id" in orders.columns and "supplier_id" in contracts.columns:
                supplier_key = "supplier_id"
            elif "supplier" in orders.columns and "supplier" in contracts.columns:
                supplier_key = "supplier"
            else:
                context_problem = context_problem or "supplier identity is not comparable across orders and contracts"
        elif "supplier" in orders.columns or "supplier" in contracts.columns:
            if "supplier" in orders.columns and "supplier" in contracts.columns:
                supplier_key = "supplier"
            else:
                context_problem = context_problem or "supplier identity is present on only one side"
        if supplier_key and supplier_key not in join_keys:
            join_keys.append(supplier_key)
        for key in ("currency", "unit_of_measure"):
            left, right = key in orders.columns, key in contracts.columns
            if left != right:
                context_problem = context_problem or f"{key} is present on only one side"
            elif left and key not in join_keys:
                join_keys.append(key)

        if "contract_id" not in join_keys:
            warnings.append("Contract controls skipped: orders and contracts do not share a mapped contract_id.")
        elif context_problem:
            warnings.append(f"Contract price and expiry controls skipped: {context_problem}; map comparable fields before matching.")
        else:
            contract_fields = [c for c in (
                "contract_id", "product_id", "supplier_id", "supplier",
                "currency", "unit_of_measure", "contract_unit_price",
                "contract_start_date", "contract_end_date", "baseline_unit_price",
            ) if c in contracts.columns]
            contract_master = contracts[contract_fields].drop_duplicates()

            # Pandas can match null merge keys to other null merge keys. That
            # is unsafe for procurement identity/context fields: two records
            # with missing product, supplier, currency or unit are not a
            # verified match. Exclude incomplete keys from both sides and make
            # the skipped rows visible instead of manufacturing a relationship.
            def _has_complete_contract_key(frame):
                complete = frame[join_keys].notna().all(axis=1)
                for key in join_keys:
                    if pd.api.types.is_object_dtype(frame[key]) or pd.api.types.is_string_dtype(frame[key]):
                        values = frame[key].astype("string").str.strip()
                        complete &= values.notna() & values.ne("")
                return complete

            valid_order_mask = _has_complete_contract_key(orders)
            valid_contract_mask = _has_complete_contract_key(contract_master)
            skipped_order_rows = int((~valid_order_mask).sum())
            skipped_contract_rows = int((~valid_contract_mask).sum())
            if skipped_order_rows or skipped_contract_rows:
                warnings.append(
                    "Contract matching excluded "
                                       + f"{skipped_order_rows} order row(s) and {skipped_contract_rows} contract row(s) "
                    + "with missing contract/product/supplier/currency/unit identity fields."
                )
            orders_for_contracts = orders.loc[valid_order_mask].copy()
            contract_master = contract_master.loc[valid_contract_mask].copy()
            contract_renames = {}
            if "baseline_unit_price" in contract_master.columns:
                contract_renames["baseline_unit_price"] = "_contract_baseline_unit_price"
            if "contract_unit_price" in contract_master.columns:
                contract_renames["contract_unit_price"] = "_contract_unit_price"
            if contract_renames:
                contract_master = contract_master.rename(columns=contract_renames)
            if contract_master.duplicated(join_keys).any():
                warnings.append("Contract price control skipped: multiple contract records match the same contract/product/supplier/currency/unit key; resolve contract versions before comparison.")
                warnings.append("Expired-contract control skipped: multiple contract records match the same contract/product/supplier/currency/unit key; resolve contract versions before assessment.")
            else:
                comparison = orders_for_contracts.merge(contract_master, on=join_keys, how="left", suffixes=("", "_contract"))
                if "_contract_unit_price" in comparison.columns:
                    comparison["contract_unit_price"] = comparison["_contract_unit_price"]
                    findings = detect_contract_price_violations(comparison)
                    for item in findings.itertuples():
                        variance_amount = (
                            item.potential_overcharge
                            if pd.notna(item.potential_overcharge) else 0.0
                        )
                        add(
                            "Contract price violation", item.supplier,
                            item.evidence + f"; PO unit price {item.po_unit_price:g}, contract unit price {item.contract_unit_price:g}, difference {item.difference_per_unit:g} per unit."
                            + (f" Quantity {item.quantity:g}; potential variance {variance_amount:g} {item.currency}."
                               if variance_amount > 0 else " Quantity-based variance is unavailable."),
                            po_id=item.po_id or None,
                            leakage=variance_amount,
                            severity="Medium" if variance_amount > 0 else "Low",
                        )
                if "_contract_baseline_unit_price" in comparison.columns and "_contract_unit_price" in comparison.columns:
                    # Use only the explicit baseline and negotiated rate recorded on the
                    # matched contract; similarly named PO fields cannot replace them.
                    comparison["baseline_unit_price"] = comparison["_contract_baseline_unit_price"]
                    comparison["contract_unit_price"] = comparison["_contract_unit_price"]
                    savings_estimates = calculate_negotiated_savings(comparison)
                    for item in savings_estimates.itertuples():
                        add(
                            "Negotiated savings estimate", item.supplier,
                            item.evidence,
                            po_id=item.po_id or None,
                            first_seen=item.po_date if hasattr(item, "po_date") else None,
                            # Price variance is recorded once on the contract-price
                            # finding; savings estimates must not duplicate exposure.
                            leakage=0.0,
                            severity="Low",
                            estimated_savings=item.estimated_negotiated_savings,
                        )
                if "contract_end_date" not in contract_master.columns:
                    warnings.append("Expired-contract control skipped: the contracts dataset has no mapped contract expiry date.")
                else:
                    expiry_fields = [c for c in contract_fields if c in (
                        "contract_id", "product_id", "supplier_id", "supplier",
                        "currency", "unit_of_measure", "contract_end_date",
                    )]
                    expiry_master = contracts[expiry_fields].drop_duplicates()
                    expiry_master = expiry_master.loc[_has_complete_contract_key(expiry_master)].copy()
                    expiry_comparison = orders_for_contracts.merge(expiry_master, on=join_keys, how="left", suffixes=("", "_contract"))
                    expiry_findings = detect_purchases_against_expired_contracts(expiry_comparison)
                    for item in expiry_findings.itertuples():
                        add("Purchase against expired contract", item.supplier,
                            item.evidence + f"; PO {item.po_id}, contract {item.contract_id}, PO date {item.po_date}, contract expiry {item.contract_end_date}.",
                            po_id=item.po_id or None, first_seen=item.po_date)
    if not receipts.empty:
        quality_findings = detect_rejected_or_poor_quality_receipts(receipts)
        for item in quality_findings.itertuples():
            entity = item.supplier_id or item.product_id or "Unlinked receipt"
            details = (
                f"Receipt {item.receipt_id or 'unknown'} is explicitly marked "
                f"{item.quality_status!r}; rejected quantity "
                f"{item.rejected_qty if pd.notna(item.rejected_qty) else 'not recorded'}, "
                f"accepted quantity {item.accepted_qty if pd.notna(item.accepted_qty) else 'not recorded'}. "
                "Verify the inspection report, acceptance criteria and any replacement or credit note."
            )
            add("Rejected or poor-quality receipt", entity, details,
                po_id=item.po_id or None)

    if not invoices.empty and not receipts.empty:
        quantity_overbilling = detect_invoice_quantity_overbilling(invoices, receipts)
        for item in quantity_overbilling.itertuples():
            add(
                "Invoice quantity exceeds accepted receipt",
                item.product_id or "PO " + item.po_id,
                item.evidence + f"; invoice quantity {item.invoice_qty:g}, accepted quantity {item.accepted_qty:g}, difference {item.overbilled_qty:g}.",
                po_id=item.po_id or None,
            )
        if (
            "invoice_qty" not in invoices.columns
            or not ({"accepted_qty", "received_qty"} & set(receipts.columns))
        ):
            warnings.append(
                "Invoice quantity reconciliation skipped: invoice quantity and accepted/received receipt quantity are required."
            )

    if not budgets.empty:
        budget_findings = detect_purchase_commitments_over_budget(orders, budgets)
        for item in budget_findings.itertuples():
            add("Purchase commitments exceed approved budget", item.budget_id or "Unidentified budget",
                item.evidence + f"; commitment basis: {item.commitment_basis}.",
                first_seen=item.period_start, review_amount=float(item.overrun_amount),
                severity="Medium")
        if ("po_date" not in orders.columns or "currency" not in orders.columns
                or not {"budget_amount", "period_start", "period_end", "budget_status"}.issubset(budgets.columns)):
            warnings.append("Budget commitment control skipped: approved dated budgets, currency, PO dates and comparable PO amounts are required.")

    requisitions = typed_tables.get("requisitions", pd.DataFrame()).copy()
    if not orders.empty and not requisitions.empty:
        rejected_requisition_findings = detect_purchases_against_rejected_requisitions(
            orders, requisitions
        )
        for item in rejected_requisition_findings.itertuples():
            add(
                "Purchase against rejected requisition",
                item.supplier or "Unassigned supplier",
                item.evidence
                + f"; PO {item.po_id or 'unknown'} references requisition "
                + f"{item.requisition_id} with status {item.requisition_status!r}.",
                po_id=item.po_id or None,
            )
        if (
            "requisition_id" not in orders.columns
            or not {"requisition_id", "requisition_status"}.issubset(requisitions.columns)
        ):
            warnings.append(
                "Rejected-requisition control skipped: purchase orders need a requisition ID "
                "and the requisitions dataset needs requisition ID and status."
            )

    returns = typed_tables.get("returns", pd.DataFrame()).copy()
    if not returns.empty:
        if "supplier_id" not in returns.columns and "po_id" in returns.columns and {"po_id", "supplier_id"} <= set(orders.columns):
            supplier_links = orders[["po_id", "supplier_id"]].dropna().drop_duplicates()
            if supplier_links.duplicated("po_id").any():
                warnings.append("Repeated-return control skipped for PO-linked rows: purchase orders map to conflicting supplier IDs.")
            else:
                returns = returns.merge(supplier_links, on="po_id", how="left")
        if "supplier_id" in returns.columns:
            if "supplier" not in returns.columns and {"supplier_id", "supplier"} <= set(suppliers.columns):
                supplier_names = suppliers[["supplier_id", "supplier"]].dropna().drop_duplicates()
                if supplier_names.duplicated("supplier_id").any():
                    warnings.append("Repeated-return control will use supplier IDs because supplier master names are ambiguous.")
                else:
                    returns = returns.merge(supplier_names, on="supplier_id", how="left")
            repeated_returns = detect_repeated_supplier_returns(returns)
            for item in repeated_returns.itertuples():
                qty_text = f", recorded returned quantity {item.return_qty:g}" if pd.notna(item.return_qty) else ""
                reasons_text = f"; recorded reasons: {', '.join(item.reasons)}" if item.reasons else ""
                add("Repeated supplier returns or disputes", item.supplier,
                    item.evidence + f"; return IDs: {', '.join(item.return_ids)}{qty_text}{reasons_text}.",
                    first_seen=None)
        else:
            warnings.append("Repeated-return control skipped: supplier IDs could not be mapped from the returns or purchase-order dataset.")

    # Detect possible split purchasing only when each PO maps to one explicit
    # approval stage and that stage maps to one authority limit in the same currency.
    if not approvals.empty and not approval_limits.empty:
        required_order_fields = {"po_id", "po_date", "supplier_id", "po_total_amount", "currency", "department"}
        has_product_context = bool(set(orders.columns).intersection({"category", "product_id", "product"}))
        if required_order_fields <= set(orders.columns) and has_product_context and {"po_id", "approval_stage"} <= set(approvals.columns) and {"approval_level", "max_amount", "currency"} <= set(approval_limits.columns):
            from seepsight.purchase_splitting import detect_purchase_splitting
            event_rows = approvals[["po_id", "approval_stage"]].copy()
            event_rows["_po_key"] = _id_key(event_rows["po_id"])
            event_rows["_stage_key"] = event_rows["approval_stage"].astype("string").str.strip().str.casefold()
            event_rows = event_rows[event_rows["_po_key"].notna() & event_rows["_stage_key"].notna() & event_rows["_stage_key"].ne("")]
            unique_stages = event_rows.groupby("_po_key")["_stage_key"].agg(lambda values: sorted(set(values.tolist())))
            matrix = approval_limits.copy().drop_duplicates().reset_index(drop=True)
            matrix["_stage_key"] = matrix["approval_level"].astype("string").str.strip().str.casefold()
            matrix["_currency_key"] = matrix["currency"].astype("string").str.strip().str.upper()
            matrix["_limit_value"] = pd.to_numeric(matrix["max_amount"], errors="coerce")
            matrix = matrix[matrix["_limit_value"].notna() & matrix["_limit_value"].ge(0) & matrix["_limit_value"].lt(float("inf"))]
            matrix_counts = matrix.groupby(["_stage_key", "_currency_key"]).size()
            limit_lookup = {}
            for _, authority_row in matrix.iterrows():
                key = (authority_row["_stage_key"], authority_row["_currency_key"])
                if matrix_counts.get(key, 0) == 1:
                    limit_lookup[key] = float(authority_row["_limit_value"])
            split_orders = orders.copy()
            split_orders["_po_key"] = _id_key(split_orders["po_id"])
            split_orders["_stage_key"] = split_orders["_po_key"].map(lambda key: unique_stages.get(key, []) if key else [])
            split_orders["_approval_stage"] = split_orders["_stage_key"].map(lambda values: values[0] if len(values) == 1 else "")
            split_orders["_currency_key"] = split_orders["currency"].astype("string").str.strip().str.upper()
            split_orders["approval_threshold"] = split_orders.apply(lambda row: limit_lookup.get((row["_approval_stage"], row["_currency_key"])), axis=1)
            split_orders = split_orders[split_orders["approval_threshold"].notna()].copy()
            product_present = pd.Series(False, index=split_orders.index)
            for product_field in ("category", "product_id", "product"):
                if product_field in split_orders.columns:
                    product_present = product_present | (split_orders[product_field].notna() & split_orders[product_field].astype("string").str.strip().ne(""))
            department_present = split_orders["department"].notna() & split_orders["department"].astype("string").str.strip().ne("")
            split_orders = split_orders[product_present & department_present].copy()
            if not split_orders.empty:
                split_result = detect_purchase_splitting(
                    split_orders,
                    window_days=int(config.get("split_purchase_window_days", 7)),
                    proximity_ratio=config.get("split_purchase_proximity_ratio", 0.8),
                )
                for candidate in split_result["candidates"].itertuples():
                    ids = list(candidate.po_ids)
                    aggregate = float(candidate.aggregate_amount)
                    rows.append({
                        "finding_type": "Possible split purchasing around approval limit - review required",
                        "entity": str(candidate.supplier), "severity": "Medium",
                        "affected_orders": int(candidate.order_count), "leakage": 0.0,
                        "orders_held": 0.0, "review_amount": aggregate, "estimated_savings": 0.0,
                        "first_seen": candidate.period_start, "last_seen": candidate.period_end,
                        "po_id": None, "po_ids": ids, "supplier_count": 1,
                        "supplier_names": [str(candidate.supplier)],
                        "evidence": "POs " + ", ".join(ids) + " each fall below the uniquely matched approval threshold; combined order value " + str(aggregate) + " " + str(candidate.currency) + " meets or exceeds " + str(candidate.approval_threshold) + " " + str(candidate.currency) + ". This is a review candidate, not proof of deliberate splitting or control evasion.",
                    })
        else:
            warnings.append("Split-purchasing review skipped: it requires dated PO totals, supplier IDs, currency, department and product/category context, approval stages and a company-supplied authority matrix.")

    # Evaluate approval-limit exceptions against the same explicit authority matrix.
    if not approvals.empty and not approval_limits.empty:
        from seepsight.approval_limit_monitor import monitor_approval_limits
        if {"approval_stage", "po_id"} <= set(approvals.columns) and {"approval_level", "max_amount", "currency"} <= set(approval_limits.columns) and {"po_id", "po_total_amount", "currency"} <= set(orders.columns):
            approval_events = approvals.rename(columns={"approval_stage": "approval_level"})
            authority_orders = orders[["po_id", "po_total_amount", "currency"]].rename(columns={"po_total_amount": "amount"})
            authority_result = monitor_approval_limits(approval_events, authority_orders, approval_limits)
            for item in authority_result["table"].itertuples():
                evidence = str(item.evidence) + " PO " + str(item.po_id) + ": recorded amount " + str(item.amount) + " " + str(item.currency) + "; configured limit " + str(item.configured_limit) + " " + str(item.currency) + ". Verify delegation, exception approvals and source records. This is a review candidate, not proof of unauthorised purchasing."
                add("Approval limit exceeded - review required", item.approval_level, evidence, po_id=str(item.po_id), review_amount=float(item.amount), severity="High")
        else:
            warnings.append("Approval-limit monitoring skipped: it requires PO ID, PO total and currency; approval PO ID and explicitly mapped approval stage/level; and an authority matrix with approval level, maximum amount and currency.")

    payments = typed_tables.get("payments", pd.DataFrame()).copy()
    if not payments.empty:
        duplicate_payments = detect_duplicate_payments(payments)
        for item in duplicate_payments.itertuples():
            add("Duplicate payment reference", item.supplier_id or "Unlinked supplier",
                item.evidence + f"; reference {item.payment_reference} appears in {item.record_count} matching transaction rows.",
                first_seen=None)
        if not orders.empty:
            unmatched_po = detect_payments_without_matching_purchase_order(payments, orders)
            for item in unmatched_po.itertuples():
                add(
                    "Payment without matching purchase order",
                    _supplier_label(item.supplier_id) if item.supplier_id else "Unlinked supplier",
                    item.evidence + f"; payment {item.payment_id or item.payment_reference}, PO reference {item.po_id or 'missing'}, amount {item.payment_amount if pd.notna(item.payment_amount) else 'unknown'} {item.currency}.",
                    first_seen=None,
                    review_amount=float(item.payment_amount) if pd.notna(item.payment_amount) else 0.0,
                    severity="Medium",
                )
        else:
            warnings.append(
                "Payment-to-purchase-order reconciliation skipped: no purchase-order ledger was supplied."
            )
        if invoices.empty:
            warnings.append("Payment-to-invoice reconciliation skipped: an invoices dataset is required.")
        else:
            unmatched = detect_payments_without_matching_invoice(payments, invoices)
            for item in unmatched.itertuples():
                add("Payment without matching invoice", _supplier_label(item.supplier_id),
                    item.evidence + f"; payment {item.payment_id or item.payment_reference}, invoice reference {item.invoice_id or 'missing'}, amount {item.payment_amount if pd.notna(item.payment_amount) else 'unknown'} {item.currency}.",
                    first_seen=None,
                    review_amount=float(item.payment_amount) if pd.notna(item.payment_amount) else 0.0,
                    severity="Medium")
            overages = detect_invoice_payment_overages(payments, invoices)
            for item in overages.itertuples():
                add("Payments exceed invoice amount", _supplier_label(item.supplier_id),
                    item.evidence + f"; invoice {item.invoice_id}: invoice amount {item.invoice_amount:g} {item.currency}, paid {item.paid_amount:g}, difference {item.overpayment_amount:g}.",
                    first_seen=None, leakage=float(item.overpayment_amount), severity="High")
            if not overages.empty and overages["invoice_id"].duplicated().any():
                warnings.append("Payment reconciliation found repeated invoice identifiers; verify supplier and currency keys before acting.")

    if not inventory.empty:
        stock_findings = detect_inventory_reorder_risks(inventory)
        for item in stock_findings.itertuples():
            product_label = item.product_id or item.sku or "Unidentified product"
            location = f" at {item.warehouse}" if item.warehouse else ""
            add("Inventory at or below reorder level", product_label,
                item.evidence + f"; stock {item.stock_on_hand:g}, reorder level {item.reorder_level:g}{location}.",
                first_seen=getattr(item, "as_of_date", None))

    if not rows:
        return pd.DataFrame(columns=[
            "finding_id", "finding_type", "entity", "severity", "affected_orders",
            "leakage", "orders_held", "first_seen", "last_seen", "po_id",
            "po_ids", "supplier_count", "supplier_names", "evidence",
        ]), warnings
    findings = pd.DataFrame(rows)
    findings.insert(0, "finding_id", [f"CTRL-{i + 1:05d}" for i in range(len(findings))])
    return findings, warnings
