"""Whitelisted APIs for creating, listing, submitting, and printing Invoices.

Under the hood this reuses ERPNext's core invoice table (``Sales Invoice``)
and ``Item`` DocType without modifying core schemas, while presenting all
operations and print output cleanly as **Invoice**.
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

DEFAULT_TERMS = """1. Payment Terms: Payable on or before the due date stated above via NEFT / RTGS / UPI.
2. Statutory Challans: Government EPFO/ESIC challan amounts are strictly separate from consultancy fees.
3. Reference: Please quote the Invoice Number while making bank transfers.
4. Subject to local jurisdiction. This is a computer-generated invoice."""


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
    """Try locating standard Output GST accounts for invoice taxes."""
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


def _format_invoice_doc(inv) -> dict:
    """Build normalized payload suitable for both table rows and A4 Print Preview."""
    company_info = (
        frappe.db.get_value(
            "Company",
            inv.company,
            ["company_name", "tax_id", "default_currency", "email", "phone_no"],
            as_dict=True,
        )
        or {"company_name": inv.company}
    )
    cust_info = (
        frappe.db.get_value(
            "Customer",
            inv.customer,
            ["customer_name", "tax_id", "mobile_no", "email_id"],
            as_dict=True,
        )
        if inv.customer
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
        for it in (inv.items or [])
    ]
    taxes = [
        {
            "description": t.description,
            "rate": flt(t.rate),
            "tax_amount": flt(t.tax_amount),
        }
        for t in (inv.taxes or [])
    ]

    net_total = flt(inv.net_total or inv.total)
    total_taxes = flt(inv.total_taxes_and_charges)
    grand_total = flt(inv.grand_total or net_total + total_taxes)
    outstanding = flt(inv.outstanding_amount) if inv.docstatus == 1 else grand_total
    paid_amount = max(0.0, grand_total - outstanding) if inv.docstatus == 1 else 0.0
    currency = inv.currency or company_info.get("default_currency") or "INR"
    in_words = inv.in_words or ""
    if not in_words:
        try:
            in_words = money_in_words(grand_total, currency)
        except Exception:
            in_words = ""

    return {
        "name": inv.name,
        "title": inv.title or inv.customer_name or inv.customer,
        "company": inv.company,
        "company_name": company_info.get("company_name") or inv.company,
        "company_tax_id": company_info.get("tax_id") or "",
        "company_email": company_info.get("email") or "",
        "company_phone": company_info.get("phone_no") or "",
        "customer": inv.customer,
        "customer_name": inv.customer_name or cust_info.get("customer_name") or inv.customer,
        "customer_tax_id": cust_info.get("tax_id") or "",
        "customer_mobile": cust_info.get("mobile_no") or "",
        "customer_email": cust_info.get("email_id") or "",
        "posting_date": str(inv.posting_date or ""),
        "due_date": str(inv.due_date or ""),
        "status": inv.status or ("Draft" if inv.docstatus == 0 else "Unpaid"),
        "docstatus": cint(inv.docstatus),
        "currency": currency,
        "items": items,
        "taxes": taxes,
        "net_total": net_total,
        "total_taxes_and_charges": total_taxes,
        "grand_total": grand_total,
        "paid_amount": paid_amount,
        "outstanding_amount": outstanding,
        "in_words": in_words,
        "terms": inv.terms or "",
        "remarks": inv.remarks or "",
        "print_url": f"/printview?doctype=Sales%20Invoice&name={inv.name}&format=Compliance%20Invoice&trigger_print=0",
    }


@frappe.whitelist()
def get_invoice_bootstrap() -> dict:
    has_invoice = bool(frappe.db.exists("DocType", "Sales Invoice"))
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
        "erpnext_available": has_invoice,
        "companies": companies,
        "customers": customers,
        "establishments": establishments,
        "items": items,
        "default_terms": DEFAULT_TERMS,
    }


@frappe.whitelist()
def get_invoices() -> list[dict]:
    if not frappe.db.exists("DocType", "Sales Invoice"):
        return []
    names = frappe.get_all(
        "Sales Invoice",
        pluck="name",
        order_by="modified desc",
        limit=100,
    )
    result = []
    for name in names:
        try:
            inv = frappe.get_doc("Sales Invoice", name)
            if frappe.has_permission("Sales Invoice", "read", inv):
                result.append(_format_invoice_doc(inv))
        except Exception:
            continue
    return result


@frappe.whitelist()
def get_invoice_detail(name: str) -> dict:
    inv = frappe.get_doc("Sales Invoice", name)
    if not frappe.has_permission("Sales Invoice", "read", inv):
        frappe.throw(_("You do not have permission to read Invoice {0}.").format(name), frappe.PermissionError)
    return _format_invoice_doc(inv)


@frappe.whitelist()
def create_invoice(payload: dict | str) -> dict:
    if not frappe.db.exists("DocType", "Sales Invoice"):
        frappe.throw(_("Billing module is not installed on this site."))

    data = _as_dict(payload)
    customer = (data.get("customer") or "").strip()
    if not customer or not frappe.db.exists("Customer", customer):
        frappe.throw(_("Please select a valid Customer."))

    company = (
        data.get("company")
        or frappe.defaults.get_user_default("Company")
        or frappe.db.get_value("Company", {}, "name")
    )
    if not company:
        frappe.throw(_("No Company found. Please select a Company."))

    raw_items = data.get("items") or []
    if not raw_items:
        frappe.throw(_("Add at least one service line item to the Invoice."))

    fallback_item = _ensure_service_item()
    posting_date = data.get("posting_date") or nowdate()
    due_date = data.get("due_date") or add_days(posting_date, 7)

    inv = frappe.get_doc(
        {
            "doctype": "Sales Invoice",
            "customer": customer,
            "company": company,
            "posting_date": posting_date,
            "due_date": due_date,
            "set_posting_time": 1,
            "update_stock": 0,
            "terms": data.get("terms") or DEFAULT_TERMS,
            "remarks": data.get("remarks") or "",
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
        full_desc = f"{desc} (SAC: {sac})" if sac and "SAC:" not in desc else desc
        inv.append(
            "items",
            {
                "item_code": item_code,
                "item_name": (row.get("item_name") or desc)[:140],
                "description": full_desc,
                "qty": qty,
                "rate": rate,
            },
        )

    if not inv.items:
        frappe.throw(_("Please enter valid service line item details."))

    tax_mode = data.get("tax_mode") or "CGST + SGST"
    gst_rate = flt(data.get("gst_rate_pct"))
    if gst_rate > 0 and tax_mode != "No Tax":
        tax_accounts = _find_tax_accounts(company, tax_mode)
        for acc, label, factor in tax_accounts:
            inv.append(
                "taxes",
                {
                    "charge_type": "On Net Total",
                    "account_head": acc,
                    "description": f"{label} @ {round(gst_rate * factor, 2)}%",
                    "rate": round(gst_rate * factor, 4),
                },
            )

    inv.set_missing_values()
    inv.calculate_taxes_and_totals()
    inv.insert(ignore_permissions=False)

    if cint(data.get("submit_now")):
        inv.submit()

    return _format_invoice_doc(inv)


@frappe.whitelist()
def submit_invoice(name: str) -> dict:
    assert_manager()
    inv = frappe.get_doc("Sales Invoice", name)
    if inv.docstatus == 0:
        inv.submit()
    return _format_invoice_doc(inv)
