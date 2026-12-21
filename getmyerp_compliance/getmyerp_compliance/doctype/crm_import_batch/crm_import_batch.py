import frappe
from frappe import _
from frappe.model.document import Document


class CRMImportBatch(Document):
    def validate(self):
        if self.status == "Committed" and not self.mapping_approved_by:
            frappe.throw(_("Import Batch cannot be marked Committed without approved mapping."))
