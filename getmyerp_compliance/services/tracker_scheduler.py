"""Idempotent monthly tracker scheduler and audited bulk reassignment API."""

from __future__ import annotations

import calendar
from datetime import date
import json
import re
import uuid

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import (
    assert_manager,
    get_allowed_companies,
)
from getmyerp_compliance.services.notification_adapter import send_event

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _compute_target_date(period: str, sub: dict, est: dict, svc: dict) -> date | None:
    """
    Resolve target date strictly from configured target day (Subscription > Establishment > Service).
    Never hard-codes the 15th! Returns None if no rule is configured.
    """
    day = (
        cint(sub.get("target_day_of_month"))
        or cint(est.get("configured_target_day"))
        or cint(svc.get("default_target_day"))
    )
    if not day or day < 1 or day > 28:
        return None
    year, month = int(period[:4]), int(period[5:7])
    # Target day refers to the compliance month following the wage period
    if month == 12:
        year, month = year + 1, 1
    else:
        month += 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


def _period_bounds(period: str) -> tuple[date, date]:
    year, month = int(period[:4]), int(period[5:7])
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


@frappe.whitelist()
def generate_monthly_trackers(period: str | None = None, consultancy_company: str | None = None) -> dict:
    """
    Idempotent tracker generator for all active Phase 1 service subscriptions in `period` (YYYY-MM).
    Uses unique `generation_key = {subscription}::{period}` and DuplicateEntryError guard
    so concurrent/repeated runs never create duplicate trackers.
    """
    if frappe.session.user not in ("Administrator", None):
        assert_manager()

    if not period:
        today = getdate(nowdate())
        # Default to previous wage month
        year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        period = f"{year:04d}-{month:02d}"

    period = period.strip()
    if not PERIOD_RE.match(period):
        frappe.throw(_("Period must be in YYYY-MM format (e.g. 2026-11)."))

    p_start, p_end = _period_bounds(period)

    active_services = frappe.get_all(
        "Compliance Service Type",
        filters={"is_phase_1_active": 1},
        fields=["name", "default_target_day"],
    )
    svc_map = {s.name: s for s in active_services}
    if not svc_map:
        return {"period": period, "created": 0, "skipped_existing": 0, "skipped_inactive": 0, "trackers": []}

    sub_filters: dict = {
        "status": "Active",
        "auto_generate_tracker": 1,
        "service_type": ["in", list(svc_map.keys())],
        "effective_from": ["<=", p_end],
    }
    if consultancy_company:
        sub_filters["consultancy_company"] = consultancy_company
    else:
        allowed_companies = get_allowed_companies()
        if allowed_companies:
            sub_filters["consultancy_company"] = ["in", allowed_companies]

    subs = frappe.get_all(
        "Compliance Service Subscription",
        filters=sub_filters,
        fields=[
            "name",
            "consultancy_company",
            "establishment",
            "customer",
            "service_type",
            "frequency",
            "effective_from",
            "effective_to",
            "assigned_processor",
            "backup_processor",
            "target_day_of_month",
        ],
        order_by="name asc",
    )

    created_names: list[str] = []
    skipped_existing = 0
    skipped_inactive = 0

    for sub in subs:
        if sub.effective_to and getdate(sub.effective_to) < p_start:
            skipped_inactive += 1
            continue

        est = frappe.db.get_value(
            "Compliance Establishment",
            sub.establishment,
            ["status", "assigned_processor", "backup_processor", "team_manager", "configured_target_day"],
            as_dict=True,
        )
        if not est or est.status != "Active":
            skipped_inactive += 1
            continue

        gen_key = f"{sub.name}::{period}"
        if frappe.db.exists("CRM Monthly Tracker", {"generation_key": gen_key}):
            skipped_existing += 1
            continue

        assignee = sub.assigned_processor or est.assigned_processor or est.team_manager or "Administrator"
        backup = sub.backup_processor or est.backup_processor
        target_date = _compute_target_date(period, sub, est, svc_map[sub.service_type])

        sp_name = f"gen_trk_{uuid.uuid4().hex[:12]}"
        frappe.db.savepoint(sp_name)
        try:
            doc = frappe.get_doc(
                {
                    "doctype": "CRM Monthly Tracker",
                    "consultancy_company": sub.consultancy_company,
                    "establishment": sub.establishment,
                    "customer": sub.customer,
                    "subscription": sub.name,
                    "service_type": sub.service_type,
                    "period": period,
                    "target_date": target_date,
                    "assigned_to": assignee,
                    "backup_processor": backup,
                    "status": "Awaiting List",
                    "payment_method": "Unknown",
                    "payment_confirmation": "Not Confirmed",
                    "recovery_status": "Not Applicable",
                }
            )
            doc.insert(ignore_permissions=True)
            created_names.append(doc.name)
        except frappe.DuplicateEntryError:
            frappe.db.rollback(save_point=sp_name)
            skipped_existing += 1
        except Exception:
            frappe.db.rollback(save_point=sp_name)
            raise

    return {
        "period": period,
        "created": len(created_names),
        "skipped_existing": skipped_existing,
        "skipped_inactive": skipped_inactive,
        "trackers": created_names,
    }


def scheduled_generate_current_period() -> dict:
    """Scheduler hook wrapper gated by GetmyERP Compliance Settings."""
    enabled = cint(
        frappe.db.get_single_value("GetmyERP Compliance Settings", "enable_auto_tracker_scheduler")
    )
    if not enabled:
        return {"skipped": True, "reason": "Auto tracker scheduler disabled in settings."}
    return generate_monthly_trackers()


@frappe.whitelist()
def reassign_trackers(
    ids: list[str] | str,
    target_user: str,
    reason: str,
    event_type: str = "Bulk Reassignment",
) -> dict:
    """
    Manager-only audited reassignment endpoint.
    Validates every selected record (only OPEN trackers move), updates assigned_to,
    writes immutable CRM Assignment Event records with shared batch_reference,
    and dispatches NotificationAdapter events.
    """
    assert_manager()

    if isinstance(ids, str):
        ids = json.loads(ids)
    ids = [str(x).strip() for x in (ids or []) if str(x).strip()]
    if not ids:
        frappe.throw(_("Select at least one CRM Monthly Tracker to reassign."))

    target_user = (target_user or "").strip()
    if not target_user or not frappe.db.exists("User", {"name": target_user, "enabled": 1}):
        frappe.throw(_("Target User '{0}' does not exist or is disabled.").format(target_user))

    reason = (reason or "").strip()
    if not reason:
        frappe.throw(_("Handover / reassignment reason is required."))

    valid_types = {"Reassignment", "Bulk Reassignment", "Handover on Leave", "Backup Activation"}
    if event_type not in valid_types:
        event_type = "Bulk Reassignment"

    allowed_companies = get_allowed_companies()
    trackers = []
    for tid in ids:
        if not frappe.db.exists("CRM Monthly Tracker", tid):
            frappe.throw(_("Tracker {0} was not found.").format(tid))
        t = frappe.get_doc("CRM Monthly Tracker", tid)
        if allowed_companies and t.consultancy_company not in allowed_companies:
            frappe.throw(_("You do not have permission to reassign Tracker {0}.").format(tid), frappe.PermissionError)
        if not cint(t.is_open) or t.status == "Receipt Collected":
            frappe.throw(
                _("Tracker {0} is already closed (Receipt Collected). Only open items may be reassigned.").format(tid)
            )
        trackers.append(t)

    batch_ref = f"HANDOVER-{uuid.uuid4().hex[:8].upper()}"
    now = now_datetime()
    actor = frappe.session.user or "Administrator"
    moved: list[dict] = []

    for t in trackers:
        prev_user = t.assigned_to
        if prev_user == target_user:
            continue

        t.assigned_to = target_user
        t.flags.skip_auto_assignment_event = True
        t.save(ignore_permissions=True)

        ev = frappe.get_doc(
            {
                "doctype": "CRM Assignment Event",
                "consultancy_company": t.consultancy_company,
                "establishment": t.establishment,
                "monthly_tracker": t.name,
                "event_type": event_type,
                "batch_reference": batch_ref,
                "from_user": prev_user,
                "to_user": target_user,
                "reassigned_by": actor,
                "reassigned_on": now,
                "tracker_status_at_event": t.status,
                "reason": reason,
            }
        )
        ev.insert(ignore_permissions=True)
        moved.append(
            {
                "tracker": t.name,
                "establishment": t.establishment,
                "service_type": t.service_type,
                "period": t.period,
                "from_user": prev_user,
                "to_user": target_user,
                "event": ev.name,
            }
        )

    notif_results = []
    target_full_name = frappe.db.get_value("User", target_user, "full_name") or target_user
    actor_name = frappe.db.get_value("User", actor, "full_name") or actor

    if moved:
        est_ids = list({m["establishment"] for m in moved if m.get("establishment")})
        est_name_map = {}
        if est_ids:
            for e in frappe.get_all(
                "Compliance Establishment",
                filters={"name": ["in", est_ids]},
                fields=["name", "establishment_name"],
            ):
                est_name_map[e.name] = e.establishment_name or e.name

        list_items = "".join(
            f"<li><b>{frappe.utils.escape_html(est_name_map.get(m['establishment'], m['establishment']))}</b> "
            f"— {frappe.utils.escape_html(m['service_type'])} ({frappe.utils.escape_html(m['period'])}) "
            f"[{frappe.utils.escape_html(m['tracker'])}]</li>"
            for m in moved[:20]
        )
        more_note = f"<p><small>...and {len(moved) - 20} more tracker(s).</small></p>" if len(moved) > 20 else ""
        msg_html = (
            f"<p><b>{frappe.utils.escape_html(actor_name)}</b> reassigned "
            f"<b>{len(moved)}</b> open compliance tracker(s) to you "
            f"(<b>{frappe.utils.escape_html(event_type)}</b> · Batch: <code>{frappe.utils.escape_html(batch_ref)}</code>).</p>"
            f"<p><b>Reason:</b> {frappe.utils.escape_html(reason)}</p>"
            f"<ul style='margin-top:6px;padding-left:18px;'>{list_items}</ul>"
            f"{more_note}"
            f"<p style='margin-top:8px;'><a href='/app/my-work-queue'>Open My Work Queue →</a></p>"
        )

        notif_results = send_event(
            dedupe_key=f"REASSIGN::{batch_ref}::{target_user}",
            event_type="Bulk Reassignment" if len(moved) > 1 else "New Assignment",
            recipient_user=target_user,
            subject=_("{0} compliance tracker(s) assigned to you ({1})").format(len(moved), batch_ref),
            message=msg_html,
            consultancy_company=trackers[0].consultancy_company,
            establishment=trackers[0].establishment,
            monthly_tracker=trackers[0].name,
            metadata={"batch_reference": batch_ref, "count": len(moved), "trackers": [m["tracker"] for m in moved]},
        )

        # Trigger live bell-icon refresh for the reassigned user if online
        try:
            frappe.publish_realtime("notification", user=target_user)
            frappe.publish_realtime(
                "msgprint",
                {
                    "message": _(
                        "{0} assigned {1} open compliance tracker(s) to you (Batch: {2}). Reason: {3}"
                    ).format(actor_name, len(moved), batch_ref, reason),
                    "title": _("New Compliance Handover Assigned"),
                    "indicator": "blue",
                },
                user=target_user,
            )
        except Exception:
            pass

    return {
        "batch_reference": batch_ref,
        "reassigned_count": len(moved),
        "target_user": target_user,
        "target_user_full_name": target_full_name,
        "notifications": notif_results,
        "moved": moved,
    }


@frappe.whitelist()
def get_reassignment_candidates(
    from_user: str | None = None,
    service_type: str | None = None,
    period: str | None = None,
    pending_only: int | str = 1,
) -> dict:
    """Return selectable trackers and current team workload preview for Team Reassignment screen."""
    assert_manager()

    filters: dict = {}
    if cint(pending_only):
        filters["is_open"] = 1
    if from_user:
        filters["assigned_to"] = from_user
    if service_type:
        filters["service_type"] = service_type
    if period:
        filters["period"] = period

    allowed_companies = get_allowed_companies()
    if allowed_companies:
        filters["consultancy_company"] = ["in", allowed_companies]

    rows = frappe.get_all(
        "CRM Monthly Tracker",
        filters=filters,
        fields=[
            "name",
            "establishment",
            "customer",
            "service_type",
            "period",
            "status",
            "assigned_to",
            "next_follow_up_date",
            "is_open",
        ],
        order_by="period desc, service_type asc, establishment asc",
        limit=200,
    )

    # Enrich establishment names
    est_ids = list({r.establishment for r in rows if r.establishment})
    est_names = {}
    if est_ids:
        for e in frappe.get_all(
            "Compliance Establishment",
            filters={"name": ["in", est_ids]},
            fields=["name", "establishment_name"],
        ):
            est_names[e.name] = e.establishment_name
    for r in rows:
        r["establishment_name"] = est_names.get(r.establishment, r.establishment)

    # Target user workload preview
    wl_filters: dict = {"is_open": 1}
    if period:
        wl_filters["period"] = period
    if allowed_companies:
        wl_filters["consultancy_company"] = ["in", allowed_companies]
    open_all = frappe.get_all(
        "CRM Monthly Tracker",
        filters=wl_filters,
        fields=["assigned_to", "status"],
    )
    workload: dict[str, dict] = {}
    for item in open_all:
        u = item.assigned_to or "Unassigned"
        slot = workload.setdefault(u, {"user": u, "open": 0, "blocked": 0})
        slot["open"] += 1
        if item.status == "Blocked":
            slot["blocked"] += 1

    return {"trackers": rows, "workload_preview": sorted(workload.values(), key=lambda x: x["user"])}
