import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class StatutoryRuleSet(Document):
    def validate(self):
        if self.rule_code:
            self.rule_code = self.rule_code.strip().upper()
        if flt(self.wage_ceiling) < 0:
            frappe.throw(_("Wage ceiling cannot be negative."))
        if self.due_day_of_month and (cint(self.due_day_of_month) < 1 or cint(self.due_day_of_month) > 28):
            frappe.throw(_("Approved Due Day must be between 1 and 28 (or left blank/0)."))
