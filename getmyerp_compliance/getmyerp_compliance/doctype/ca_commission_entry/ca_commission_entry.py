from frappe.model.document import Document
from frappe.utils import flt


class CACommissionEntry(Document):
    def validate(self):
        if self.commission_model == "Fixed":
            self.commission_amount = round(flt(self.commission_rate_or_fixed), 2)
        else:
            self.commission_amount = round(flt(self.fee_base_amount) * flt(self.commission_rate_or_fixed) / 100.0, 2)
