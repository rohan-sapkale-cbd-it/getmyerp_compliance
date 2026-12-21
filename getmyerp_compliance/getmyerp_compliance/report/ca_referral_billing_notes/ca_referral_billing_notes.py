import frappe
from frappe import _

from getmyerp_compliance.getmyerp_compliance.permissions import get_accessible_establishments


def execute(filters=None):
    filters = filters or {}
    columns = [
        {"label": _("Establishment"), "fieldname": "name", "fieldtype": "Link", "options": "Compliance Establishment", "width": 150},
        {"label": _("Establishment Name"), "fieldname": "establishment_name", "fieldtype": "Data", "width": 190},
        {"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 160},
        {"label": _("Category"), "fieldname": "client_category", "fieldtype": "Data", "width": 110},
        {"label": _("Referred By (CA)"), "fieldname": "referred_by", "fieldtype": "Data", "width": 160},
        {"label": _("Legal Bill To"), "fieldname": "invoice_bill_to", "fieldtype": "Data", "width": 110},
        {"label": _("Invoice Send Via"), "fieldname": "invoice_send_via", "fieldtype": "Data", "width": 130},
        {"label": _("Commission Model"), "fieldname": "ca_commission_model", "fieldtype": "Data", "width": 125},
        {"label": _("Rate / Note"), "fieldname": "ca_commission_rate_note", "fieldtype": "Data", "width": 120},
        {"label": _("Commission Status (CRM Only)"), "fieldname": "ca_commission_status", "fieldtype": "Data", "width": 150},
    ]

    accessible = get_accessible_establishments()
    if accessible is not None and not accessible:
        return columns, []

    ef = {}
    if accessible is not None:
        ef["name"] = ["in", accessible]
    if filters.get("client_category"):
        ef["client_category"] = filters["client_category"]
    if filters.get("invoice_bill_to"):
        ef["invoice_bill_to"] = filters["invoice_bill_to"]

    data = frappe.get_all(
        "Compliance Establishment",
        filters=ef,
        fields=[
            "name",
            "establishment_name",
            "customer",
            "client_category",
            "referred_by",
            "invoice_bill_to",
            "invoice_send_via",
            "ca_commission_model",
            "ca_commission_rate_note",
            "ca_commission_status",
        ],
        order_by="establishment_name asc",
    )
    message = _("CRM metadata only — zero accounting postings in Phase 1. Authoritative agreements and Tally integration arrive in Phase 3.")
    return columns, data, message
