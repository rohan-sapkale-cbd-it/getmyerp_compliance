import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, getdate


class ComplianceEstablishment(Document):
    def validate(self):
        self._set_defaults()
        self._validate_target_day()
        self._validate_registrations()
        self._validate_dscs()
        self._validate_ca_billing()

    def _set_defaults(self):
        if not self.consultancy_company:
            self.consultancy_company = (
                frappe.db.get_single_value("GetmyERP Compliance Settings", "default_consultancy_company")
                or frappe.defaults.get_user_default("Company")
                or frappe.db.get_single_value("Global Defaults", "default_company")
            )
        if not self.storage_policy:
            self.storage_policy = frappe.db.get_single_value(
                "GetmyERP Compliance Settings", "default_storage_policy"
            )

    def _validate_target_day(self):
        if self.configured_target_day is not None and self.configured_target_day != 0:
            day = cint(self.configured_target_day)
            if day < 1 or day > 28:
                frappe.throw(_("Configured Target Day must be between 1 and 28 (or left blank/0)."))

    def _validate_registrations(self):
        seen_active = set()
        for row in self.registrations or []:
            row.registration_code = (row.registration_code or "").strip()
            if row.effective_from and row.effective_to and getdate(row.effective_to) < getdate(row.effective_from):
                frappe.throw(
                    _("Registration row {0}: Effective To cannot be before Effective From.").format(row.idx)
                )
            if row.status == "Active":
                key = (row.service_type, row.registration_code.upper())
                if key in seen_active:
                    frappe.throw(
                        _("Duplicate active registration code {0} for service {1} in row {2}.").format(
                            row.registration_code, row.service_type, row.idx
                        )
                    )
                seen_active.add(key)

    def _validate_dscs(self):
        for row in self.signatory_dscs or []:
            if row.issued_on and row.expiry_date and getdate(row.expiry_date) < getdate(row.issued_on):
                frappe.throw(
                    _("DSC row {0}: Expiry Date cannot be before Issued On date.").format(row.idx)
                )

    def _validate_ca_billing(self):
        if self.invoice_bill_to == "CA" and not (self.referred_by or self.bill_to_customer):
            frappe.msgprint(
                _("Consider recording the CA name in 'Referred By' or selecting 'Bill-To Customer'."),
                indicator="orange",
                alert=True,
            )
