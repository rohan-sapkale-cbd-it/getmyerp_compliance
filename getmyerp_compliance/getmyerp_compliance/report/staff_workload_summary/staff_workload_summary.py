import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import get_accessible_establishments


def execute(filters=None):
    filters = filters or {}
    columns = [
        {"label": _("Staff Member"), "fieldname": "assigned_to", "fieldtype": "Link", "options": "User", "width": 200},
        {"label": _("Assigned"), "fieldname": "assigned", "fieldtype": "Int", "width": 95},
        {"label": _("Completed"), "fieldname": "completed", "fieldtype": "Int", "width": 95},
        {"label": _("Pending"), "fieldname": "pending", "fieldtype": "Int", "width": 95},
        {"label": _("Blocked"), "fieldname": "blocked", "fieldtype": "Int", "width": 90},
        {"label": _("Overdue"), "fieldname": "overdue", "fieldtype": "Int", "width": 90},
        {"label": _("Avg Aging (Days)"), "fieldname": "avg_aging", "fieldtype": "Float", "precision": 1, "width": 130},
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

    rows = frappe.get_all(
        "CRM Monthly Tracker",
        filters=tf,
        fields=["assigned_to", "status", "is_open", "next_follow_up_date", "status_updated_on", "creation"],
    )

    today = getdate(nowdate())
    buckets = {}
    for r in rows:
        u = r.assigned_to or "Unassigned"
        b = buckets.setdefault(
            u,
            {"assigned_to": u, "assigned": 0, "completed": 0, "pending": 0, "blocked": 0, "overdue": 0, "_aging_sum": 0, "_aging_n": 0},
        )
        b["assigned"] += 1
        if r.status == "Receipt Collected":
            b["completed"] += 1
        else:
            b["pending"] += 1
            if r.status == "Blocked":
                b["blocked"] += 1
            if r.next_follow_up_date and getdate(r.next_follow_up_date) < today:
                b["overdue"] += 1
            anchor = getdate(r.status_updated_on or r.creation)
            b["_aging_sum"] += max(0, date_diff(today, anchor))
            b["_aging_n"] += 1

    data = []
    for b in sorted(buckets.values(), key=lambda x: -x["pending"]):
        avg_aging = round(b["_aging_sum"] / b["_aging_n"], 1) if b["_aging_n"] else 0.0
        data.append({k: v for k, v in b.items() if not k.startswith("_")} | {"avg_aging": avg_aging})
    return columns, data
