import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class DocumentStoragePolicy(Document):
    def validate(self):
        if cint(self.retention_days) < 30:
            frappe.throw(_("Retention Period must be at least 30 days."))
        if cint(self.max_file_size_mb) < 1 or cint(self.max_file_size_mb) > 100:
            frappe.throw(_("Max File Size (MB) must be between 1 and 100."))
        if self.provider == "OneDrive Future" and not cint(self.onedrive_tenant_configured):
            frappe.msgprint(
                _(
                    "OneDrive Future connector is gated in Phase 1. Files will remain on Managed Server "
                    "until OAuth/Graph tenant authorization is deployed."
                ),
                indicator="orange",
                alert=True,
            )
