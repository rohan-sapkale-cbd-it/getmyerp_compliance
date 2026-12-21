import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class ComplianceServiceType(Document):
    def validate(self):
        if self.service_code:
            self.service_code = self.service_code.strip().upper()
        if self.default_target_day is not None and self.default_target_day != 0:
            day = cint(self.default_target_day)
            if day < 1 or day > 28:
                frappe.throw(_("Configured Target Day must be between 1 and 28 (or left blank/0)."))
