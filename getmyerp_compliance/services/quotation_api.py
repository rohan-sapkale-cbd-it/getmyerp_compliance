"""Whitelisted APIs for creating, listing, submitting, and printing ERPNext Quotations.

Reuses core ERPNext ``Quotation`` and ``Item`` DocTypes without adding custom
fields or modifying core tables.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, money_in_words, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import (
    assert_manager,
    get_accessible_establishments,
)

DEFAULT_SERVICE_ITEM = "GME-COMPLIANCE-SVC"

DEFAULT_TERMS = """1. Payment Terms: 100% of consultancy retainer fees payable within 7 days of invoice date.
2. Statutory Challans: Government EPFO/ESIC challan amounts are strictly separate from consultancy fees and must be funded in advance or reimbursed within 3 business days.
3. Data Cut-off: Client shall share accurate monthly wage sheets, joiner/exit details, and attendance/NCP days before processing.
4. Confidentiality & Portal Security: All files are stored privately with access controls; client remains responsible for statutory data accuracy.
5. Validity: This quotation is valid until the date stated above."""


def _as_dict(val) -> dict:
    if isinstance(val, str):
        return json.loads(val)
    return dict(val or {})


def _ensure_service_item() -> str:
    """Return a valid non-stock service Item code without touching core schemas."""
    if frappe.db.exists("Item", DEFAULT_SERVICE_ITEM):
        return DEFAULT_SERVICE_ITEM

    item_group = (
        "Services"
        if frappe.db.exists("Item Group", "Services")
        else (frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups")
    )
    uom = "Nos" if frappe.db.exists("UOM", "Nos") else (frappe.db.get_all("UOM", pluck="name", limit=1) or ["Unit"])[0]
    doc = frappe.get_doc(
        {
            "doctype": "Item",
            "item_code": DEFAULT_SERVICE_ITEM,
            "item_name": "Payroll & Statutory Compliance Service",
            "item_group": item_group,
            "stock_uom": uom,
            "is_stock_item": 0,
            "is_sales_item": 1,
            "is_purchase_item": 0,
            "description": "Payroll & Statutory Compliance Consultancy Service (PF / ESIC / Filing)",
        }
    )
    doc.insert(ignore_permissions=True)
    return doc.name


def _find_tax_accounts(company: str, tax_mode: str) -> list[tuple[str, str, float]]:
    """Try locating standard Output GST accounts for ERPNext Quotation taxes."""
    if tax_mode == "No Tax":
        return []
    tax_accounts = frappe.get_all(
        "Account",
        filters={"company": company, "account_type": "Tax", "is_group": 0},
        fields=["name", "account_name"],
        limit=50,
    )
    if not tax_accounts:
        return []

    def pick(keyword: str):
        for a in tax_accounts:
            if keyword in (a.account_name or "").lower() and "output" in (a.account_name or "").lower():
                return a.name
        for a in tax_accounts:
            if keyword in (a.account_name or "").lower():
                return a.name
        return None

    if tax_mode == "IGST":
        igst = pick("igst") or pick("gst")
        return [(igst, "Output IGST", 1.0)] if igst else []

    cgst = pick("cgst")
    sgst = pick("sgst")
    if cgst and sgst:
        return [(cgst, "Output CGST", 0.5), (sgst, "Output SGST", 0.5)]
    fallback = pick("gst") or tax_accounts[0].name
    return [(fallback, "Output GST", 1.0)] if fallback else []


def _format_quotation_doc(q) -> dict:
    """Build normalized payload suitable for both table rows and A4 Print Preview."""
    company_info = (
        frappe.db.get_value("Company", q.company, ["company_name", "tax_id", "default_currency", "email", "phone_no"], as_dict=True)
        or {"company_name": q.company}
    )
    cust_info = (
        frappe.db.get_value("Customer", q.party_name, ["customer_name", "tax_id", "mobile_no", "email_id"], as_dict=True)
        if q.quotation_to == "Customer" and q.party_name
        else {}
    ) or {}

    items = [
        {
            "idx": it.idx,
            "item_code": it.item_code,
            "item_name": it.item_name,
            "description": it.description or it.item_name,
            "qty": flt(it.qty),
            "rate": flt(it.rate),
            "amount": flt(it.amount),
            "uom": it.uom or "Nos",
        }
        for it in (q.items or [])
    ]
    taxes = [
        {
            "description": t.description,
            "rate": flt(t.rate),
            "tax_amount": flt(t.tax_amount),
        }
        for t in (q.taxes or [])
    ]

    net_total = flt(q.net_total or q.total)
    total_taxes = flt(q.total_taxes_and_charges)
    grand_total = flt(q.grand_total or net_total + total_taxes)
    currency = q.currency or company_info.get("default_currency") or "INR"
    in_words = q.in_words or ""
    if not in_words:
        try:
            in_words = money_in_words(grand_total, currency)
        except Exception:
            in_words = ""

    return {
        "name": q.name,
        "title": q.title or q.customer_name or q.party_name,
        "company": q.company,
        "company_name": company_info.get("company_name") or q.company,
        "company_tax_id": company_info.get("tax_id") or "",
        "company_email": company_info.get("email") or "",
        "company_phone": company_info.get("phone_no") or "",
        "quotation_to": q.quotation_to,
        "party_name": q.party_name,
        "customer_name": q.customer_name or cust_info.get("customer_name") or q.party_name,
        "customer_tax_id": cust_info.get("tax_id") or "",
        "customer_mobile": cust_info.get("mobile_no") or "",
        "customer_email": cust_info.get("email_id") or "",
        "transaction_date": str(q.transaction_date or ""),
        "valid_till": str(q.valid_till or ""),
        "status": q.status or ("Draft" if q.docstatus == 0 else "Open"),
        "docstatus": cint(q.docstatus),
        "currency": currency,
        "items": items,
        "taxes": taxes,
        "net_total": net_total,
        "total_taxes_and_charges": total_taxes,
        "grand_total": grand_total,
        "in_words": in_words,
        "terms": q.terms or "",
        "remarks": q.get("order_type") or "",
        "print_url": f"/printview?doctype=Quotation&name={q.name}&format=Compliance%20Quotation&trigger_print=0",
    }


@frappe.whitelist()
def get_quotation_bootstrap() -> dict:
    has_quotation = bool(frappe.db.exists("DocType", "Quotation"))
    companies = frappe.get_all("Company", fields=["name", "company_name", "tax_id", "default_currency"], limit=50)
    customers = frappe.get_all(
        "Customer",
        filters={"disabled": 0},
        fields=["name", "customer_name", "tax_id", "mobile_no", "email_id"],
        order_by="customer_name asc",
        limit=500,
    )
    accessible = get_accessible_establishments()
    ef = {}
    if accessible is not None:
        ef["name"] = ["in", accessible] if accessible else ["in", ["__NONE__"]]
    establishments = frappe.get_all(
        "Compliance Establishment",
        filters=ef,
        fields=["name", "establishment_name", "customer", "active_member_count", "assigned_processor"],
        order_by="establishment_name asc",
        limit=500,
    )
    items = []
    if frappe.db.exists("DocType", "Item"):
        items = frappe.get_all(
            "Item",
            filters={"disabled": 0, "is_sales_item": 1},
            fields=["name", "item_name", "description", "stock_uom"],
            order_by="item_name asc",
            limit=100,
        )
    return {
        "erpnext_available": has_quotation,
        "companies": companies,
        "customers": customers,
        "establishments": establishments,
        "items": items,
        "default_terms": DEFAULT_TERMS,
    }


@frappe.whitelist()
def get_quotations() -> list[dict]:
    if not frappe.db.exists("DocType", "Quotation"):
        return []
    names = frappe.get_all(
        "Quotation",
        pluck="name",
        order_by="modified desc",
        limit=100,
    )
    result = []
    for name in names:
        try:
            q = frappe.get_doc("Quotation", name)
            if frappe.has_permission("Quotation", "read", q):
                result.append(_format_quotation_doc(q))
        except Exception:
            continue
    return result


@frappe.whitelist()
def get_quotation_detail(name: str) -> dict:
    q = frappe.get_doc("Quotation", name)
    if not frappe.has_permission("Quotation", "read", q):
        frappe.throw(_("You do not have permission to read Quotation {0}.").format(name), frappe.PermissionError)
    return _format_quotation_doc(q)


@frappe.whitelist()
def create_quotation(payload: dict | str) -> dict:
    if not frappe.db.exists("DocType", "Quotation"):
        frappe.throw(_("ERPNext Quotation DocType is not installed on this site."))

    data = _as_dict(payload)
    party_name = (data.get("party_name") or "").strip()
    if not party_name or not frappe.db.exists("Customer", party_name):
        frappe.throw(_("Please select a valid ERPNext Customer."))

    company = (
        data.get("company")
        or frappe.defaults.get_user_default("Company")
        or frappe.db.get_value("Company", {}, "name")
    )
    if not company:
        frappe.throw(_("No Company found. Please select a Company."))

    raw_items = data.get("items") or []
    if not raw_items:
        frappe.throw(_("Add at least one service line item to the Quotation."))

    fallback_item = _ensure_service_item()
    txn_date = data.get("transaction_date") or nowdate()
    valid_till = data.get("valid_till") or add_days(txn_date, 30)

    q = frappe.get_doc(
        {
            "doctype": "Quotation",
            "quotation_to": "Customer",
            "party_name": party_name,
            "company": company,
            "transaction_date": txn_date,
            "valid_till": valid_till,
            "order_type": "Sales",
            "terms": data.get("terms") or DEFAULT_TERMS,
        }
    )

    for row in raw_items:
        desc = (row.get("description") or row.get("item_name") or "").strip()
        if not desc:
            continue
        item_code = (row.get("item_code") or "").strip()
        if not item_code or not frappe.db.exists("Item", item_code):
            item_code = fallback_item
        qty = flt(row.get("qty")) or 1.0
        rate = flt(row.get("rate"))
        sac = (row.get("sac_code") or "").strip()
        full_desc = f"{desc} (SAC: {sac})" if sac and f"SAC:" not in desc else desc
        q.append(
            "items",
            {
                "item_code": item_code,
                "item_name": (row.get("item_name") or desc)[:140],
                "description": full_desc,
                "qty": qty,
                "rate": rate,
            },
        )

    if not q.items:
        frappe.throw(_("Please enter valid service line item details."))

    tax_mode = data.get("tax_mode") or "CGST + SGST"
    gst_rate = flt(data.get("gst_rate_pct"))
    if gst_rate > 0 and tax_mode != "No Tax":
        tax_accounts = _find_tax_accounts(company, tax_mode)
        for acc, label, factor in tax_accounts:
            q.append(
                "taxes",
                {
                    "charge_type": "On Net Total",
                    "account_head": acc,
                    "description": f"{label} @ {round(gst_rate * factor, 2)}%",
                    "rate": round(gst_rate * factor, 4),
                },
            )

    q.set_missing_values()
    q.calculate_taxes_and_totals()
    q.insert(ignore_permissions=False)

    if cint(data.get("submit_now")):
        q.submit()

    return _format_quotation_doc(q)


@frappe.whitelist()
def submit_quotation(name: str) -> dict:
    assert_manager()
    q = frappe.get_doc("Quotation", name)
    if q.docstatus == 0:
        q.submit()
    return _format_quotation_doc(q)
