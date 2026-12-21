import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, getdate


class ComplianceServiceSubscription(Document):
    def validate(self):
        self._derive_from_establishment()
        self._validate_dates_and_target()
        self._prevent_duplicate_active_overlap()

    def _derive_from_establishment(self):
        if not self.establishment:
            return
        est = frappe.db.get_value(
            "Compliance Establishment",
            self.establishment,
            ["consultancy_company", "customer", "assigned_processor", "backup_processor"],
            as_dict=True,
        )
        if not est:
            frappe.throw(_("Invalid Compliance Establishment: {0}").format(self.establishment))
        self.consultancy_company = est.consultancy_company
        self.customer = est.customer
        if not self.assigned_processor and est.assigned_processor:
            self.assigned_processor = est.assigned_processor
        if not self.backup_processor and est.backup_processor:
            self.backup_processor = est.backup_processor

    def _validate_dates_and_target(self):
        if self.effective_from and self.effective_to and getdate(self.effective_to) < getdate(self.effective_from):
            frappe.throw(_("Effective To cannot be before Effective From."))
        if self.target_day_of_month is not None and self.target_day_of_month != 0:
            day = cint(self.target_day_of_month)
            if day < 1 or day > 28:
                frappe.throw(_("Configured Target Day must be between 1 and 28 (or left blank/0)."))

    def _prevent_duplicate_active_overlap(self):
        if self.status != "Active":
            return
        reg_ref = (self.registration_code_ref or "").strip()
        self.registration_code_ref = reg_ref
        candidates = frappe.get_all(
            "Compliance Service Subscription",
            filters={
                "establishment": self.establishment,
                "service_type": self.service_type,
                "status": "Active",
                "name": ["!=", self.name or ""],
            },
            fields=["name", "registration_code_ref", "effective_from", "effective_to"],
        )
        my_start = getdate(self.effective_from)
        my_end = getdate(self.effective_to) if self.effective_to else None

        for other in candidates:
            other_ref = (other.registration_code_ref or "").strip()
            if other_ref.upper() != reg_ref.upper():
                continue
            o_start = getdate(other.effective_from)
            o_end = getdate(other.effective_to) if other.effective_to else None
            # Check date range overlap
            ends_before = my_end and my_end < o_start
            starts_after = o_end and my_start > o_end
            if not (ends_before or starts_after):
                frappe.throw(
                    _(
                        "Active subscription {0} already covers service {1} ({2}) for an overlapping period."
                    ).format(other.name, self.service_type, reg_ref or "default")
                )
