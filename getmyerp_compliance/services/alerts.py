"""Dedupe-safe DSC expiry alerts, follow-up reminders, and Owner daily digest."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import assert_establishment_access
from getmyerp_compliance.services.notification_adapter import send_event


def _get_dsc_windows() -> list[int]:
    raw = frappe.db.get_single_value("GetmyERP Compliance Settings", "dsc_alert_windows") or "30,15,7"
    windows = []
    for tok in raw.split(","):
        tok = tok.strip()
        if tok.isdigit() and int(tok) > 0:
            windows.append(int(tok))
    return sorted(set(windows), reverse=True) or [30, 15, 7]


def _classify_dsc_window(days_left: int, windows: list[int]) -> tuple[str | None, str | None]:
    """Return (event_type, alert_state) matching the tightest active window."""
    if days_left < 0:
        return "DSC Expired", "Expired Alert Sent"
    for w in sorted(windows):
        if days_left <= w:
            if w <= 7:
                return "DSC Expiry 7d", "7-Day Sent"
            if w <= 15:
                return "DSC Expiry 15d", "15-Day Sent"
            return "DSC Expiry 30d", "30-Day Sent"
    return None, None


@frappe.whitelist()
def run_dsc_expiry_alerts() -> dict:
    """Scan all active establishments' DSC rows and send deduped expiry alerts."""
    if not cint(frappe.db.get_single_value("GetmyERP Compliance Settings", "enable_dsc_alerts")):
        return {"skipped": True, "sent": 0}

    windows = _get_dsc_windows()
    today = getdate(nowdate())
    max_window = max(windows)

    dscs = frappe.get_all(
        "Establishment Signatory DSC",
        filters={
            "parenttype": "Compliance Establishment",
            "renewal_status": ["not in", ["Renewed", "Revoked"]],
        },
        fields=[
            "name",
            "parent",
            "signatory_name",
            "dsc_holder_name",
            "expiry_date",
            "renewal_owner",
            "renewal_status",
            "alert_state",
        ],
    )

    sent = 0
    for row in dscs:
        if not row.expiry_date:
            continue
        days_left = date_diff(getdate(row.expiry_date), today)
        if days_left > max_window:
            continue

        event_type, alert_state = _classify_dsc_window(days_left, windows)
        if not event_type:
            continue

        est = frappe.db.get_value(
            "Compliance Establishment",
            row.parent,
            ["establishment_name", "consultancy_company", "assigned_processor", "team_manager", "status"],
            as_dict=True,
        )
        if not est or est.status == "Closed":
            continue

        recipient = row.renewal_owner or est.assigned_processor or est.team_manager or "Administrator"
        dedupe_key = f"DSC::{row.parent}::{row.name}::{event_type}::{row.expiry_date}"
        days_txt = f"expired {abs(days_left)} day(s) ago" if days_left < 0 else f"expires in {days_left} day(s)"

        res = send_event(
            dedupe_key=dedupe_key,
            event_type=event_type,
            recipient_user=recipient,
            subject=_("DSC Alert: {0} ({1}) {2}").format(est.establishment_name, row.signatory_name, days_txt),
            message=_(
                "Signatory DSC for <b>{0}</b> (Holder: {1}) {2} on <b>{3}</b>. Please initiate renewal follow-up."
            ).format(est.establishment_name, row.dsc_holder_name, days_txt, row.expiry_date),
            consultancy_company=est.consultancy_company,
            establishment=row.parent,
            reference_doctype="Compliance Establishment",
            reference_name=row.parent,
            metadata={"dsc_row": row.name, "expiry_date": str(row.expiry_date), "days_left": days_left},
        )
        if any(r.get("status") == "Sent" for r in res):
            sent += 1
            frappe.db.set_value(
                "Establishment Signatory DSC",
                row.name,
                {"alert_state": alert_state, "renewal_status": "Expired" if days_left < 0 else "Renewal Due"},
                update_modified=False,
            )

    return {"sent": sent, "windows": windows}


@frappe.whitelist()
def send_manual_dsc_alert(establishment: str, dsc_row_name: str) -> dict:
    """Allow managers/owners to manually trigger an internal DSC reminder from Watchlist."""
    assert_establishment_access(establishment)
    row = frappe.db.get_value(
        "Establishment Signatory DSC",
        {"name": dsc_row_name, "parent": establishment},
        ["name", "signatory_name", "dsc_holder_name", "expiry_date", "renewal_owner"],
        as_dict=True,
    )
    if not row:
        frappe.throw(_("DSC record not found for Establishment {0}.").format(establishment))
    est = frappe.db.get_value(
        "Compliance Establishment",
        establishment,
        ["establishment_name", "consultancy_company", "assigned_processor", "team_manager"],
        as_dict=True,
    )
    recipient = row.renewal_owner or est.assigned_processor or est.team_manager or "Administrator"
    today_str = nowdate()
    res = send_event(
        dedupe_key=f"DSC-MANUAL::{establishment}::{row.name}::{today_str}",
        event_type="DSC Expiry 7d",
        recipient_user=recipient,
        subject=_("Manual DSC Reminder: {0} ({1})").format(est.establishment_name, row.signatory_name),
        message=_("Please follow up on DSC renewal for {0} (Holder: {1}, Expiry: {2}).").format(
            est.establishment_name, row.dsc_holder_name, row.expiry_date
        ),
        consultancy_company=est.consultancy_company,
        establishment=establishment,
        reference_doctype="Compliance Establishment",
        reference_name=establishment,
    )
    return {"results": res}


@frappe.whitelist()
def run_followup_reminders() -> dict:
    """Daily deduped reminders for overdue follow-ups and missing payment confirmations."""
    if not cint(frappe.db.get_single_value("GetmyERP Compliance Settings", "enable_followup_reminders")):
        return {"skipped": True, "sent": 0}

    today = getdate(nowdate())
    open_trackers = frappe.get_all(
        "CRM Monthly Tracker",
        filters={"is_open": 1},
        fields=[
            "name",
            "consultancy_company",
            "establishment",
            "service_type",
            "period",
            "status",
            "payment_method",
            "payment_confirmation",
            "assigned_to",
            "next_follow_up_date",
        ],
    )

    sent = 0
    for t in open_trackers:
        if not t.assigned_to:
            continue
        if t.next_follow_up_date and getdate(t.next_follow_up_date) <= today:
            ev = "List Not Received" if t.status == "Awaiting List" else "Follow-up Due"
            res = send_event(
                dedupe_key=f"FUP::{t.name}::{today}",
                event_type=ev,
                recipient_user=t.assigned_to,
                subject=_("{0}: {1} ({2} {3})").format(ev, t.establishment, t.service_type, t.period),
                message=_("Follow-up due on {0}. Current stage: {1}.").format(t.next_follow_up_date, t.status),
                consultancy_company=t.consultancy_company,
                establishment=t.establishment,
                monthly_tracker=t.name,
            )
            if any(r.get("status") == "Sent" for r in res):
                sent += 1

        if t.status == "Payment Reported" and t.payment_confirmation in ("Not Confirmed", "Needs Reconciliation"):
            res = send_event(
                dedupe_key=f"PAYCONF::{t.name}::{today}",
                event_type="Payment Confirmation Missing",
                recipient_user=t.assigned_to,
                subject=_("Payment Confirmation Pending: {0} ({1})").format(t.establishment, t.service_type),
                message=_(
                    "Tracker {0} ({1}) is in Payment Reported stage with confirmation status '{2}'."
                ).format(t.name, t.period, t.payment_confirmation),
                consultancy_company=t.consultancy_company,
                establishment=t.establishment,
                monthly_tracker=t.name,
            )
            if any(r.get("status") == "Sent" for r in res):
                sent += 1

    return {"sent": sent}


@frappe.whitelist()
def run_owner_daily_digest() -> dict:
    """Morning briefing digest for owners when enabled in settings."""
    if not cint(frappe.db.get_single_value("GetmyERP Compliance Settings", "enable_owner_daily_digest")):
        return {"skipped": True, "sent": 0}

    from getmyerp_compliance.services.command_center import get_command_center

    raw = frappe.db.get_single_value("GetmyERP Compliance Settings", "owner_digest_recipients") or ""
    recipients = [r.strip() for r in raw.split(",") if r.strip()]
    if not recipients:
        return {"skipped": True, "sent": 0, "reason": "No digest recipients configured."}

    briefing = get_command_center({})
    k = briefing.get("kpis", {})
    dsc = briefing.get("risk_ribbon", {})
    today = nowdate()
    summary_html = _(
        "<b>Daily Compliance Briefing ({0})</b><br>"
        "Awaiting List: {1} | Challan Ready: {2} | Payment Follow-up: {3} | Receipt Pending: {4}<br>"
        "Blocked: {5} | Overdue Follow-ups: {6} | DSC Expiring (<=30d): {7} | Unresolved Confirmations: {8}"
    ).format(
        today,
        k.get("awaiting_list", 0),
        k.get("challan_ready", 0),
        k.get("payment_followup", 0),
        k.get("receipt_pending", 0),
        k.get("blocked", 0),
        dsc.get("overdue_followups", 0),
        dsc.get("dsc_expiring_30d", 0),
        dsc.get("unresolved_confirmations", 0),
    )

    sent = 0
    for rec in recipients:
        res = send_event(
            dedupe_key=f"DIGEST::{rec}::{today}",
            event_type="Owner Daily Digest",
            recipient_user=rec,
            subject=_("GetmyERP Daily Compliance Briefing — {0}").format(today),
            message=summary_html,
            include_email=True,
        )
        if any(r.get("status") == "Sent" for r in res):
            sent += 1
    return {"sent": sent}
