from datetime import datetime
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
OPEN_STATUSES = {"Awaiting List", "List Received", "Challan Ready", "Payment Reported", "Blocked"}

STAGE_TIMESTAMP_MAP = {
    "List Received": "list_received_on",
    "Challan Ready": "challan_ready_on",
    "Payment Reported": "payment_reported_on",
    "Receipt Collected": "receipt_collected_on",
}


def format_period_label(period: str) -> str:
    try:
        dt = datetime.strptime(period, "%Y-%m")
        return dt.strftime("%B %Y")
    except Exception:
        return period


class CRMMonthlyTracker(Document):
    def validate(self):
        self._validate_period()
        self._sync_from_subscription()
        self._build_generation_key()
        self._validate_blocked_requirements()
        self._track_stage_and_confirmation_audit()
        self.is_open = 1 if self.status in OPEN_STATUSES else 0

    def after_insert(self):
        self._log_assignment_event(
            event_type="Initial Assignment",
            from_user=None,
            to_user=self.assigned_to,
            reason="Initial tracker assignment on creation.",
        )

    def on_update(self):
        before = self.get_doc_before_save()
        if not before:
            return
        # Skip duplicate event when triggered inside bulk reassignment API (which logs its own rich event)
        if getattr(self.flags, "skip_auto_assignment_event", False):
            return
        if before.assigned_to != self.assigned_to and self.assigned_to:
            self._log_assignment_event(
                event_type="Reassignment",
                from_user=before.assigned_to,
                to_user=self.assigned_to,
                reason=getattr(self.flags, "reassignment_reason", None)
                or "Direct reassignment via tracker update.",
            )

    def _validate_period(self):
        self.period = (self.period or "").strip()
        if not PERIOD_RE.match(self.period):
            frappe.throw(_("Wage Period must be in YYYY-MM format (e.g. 2026-11)."))
        self.period_label = format_period_label(self.period)

    def _sync_from_subscription(self):
        if not self.subscription:
            frappe.throw(_("Service Subscription is required."))
        sub = frappe.db.get_value(
            "Compliance Service Subscription",
            self.subscription,
            ["establishment", "service_type", "consultancy_company", "customer", "backup_processor"],
            as_dict=True,
        )
        if not sub:
            frappe.throw(_("Invalid Compliance Service Subscription: {0}").format(self.subscription))
        self.establishment = sub.establishment
        self.service_type = sub.service_type
        self.consultancy_company = sub.consultancy_company
        self.customer = sub.customer
        if not self.backup_processor and sub.backup_processor:
            self.backup_processor = sub.backup_processor

    def _build_generation_key(self):
        self.generation_key = f"{self.subscription}::{self.period}"

    def _validate_blocked_requirements(self):
        if self.status == "Blocked":
            missing = []
            if not self.pending_reason:
                missing.append(_("Pending / Blocked Reason"))
            if not self.next_follow_up_date:
                missing.append(_("Next Follow-up Date"))
            if not self.assigned_to:
                missing.append(_("Assigned To"))
            if missing:
                frappe.throw(
                    _("When Operational Stage is Blocked, the following are required: {0}").format(
                        ", ".join(missing)
                    )
                )

    def _track_stage_and_confirmation_audit(self):
        before = self.get_doc_before_save()
        now = now_datetime()
        user = frappe.session.user or "Administrator"

        if not before or before.status != self.status:
            self.status_updated_on = now
            self.status_updated_by = user
            ts_field = STAGE_TIMESTAMP_MAP.get(self.status)
            if ts_field and not self.get(ts_field):
                self.set(ts_field, now)

        if self.payment_confirmation and self.payment_confirmation != "Not Confirmed":
            if not before or before.payment_confirmation != self.payment_confirmation:
                if not self.confirmation_on:
                    self.confirmation_on = now
                self.confirmation_by = user

    def _log_assignment_event(self, event_type: str, from_user: str | None, to_user: str, reason: str):
        ev = frappe.get_doc(
            {
                "doctype": "CRM Assignment Event",
                "consultancy_company": self.consultancy_company,
                "establishment": self.establishment,
                "monthly_tracker": self.name,
                "event_type": event_type,
                "from_user": from_user,
                "to_user": to_user,
                "reassigned_by": frappe.session.user or "Administrator",
                "reassigned_on": now_datetime(),
                "reason": reason,
                "tracker_status_at_event": self.status,
            }
        )
        ev.insert(ignore_permissions=True)
