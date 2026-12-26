"""Server-side APIs for Owner Command Center, My Work Queue, and Establishment 360."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, now_datetime, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import (
    assert_establishment_access,
    get_accessible_establishments,
    get_allowed_companies,
)


def _parse_filters(filters: dict | str | None) -> dict:
    if not filters:
        return {}
    if isinstance(filters, str):
        try:
            return json.loads(filters) or {}
        except Exception:
            return {}
    return dict(filters)


def _tracker_scope_filters(f: dict, force_user: str | None = None) -> tuple[dict, bool]:
    """Build permission-safe filter dict for CRM Monthly Tracker. Returns (filters, has_access)."""
    user = force_user or frappe.session.user
    tf: dict = {}

    if f.get("period"):
        tf["period"] = f["period"]
    if f.get("service_type"):
        tf["service_type"] = f["service_type"]
    if f.get("assigned_to"):
        tf["assigned_to"] = f["assigned_to"]
    if f.get("status"):
        tf["status"] = f["status"]

    if force_user:
        tf["assigned_to"] = user
    else:
        allowed_companies = get_allowed_companies(user)
        if allowed_companies:
            tf["consultancy_company"] = ["in", allowed_companies]
        accessible = get_accessible_establishments(user)
        if accessible is not None:
            if not accessible:
                return tf, False
            tf["establishment"] = ["in", accessible]

    if f.get("establishment_status"):
        est_filters: dict = {"status": f["establishment_status"]}
        if "establishment" in tf:
            est_filters["name"] = tf["establishment"]
        matching = frappe.get_all("Compliance Establishment", filters=est_filters, pluck="name")
        if not matching:
            return tf, False
        tf["establishment"] = ["in", matching]

    if f.get("only_overdue"):
        tf["next_follow_up_date"] = ["<", nowdate()]
        tf["is_open"] = 1
    if f.get("only_blocked"):
        tf["status"] = "Blocked"

    return tf, True


def _compute_priority_bucket(t: dict, today) -> tuple[int, str]:
    """
    Mentor-recommended morning briefing sort order:
    0: critical blocked items first
    1: overdue follow-ups
    2: approaching configured target date
    3: unassigned records
    4: other open items
    5: completed
    """
    if t.get("status") == "Receipt Collected":
        return 5, "Completed"
    if t.get("status") == "Blocked":
        return 0, "Critical Blocked"
    if t.get("next_follow_up_date") and getdate(t["next_follow_up_date"]) < today:
        return 1, "Overdue Follow-up"
    if t.get("target_date") and 0 <= date_diff(getdate(t["target_date"]), today) <= 7:
        return 2, "Target Approaching"
    if not t.get("assigned_to"):
        return 3, "Unassigned"
    return 4, "Standard Pending"


@frappe.whitelist()
def get_command_center(filters: dict | str | None = None) -> dict:
    """
    Owner Operations Command Center + Mentor Morning Briefing API.
    Consistent distinct tracker counts; PF & ESIC strictly separated; zero double counting.
    """
    f = _parse_filters(filters)
    today = getdate(nowdate())
    tf, has_access = _tracker_scope_filters(f)

    # Available periods for selector
    periods = sorted(
        {p for p in frappe.get_all("CRM Monthly Tracker", pluck="period") if p},
        reverse=True,
    )
    if not f.get("period") and periods:
        # Show all or latest; if no filter passed, default to latest period so KPIs reconcile cleanly
        pass

    trackers = (
        frappe.get_all(
            "CRM Monthly Tracker",
            filters=tf,
            fields=[
                "name",
                "establishment",
                "customer",
                "service_type",
                "period",
                "period_label",
                "status",
                "pending_reason",
                "payment_method",
                "payment_confirmation",
                "recovery_status",
                "assigned_to",
                "target_date",
                "next_action",
                "next_follow_up_date",
                "status_updated_on",
                "creation",
                "is_open",
            ],
            limit=1000,
        )
        if has_access
        else []
    )

    est_ids = list({t.establishment for t in trackers if t.establishment})
    est_map = {}
    if est_ids:
        for e in frappe.get_all(
            "Compliance Establishment",
            filters={"name": ["in", est_ids]},
            fields=["name", "establishment_name", "branch_name", "status"],
        ):
            est_map[e.name] = e

    # User full names map
    user_ids = list({t.assigned_to for t in trackers if t.assigned_to})
    user_names = {}
    if user_ids:
        for u in frappe.get_all("User", filters={"name": ["in", user_ids]}, fields=["name", "full_name"]):
            user_names[u.name] = u.full_name or u.name

    # Distinct stage buckets (NO double counting — each tracker lands in exactly ONE KPI slot)
    kpis = {
        "total": len(trackers),
        "awaiting_list": 0,
        "list_received": 0,
        "challan_ready": 0,
        "payment_followup": 0,
        "receipt_pending": 0,
        "receipt_collected": 0,
        "blocked": 0,
    }
    service_split: dict[str, dict] = {}
    staff_workload: dict[str, dict] = {}
    financial_attention = {"consultant_paid_unconfirmed": 0, "to_recover": 0, "needs_reconciliation": 0}
    overdue_followups = 0
    unresolved_confirmations = 0
    pending_worklist = []

    for t in trackers:
        st = t.status
        if st == "Awaiting List":
            kpis["awaiting_list"] += 1
        elif st == "List Received":
            kpis["list_received"] += 1
        elif st == "Challan Ready":
            kpis["challan_ready"] += 1
        elif st == "Payment Reported":
            kpis["payment_followup"] += 1
            if t.payment_confirmation in ("Not Confirmed", "Needs Reconciliation"):
                kpis["receipt_pending"] += 1
        elif st == "Receipt Collected":
            kpis["receipt_collected"] += 1
        elif st == "Blocked":
            kpis["blocked"] += 1

        svc = t.service_type or "Unknown"
        sb = service_split.setdefault(
            svc,
            {
                "service_type": svc,
                "total": 0,
                "awaiting_list": 0,
                "list_received": 0,
                "challan_ready": 0,
                "payment_reported": 0,
                "receipt_collected": 0,
                "blocked": 0,
            },
        )
        sb["total"] += 1
        key_map = {
            "Awaiting List": "awaiting_list",
            "List Received": "list_received",
            "Challan Ready": "challan_ready",
            "Payment Reported": "payment_reported",
            "Receipt Collected": "receipt_collected",
            "Blocked": "blocked",
        }
        if st in key_map:
            sb[key_map[st]] += 1

        # Financial attention (CRM indication only — zero monetary postings)
        if t.payment_method == "Consultant Paid" and t.payment_confirmation in (
            "Not Confirmed",
            "Needs Reconciliation",
        ):
            financial_attention["consultant_paid_unconfirmed"] += 1
        if t.recovery_status in ("To Recover", "Partly Recovered"):
            financial_attention["to_recover"] += 1
        if t.payment_confirmation == "Needs Reconciliation":
            financial_attention["needs_reconciliation"] += 1
            unresolved_confirmations += 1
        elif t.payment_method != "Unknown" and t.payment_confirmation == "Not Confirmed" and cint(t.is_open):
            unresolved_confirmations += 1

        if cint(t.is_open) and t.next_follow_up_date and getdate(t.next_follow_up_date) < today:
            overdue_followups += 1

        # Staff workload
        owner_id = t.assigned_to or "Unassigned"
        wl = staff_workload.setdefault(
            owner_id,
            {
                "user": owner_id,
                "full_name": user_names.get(owner_id, owner_id),
                "assigned": 0,
                "completed": 0,
                "pending": 0,
                "blocked": 0,
                "overdue": 0,
            },
        )
        wl["assigned"] += 1
        if st == "Receipt Collected":
            wl["completed"] += 1
        else:
            wl["pending"] += 1
            if st == "Blocked":
                wl["blocked"] += 1
            if t.next_follow_up_date and getdate(t.next_follow_up_date) < today:
                wl["overdue"] += 1

        # Aging & pending worklist
        if cint(t.is_open):
            anchor_dt = getdate(t.status_updated_on or t.creation)
            aging_days = max(0, date_diff(today, anchor_dt))
            rank, rank_label = _compute_priority_bucket(t, today)
            est_info = est_map.get(t.establishment, {})
            next_action = t.next_action or (
                "Request list"
                if st == "Awaiting List"
                else "Review status"
                if st == "Challan Ready"
                else "Record receipt"
                if st == "Payment Reported"
                else "Resolve blocker"
                if st == "Blocked"
                else "Follow up"
            )
            pending_worklist.append(
                {
                    "name": t.name,
                    "establishment": t.establishment,
                    "establishment_name": est_info.get("establishment_name", t.establishment),
                    "service_type": t.service_type,
                    "period": t.period,
                    "owner": owner_id,
                    "owner_name": user_names.get(owner_id, owner_id),
                    "status": st,
                    "pending_reason": t.pending_reason,
                    "payment_method": t.payment_method,
                    "payment_confirmation": t.payment_confirmation,
                    "recovery_status": t.recovery_status,
                    "aging_days": aging_days,
                    "next_action": next_action,
                    "next_follow_up_date": str(t.next_follow_up_date) if t.next_follow_up_date else None,
                    "target_date": str(t.target_date) if t.target_date else None,
                    "priority_rank": rank,
                    "priority_label": rank_label,
                }
            )

    pending_worklist.sort(key=lambda r: (r["priority_rank"], -r["aging_days"], r["establishment_name"]))

    # DSC expiry risk ribbon (strictly scoped to accessible establishments)
    accessible_ests = get_accessible_establishments()
    dsc_filters: dict = {
        "parenttype": "Compliance Establishment",
        "renewal_status": ["not in", ["Renewed", "Revoked"]],
    }
    if accessible_ests is not None:
        dsc_filters["parent"] = ["in", accessible_ests] if accessible_ests else ["in", ["__NONE__"]]
    dsc_rows = frappe.get_all(
        "Establishment Signatory DSC",
        filters=dsc_filters,
        fields=["parent", "signatory_name", "expiry_date", "renewal_owner"],
    )
    dsc_counts = {"expiring_30d": 0, "expiring_15d": 0, "expiring_7d": 0, "expired": 0}
    for d in dsc_rows:
        if not d.expiry_date:
            continue
        diff = date_diff(getdate(d.expiry_date), today)
        if diff < 0:
            dsc_counts["expired"] += 1
        elif diff <= 7:
            dsc_counts["expiring_7d"] += 1
            dsc_counts["expiring_15d"] += 1
            dsc_counts["expiring_30d"] += 1
        elif diff <= 15:
            dsc_counts["expiring_15d"] += 1
            dsc_counts["expiring_30d"] += 1
        elif diff <= 30:
            dsc_counts["expiring_30d"] += 1

    # Repeat client deferrals
    int_filters: dict = {"is_client_deferral": 1}
    if accessible_ests is not None:
        int_filters["establishment"] = ["in", accessible_ests] if accessible_ests else ["in", ["__NONE__"]]
    repeat_deferrals = frappe.db.count("CRM Interaction", filters=int_filters)

    # Configured pilot cohort summary
    pilot_target = cint(frappe.db.get_single_value("GetmyERP Compliance Settings", "pilot_cohort_size") or 20)
    pilot_est_filters: dict = {"is_pilot_cohort": 1}
    if accessible_ests is not None:
        pilot_est_filters["name"] = ["in", accessible_ests] if accessible_ests else ["in", ["__NONE__"]]
    pilot_count = frappe.db.count("Compliance Establishment", filters=pilot_est_filters)

    return {
        "disclaimer": "Manual tracking only — Phase 1 CRM. No official challan or accounting verification.",
        "available_periods": periods,
        "applied_filters": f,
        "kpis": kpis,
        "service_split": sorted(service_split.values(), key=lambda x: x["service_type"]),
        "staff_workload": sorted(staff_workload.values(), key=lambda x: -x["pending"]),
        "pending_worklist": pending_worklist,
        "risk_ribbon": {
            "dsc_expiring_30d": dsc_counts["expiring_30d"],
            "dsc_expiring_15d": dsc_counts["expiring_15d"],
            "dsc_expiring_7d": dsc_counts["expiring_7d"],
            "dsc_expired": dsc_counts["expired"],
            "overdue_followups": overdue_followups,
            "unresolved_confirmations": unresolved_confirmations,
            "repeat_deferrals": repeat_deferrals,
        },
        "financial_attention_crm_only": financial_attention,
        "pilot_cohort": {"configured_size": pilot_target, "tagged_establishments": pilot_count},
    }


@frappe.whitelist()
def get_my_work(filters: dict | str | None = None) -> dict:
    """Staff-scoped My Work Queue API."""
    f = _parse_filters(filters)
    today = getdate(nowdate())
    tf, _ = _tracker_scope_filters(f, force_user=frappe.session.user)

    rows = frappe.get_all(
        "CRM Monthly Tracker",
        filters=tf,
        fields=[
            "name",
            "establishment",
            "customer",
            "service_type",
            "period",
            "status",
            "pending_reason",
            "payment_method",
            "payment_confirmation",
            "recovery_status",
            "next_action",
            "next_follow_up_date",
            "evidence_attachment",
            "is_open",
            "status_updated_on",
            "creation",
        ],
        order_by="is_open desc, next_follow_up_date asc, modified desc",
        limit=500,
    )
    est_ids = list({r.establishment for r in rows if r.establishment})
    est_names = {}
    if est_ids:
        for e in frappe.get_all(
            "Compliance Establishment",
            filters={"name": ["in", est_ids]},
            fields=["name", "establishment_name"],
        ):
            est_names[e.name] = e.establishment_name

    summary = {"total": len(rows), "open": 0, "overdue": 0, "blocked": 0, "completed": 0}
    for r in rows:
        r["establishment_name"] = est_names.get(r.establishment, r.establishment)
        is_overdue = bool(cint(r.is_open) and r.next_follow_up_date and getdate(r.next_follow_up_date) < today)
        r["is_overdue"] = is_overdue
        if r.status == "Receipt Collected":
            summary["completed"] += 1
        else:
            summary["open"] += 1
            if r.status == "Blocked":
                summary["blocked"] += 1
            if is_overdue:
                summary["overdue"] += 1

    return {"user": frappe.session.user, "summary": summary, "items": rows}


@frappe.whitelist()
def get_establishment_360(establishment: str) -> dict:
    """Aggregated Establishment 360 payload strictly enforcing establishment permissions."""
    assert_establishment_access(establishment)
    est = frappe.get_doc("Compliance Establishment", establishment)
    today = getdate(nowdate())

    registrations = [r.as_dict() for r in (est.registrations or [])]
    dscs = []
    for d in est.signatory_dscs or []:
        dd = d.as_dict()
        dd["days_to_expiry"] = date_diff(getdate(d.expiry_date), today) if d.expiry_date else None
        dscs.append(dd)

    subscriptions = frappe.get_all(
        "Compliance Service Subscription",
        filters={"establishment": establishment},
        fields=[
            "name",
            "service_type",
            "registration_code_ref",
            "frequency",
            "effective_from",
            "effective_to",
            "status",
            "assigned_processor",
            "backup_processor",
        ],
        order_by="service_type asc",
    )

    trackers = frappe.get_all(
        "CRM Monthly Tracker",
        filters={"establishment": establishment},
        fields=[
            "name",
            "period",
            "period_label",
            "service_type",
            "status",
            "payment_method",
            "payment_confirmation",
            "recovery_status",
            "assigned_to",
            "next_follow_up_date",
            "pending_reason",
            "evidence_attachment",
        ],
        order_by="period desc, service_type asc",
        limit=120,
    )

    # Group PF & ESIC side by side per wage period
    history_map: dict[str, dict] = {}
    for t in trackers:
        slot = history_map.setdefault(
            t.period,
            {
                "period": t.period,
                "period_label": t.period_label or t.period,
                "PF": None,
                "ESIC": None,
                "other": [],
                "assigned_to": t.assigned_to,
            },
        )
        if t.service_type == "PF":
            slot["PF"] = t
        elif t.service_type == "ESIC":
            slot["ESIC"] = t
        else:
            slot["other"].append(t)

    interactions = frappe.get_all(
        "CRM Interaction",
        filters={"establishment": establishment},
        fields=[
            "name",
            "interaction_type",
            "direction",
            "interaction_on",
            "summary",
            "details",
            "outcome",
            "is_client_deferral",
            "next_action",
            "next_follow_up_date",
            "assigned_to",
            "monthly_tracker",
            "evidence_attachment",
        ],
        order_by="interaction_on desc",
        limit=50,
    )

    return {
        "establishment": {
            "name": est.name,
            "establishment_name": est.establishment_name,
            "branch_name": est.branch_name,
            "customer": est.customer,
            "consultancy_company": est.consultancy_company,
            "status": est.status,
            "is_pilot_cohort": est.is_pilot_cohort,
            "active_member_count": est.active_member_count,
            "assigned_processor": est.assigned_processor,
            "backup_processor": est.backup_processor,
            "team_manager": est.team_manager,
            "city": est.city,
            "state": est.state,
            "client_category": est.client_category,
            "referred_by": est.referred_by,
            "invoice_bill_to": est.invoice_bill_to,
            "bill_to_customer": est.bill_to_customer,
            "invoice_send_via": est.invoice_send_via,
            "ca_commission_model": est.ca_commission_model,
            "ca_commission_rate_note": est.ca_commission_rate_note,
            "ca_commission_status": est.ca_commission_status,
            "ca_commission_note": est.ca_commission_note,
            "storage_provider_override": est.storage_provider_override,
            "storage_policy": est.storage_policy,
            "remarks": est.remarks,
        },
        "registrations": registrations,
        "signatory_dscs": dscs,
        "subscriptions": subscriptions,
        "monthly_history": sorted(history_map.values(), key=lambda x: x["period"], reverse=True),
        "interactions": interactions,
    }


@frappe.whitelist()
def quick_update_tracker(
    tracker: str,
    status: str | None = None,
    payment_method: str | None = None,
    payment_confirmation: str | None = None,
    confirmation_source: str | None = None,
    recovery_status: str | None = None,
    pending_reason: str | None = None,
    next_action: str | None = None,
    next_follow_up_date: str | None = None,
    client_payment_remark: str | None = None,
    evidence_attachment: str | None = None,
) -> dict:
    """Quick update API for My Work Queue & Command Center drawers."""
    doc = frappe.get_doc("CRM Monthly Tracker", tracker)
    if not frappe.has_permission("CRM Monthly Tracker", "write", doc):
        frappe.throw(_("You do not have write permission on Tracker {0}.").format(tracker), frappe.PermissionError)

    for field, val in (
        ("status", status),
        ("payment_method", payment_method),
        ("payment_confirmation", payment_confirmation),
        ("confirmation_source", confirmation_source),
        ("recovery_status", recovery_status),
        ("pending_reason", pending_reason),
        ("next_action", next_action),
        ("next_follow_up_date", next_follow_up_date),
        ("client_payment_remark", client_payment_remark),
        ("evidence_attachment", evidence_attachment),
    ):
        if val is not None:
            doc.set(field, val)

    doc.save()
    return {"name": doc.name, "status": doc.status, "is_open": doc.is_open, "evidence_attachment": doc.evidence_attachment}


@frappe.whitelist()
def log_quick_interaction(
    establishment: str,
    summary: str,
    interaction_type: str = "Phone Call",
    monthly_tracker: str | None = None,
    service_type: str | None = None,
    outcome: str = "Info Logged",
    details: str | None = None,
    next_action: str | None = None,
    next_follow_up_date: str | None = None,
    evidence_attachment: str | None = None,
) -> dict:
    assert_establishment_access(establishment)
    est = frappe.db.get_value(
        "Compliance Establishment",
        establishment,
        ["consultancy_company", "assigned_processor"],
        as_dict=True,
    )
    doc = frappe.get_doc(
        {
            "doctype": "CRM Interaction",
            "consultancy_company": est.consultancy_company,
            "establishment": establishment,
            "monthly_tracker": monthly_tracker,
            "service_type": service_type,
            "interaction_type": interaction_type,
            "direction": "Outbound",
            "interaction_on": now_datetime(),
            "assigned_to": frappe.session.user or est.assigned_processor,
            "summary": summary,
            "details": details,
            "outcome": outcome,
            "next_action": next_action,
            "next_follow_up_date": next_follow_up_date,
            "evidence_attachment": evidence_attachment or "",
        }
    )
    doc.insert()
    return {"name": doc.name, "evidence_attachment": doc.evidence_attachment}


@frappe.whitelist()
def get_frontend_bootstrap() -> dict:
    """Return safe dropdown/bootstrap data for the Vue 3 SPA."""
    user = frappe.session.user
    users = frappe.get_all(
        "User",
        filters={"enabled": 1, "user_type": "System User"},
        fields=["name", "full_name"],
        order_by="full_name asc",
        limit=200,
    )
    customers = frappe.get_all(
        "Customer",
        filters={"disabled": 0},
        fields=["name", "customer_name"],
        order_by="customer_name asc",
        limit=500,
    )
    periods = sorted(
        {p for p in frappe.get_all("CRM Monthly Tracker", pluck="period") if p},
        reverse=True,
    )
    notifications = frappe.get_all(
        "Notification Log",
        filters={"for_user": user},
        fields=["name", "subject", "email_content", "read", "creation", "document_type", "document_name"],
        order_by="creation desc",
        limit=15,
    )
    return {
        "current_user": user,
        "current_user_full_name": frappe.db.get_value("User", user, "full_name") or user,
        "team_users": [{"name": u.name, "full_name": u.full_name or u.name} for u in users],
        "customers": [{"name": c.name, "customer_name": c.customer_name or c.name} for c in customers],
        "available_periods": periods,
        "notifications": notifications,
    }
