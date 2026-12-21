import frappe
from frappe import _

from getmyerp_compliance.getmyerp_compliance.permissions import get_accessible_establishments


def execute(filters=None):
    filters = filters or {}
    columns = [
        {"label": _("Period"), "fieldname": "period", "fieldtype": "Data", "width": 95},
        {"label": _("Service"), "fieldname": "service_type", "fieldtype": "Link", "options": "Compliance Service Type", "width": 90},
        {"label": _("Total"), "fieldname": "total", "fieldtype": "Int", "width": 75},
        {"label": _("Awaiting List"), "fieldname": "awaiting_list", "fieldtype": "Int", "width": 105},
        {"label": _("List Received"), "fieldname": "list_received", "fieldtype": "Int", "width": 105},
        {"label": _("Challan Ready"), "fieldname": "challan_ready", "fieldtype": "Int", "width": 105},
        {"label": _("Payment Reported"), "fieldname": "payment_reported", "fieldtype": "Int", "width": 130},
        {"label": _("Receipt Collected"), "fieldname": "receipt_collected", "fieldtype": "Int", "width": 130},
        {"label": _("Blocked"), "fieldname": "blocked", "fieldtype": "Int", "width": 85},
        {"label": _("Self Pay"), "fieldname": "self_pay", "fieldtype": "Int", "width": 85},
        {"label": _("Consultant Paid"), "fieldname": "consultant_paid", "fieldtype": "Int", "width": 120},
        {"label": _("Unconfirmed"), "fieldname": "unconfirmed", "fieldtype": "Int", "width": 105},
    ]

    accessible = get_accessible_establishments()
    if accessible is not None and not accessible:
        return columns, []

    tf = {}
    if accessible is not None:
        tf["establishment"] = ["in", accessible]
    if filters.get("period"):
        tf["period"] = filters["period"]
    if filters.get("service_type"):
        tf["service_type"] = filters["service_type"]
    if filters.get("assigned_to"):
        tf["assigned_to"] = filters["assigned_to"]

    rows = frappe.get_all(
        "CRM Monthly Tracker",
        filters=tf,
        fields=["period", "service_type", "status", "payment_method", "payment_confirmation"],
    )

    buckets = {}
    stage_key = {
        "Awaiting List": "awaiting_list",
        "List Received": "list_received",
        "Challan Ready": "challan_ready",
        "Payment Reported": "payment_reported",
        "Receipt Collected": "receipt_collected",
        "Blocked": "blocked",
    }
    for r in rows:
        key = (r.period, r.service_type)
        b = buckets.setdefault(
            key,
            {
                "period": r.period,
                "service_type": r.service_type,
                "total": 0,
                "awaiting_list": 0,
                "list_received": 0,
                "challan_ready": 0,
                "payment_reported": 0,
                "receipt_collected": 0,
                "blocked": 0,
                "self_pay": 0,
                "consultant_paid": 0,
                "unconfirmed": 0,
            },
        )
        b["total"] += 1
        if r.status in stage_key:
            b[stage_key[r.status]] += 1
        if r.payment_method == "Client Self Pay":
            b["self_pay"] += 1
        elif r.payment_method == "Consultant Paid":
            b["consultant_paid"] += 1
        if r.payment_confirmation in ("Not Confirmed", "Needs Reconciliation"):
            b["unconfirmed"] += 1

    data = sorted(buckets.values(), key=lambda x: (x["period"], x["service_type"]), reverse=True)
    return columns, data
