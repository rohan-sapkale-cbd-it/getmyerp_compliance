frappe.ui.form.on("Compliance Establishment", {
    refresh(frm) {
        if (!frm.is_new()) {
            frm.add_custom_button(__("Open Establishment 360"), () => {
                frappe.set_route("establishment-360", frm.doc.name);
            }, __("Views"));

            frm.add_custom_button(__("Monthly Trackers"), () => {
                frappe.set_route("List", "CRM Monthly Tracker", { establishment: frm.doc.name });
            }, __("Views"));

            frm.add_custom_button(__("Log Follow-up"), () => {
                frappe.new_doc("CRM Interaction", {
                    consultancy_company: frm.doc.consultancy_company,
                    establishment: frm.doc.name,
                    assigned_to: frm.doc.assigned_processor,
                });
            }, __("Actions"));

            frm.add_custom_button(__("Add Service Subscription"), () => {
                frappe.new_doc("Compliance Service Subscription", {
                    consultancy_company: frm.doc.consultancy_company,
                    establishment: frm.doc.name,
                    assigned_processor: frm.doc.assigned_processor,
                    backup_processor: frm.doc.backup_processor,
                });
            }, __("Actions"));
        }
    },
});
