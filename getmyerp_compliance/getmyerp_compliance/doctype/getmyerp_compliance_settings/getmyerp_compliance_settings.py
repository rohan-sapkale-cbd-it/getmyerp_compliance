import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class GetmyERPComplianceSettings(Document):
    def validate(self):
        if cint(self.pilot_cohort_size) < 1:
            frappe.throw(_("Pilot Cohort Size must be at least 1."))
        raw = (self.dsc_alert_windows or "30,15,7").strip()
        parsed = []
        for token in raw.split(","):
            token = token.strip()
            if not token:
                continue
            if not token.isdigit() or int(token) <= 0:
                frappe.throw(_("DSC Alert Windows must be positive comma-separated integers (e.g. 30,15,7)."))
            parsed.append(int(token))
        if not parsed:
            frappe.throw(_("Provide at least one DSC alert window in days."))
        self.dsc_alert_windows = ",".join(str(x) for x in sorted(set(parsed), reverse=True))
        if self.enable_whatsapp_adapter and not cint(self.whatsapp_provider_approved):
            frappe.throw(
                _("External WhatsApp adapter is gated until provider approval and consent review are complete.")
            )
