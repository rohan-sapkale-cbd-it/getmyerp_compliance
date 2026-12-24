import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

INFLOW_TYPES = {"Advance Received", "Client Recovery", "Fee Receipt"}
OUTFLOW_TYPES = {"Challan Paid (Consultant)", "Shortfall Adjustment", "Excess Refund", "CA Commission Payout"}


class ComplianceFundEntry(Document):
    def validate(self):
        if flt(self.amount) <= 0:
            frappe.throw(_("Payment / Fund Entry amount must be greater than zero."))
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
                if not self.party_name:
                    self.party_name = est.customer
        self.direction = "Inflow" if self.entry_type in INFLOW_TYPES else "Outflow"
