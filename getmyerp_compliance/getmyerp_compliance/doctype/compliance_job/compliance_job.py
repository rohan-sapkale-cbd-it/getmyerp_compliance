import calendar
from datetime import date
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class ComplianceJob(Document):
    def validate(self):
        self.period = (self.period or "").strip()
        if not PERIOD_RE.match(self.period):
            frappe.throw(_("Wage Period must be in YYYY-MM format."))
        if self.establishment:
            est = frappe.db.get_value(
                "Compliance Establishment",
                self.establishment,
                ["consultancy_company", "customer"],
                as_dict=True,
            )
            if est:
                self.consultancy_company = est.consultancy_company
                self.customer = est.customer
        if not self.challan_due_date and self.rule_set:
            due_day = cint(frappe.db.get_value("Statutory Rule Set", self.rule_set, "due_day_of_month"))
            if 1 <= due_day <= 28:
                y, m = int(self.period[:4]), int(self.period[5:7])
                ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
                self.challan_due_date = date(ny, nm, min(due_day, calendar.monthrange(ny, nm)[1]))
        self.member_count = len(self.members or [])

    def after_insert(self):
        self._link_back_to_tracker()

    def on_update(self):
        self._link_back_to_tracker()

    def _link_back_to_tracker(self):
        """Maintain non-destructive 0..1 reference on Phase 1 CRM Monthly Tracker."""
        if self.monthly_tracker and frappe.db.exists("CRM Monthly Tracker", self.monthly_tracker):
            frappe.db.set_value(
                "CRM Monthly Tracker",
                self.monthly_tracker,
                "future_compliance_job_ref",
                self.name,
                update_modified=False,
            )
