import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class CRMAssignmentEvent(Document):
    """Append-only immutable audit log for assignment and bulk handover events."""

    def before_insert(self):
        if not self.reassigned_by:
            self.reassigned_by = frappe.session.user or "Administrator"
        if not self.reassigned_on:
            self.reassigned_on = now_datetime()

    def validate(self):
        if not self.is_new():
            frappe.throw(_("CRM Assignment Event records are append-only and cannot be modified."))

    def on_trash(self):
        frappe.throw(_("CRM Assignment Event records are immutable audit logs and cannot be deleted."))
