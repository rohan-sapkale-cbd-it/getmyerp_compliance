import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class BillingAgreement(Document):
    def validate(self):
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
                if not self.bill_to_customer and self.bill_to_type == "Client":
                    self.bill_to_customer = est.customer
        if flt(self.retainer_fee) < 0 or flt(self.per_member_fee) < 0 or flt(self.ca_commission_value) < 0:
            frappe.throw(_("Fees and commission values cannot be negative."))
