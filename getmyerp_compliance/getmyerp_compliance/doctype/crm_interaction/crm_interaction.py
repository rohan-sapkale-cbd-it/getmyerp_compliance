import frappe
from frappe.model.document import Document


class CRMInteraction(Document):
    def validate(self):
        if self.establishment:
            est = frappe.db.get_value(
                "Compliance Establishment",
                self.establishment,
                ["consultancy_company", "customer", "assigned_processor"],
                as_dict=True,
            )
            if est:
                self.consultancy_company = est.consultancy_company
                self.customer = est.customer
                if not self.assigned_to and est.assigned_processor:
                    self.assigned_to = est.assigned_processor
        if not self.assigned_to:
            self.assigned_to = frappe.session.user
        if self.outcome == "Client Deferred" or self.interaction_type == "Deferral Notice":
            self.is_client_deferral = 1

    def after_insert(self):
        if self.monthly_tracker and frappe.db.exists("CRM Monthly Tracker", self.monthly_tracker):
            updates = {"last_follow_up_on": self.interaction_on}
            if self.next_action:
                updates["next_action"] = self.next_action
            if self.next_follow_up_date:
                updates["next_follow_up_date"] = self.next_follow_up_date
            frappe.db.set_value("CRM Monthly Tracker", self.monthly_tracker, updates, update_modified=True)

        if self.create_todo and self.assigned_to and self.next_follow_up_date:
            frappe.get_doc(
                {
                    "doctype": "ToDo",
                    "allocated_to": self.assigned_to,
                    "date": self.next_follow_up_date,
                    "description": f"[{self.establishment}] {self.next_action or self.summary}",
                    "reference_type": "CRM Interaction",
                    "reference_name": self.name,
                }
            ).insert(ignore_permissions=True)
