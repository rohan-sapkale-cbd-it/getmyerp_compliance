import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import get_accessible_establishments


def execute(filters=None):
    filters = filters or {}
    columns = [
        {"label": _("Establishment"), "fieldname": "establishment", "fieldtype": "Link", "options": "Compliance Establishment", "width": 150},
        {"label": _("Establishment Name"), "fieldname": "establishment_name", "fieldtype": "Data", "width": 200},
        {"label": _("Signatory"), "fieldname": "signatory_name", "fieldtype": "Data", "width": 150},
        {"label": _("DSC Holder"), "fieldname": "dsc_holder_name", "fieldtype": "Data", "width": 150},
        {"label": _("Scope"), "fieldname": "service_scope", "fieldtype": "Data", "width": 90},
        {"label": _("Expiry Date"), "fieldname": "expiry_date", "fieldtype": "Date", "width": 110},
        {"label": _("Days Left"), "fieldname": "days_left", "fieldtype": "Int", "width": 90},
        {"label": _("Window"), "fieldname": "window_bucket", "fieldtype": "Data", "width": 110},
        {"label": _("Renewal Owner"), "fieldname": "renewal_owner", "fieldtype": "Link", "options": "User", "width": 160},
        {"label": _("Renewal Status"), "fieldname": "renewal_status", "fieldtype": "Data", "width": 120},
        {"label": _("Alert State"), "fieldname": "alert_state", "fieldtype": "Data", "width": 130},
        {"label": _("Next Follow-up"), "fieldname": "next_follow_up_date", "fieldtype": "Date", "width": 110},
        {"label": _("DSC Row ID"), "fieldname": "dsc_row_name", "fieldtype": "Data", "hidden": 1},
    ]

    accessible = get_accessible_establishments()
    if accessible is not None and not accessible:
        return columns, []

    est_filters = {}
    if accessible is not None:
        est_filters["name"] = ["in", accessible]
    if filters.get("establishment"):
        if accessible is not None and filters["establishment"] not in accessible:
            frappe.throw(_("You do not have permission to access this establishment."), frappe.PermissionError)
        est_filters["name"] = filters["establishment"]

    ests = frappe.get_all(
        "Compliance Establishment",
        filters=est_filters,
        fields=["name", "establishment_name", "assigned_processor"],
    )
    est_map = {e.name: e for e in ests}
    if not est_map:
        return columns, []

    dsc_filters = {"parenttype": "Compliance Establishment", "parent": ["in", list(est_map.keys())]}
    if filters.get("renewal_owner"):
        dsc_filters["renewal_owner"] = filters["renewal_owner"]

    rows = frappe.get_all(
        "Establishment Signatory DSC",
        filters=dsc_filters,
        fields=[
            "name",
            "parent",
            "signatory_name",
            "dsc_holder_name",
            "service_scope",
            "expiry_date",
            "renewal_owner",
            "renewal_status",
            "alert_state",
            "next_follow_up_date",
        ],
        order_by="expiry_date asc",
    )

    today = getdate(nowdate())
    max_window = cint(filters.get("window_days")) if filters.get("window_days") else None
    data = []
    for r in rows:
        days_left = date_diff(getdate(r.expiry_date), today) if r.expiry_date else 9999
        if max_window and days_left > max_window:
            continue
        if days_left < 0:
            bucket = "Expired"
        elif days_left <= 7:
            bucket = "0-7 Days"
        elif days_left <= 15:
            bucket = "8-15 Days"
        elif days_left <= 30:
            bucket = "16-30 Days"
        else:
            bucket = ">30 Days"
        est = est_map[r.parent]
        data.append(
            {
                "establishment": r.parent,
                "establishment_name": est.establishment_name,
                "signatory_name": r.signatory_name,
                "dsc_holder_name": r.dsc_holder_name,
                "service_scope": r.service_scope,
                "expiry_date": r.expiry_date,
                "days_left": days_left if r.expiry_date else None,
                "window_bucket": bucket,
                "renewal_owner": r.renewal_owner or est.assigned_processor,
                "renewal_status": r.renewal_status,
                "alert_state": r.alert_state,
                "next_follow_up_date": r.next_follow_up_date,
                "dsc_row_name": r.name,
            }
        )
    return columns, data
