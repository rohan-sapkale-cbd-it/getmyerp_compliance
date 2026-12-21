frappe.ui.form.on("CRM Monthly Tracker", {
    refresh(frm) {
        if (!frm.is_new()) {
            frm.add_custom_button(__("Open Establishment 360"), () => {
                frappe.set_route("establishment-360", frm.doc.establishment);
            }, __("Views"));

            frm.add_custom_button(__("Log Follow-up"), () => {
                frappe.new_doc("CRM Interaction", {
                    consultancy_company: frm.doc.consultancy_company,
                    establishment: frm.doc.establishment,
                    monthly_tracker: frm.doc.name,
                    service_type: frm.doc.service_type,
                    assigned_to: frm.doc.assigned_to,
                });
            }, __("Actions"));

            if (frm.doc.is_open && (frappe.user_roles.includes("System Manager")
                || frappe.user_roles.includes("Compliance Owner")
                || frappe.user_roles.includes("Compliance Manager"))) {
                frm.add_custom_button(__("Reassign Tracker"), () => {
                    const d = new frappe.ui.Dialog({
                        title: __("Reassign Monthly Tracker"),
                        fields: [
                            {
                                fieldname: "target_user",
                                fieldtype: "Link",
                                options: "User",
                                label: __("Assign To"),
                                reqd: 1,
                            },
                            {
                                fieldname: "reason",
                                fieldtype: "Small Text",
                                label: __("Handover Reason"),
                                reqd: 1,
                            },
                        ],
                        primary_action_label: __("Reassign"),
                        primary_action(values) {
                            frappe.call({
                                method: "getmyerp_compliance.services.tracker_scheduler.reassign_trackers",
                                args: {
                                    ids: [frm.doc.name],
                                    target_user: values.target_user,
                                    reason: values.reason,
                                    event_type: "Reassignment",
                                },
                                callback() {
                                    d.hide();
                                    frm.reload_doc();
                                    frappe.show_alert({ message: __("Tracker reassigned and logged."), indicator: "green" });
                                },
                            });
                        },
                    });
                    d.show();
                }, __("Actions"));
            }
        }
    },

    status(frm) {
        if (frm.doc.status === "Blocked") {
            frm.set_df_property("pending_reason", "reqd", 1);
            frm.set_df_property("next_follow_up_date", "reqd", 1);
            frappe.show_alert({
                message: __("Blocked stage requires Reason, Next Follow-up Date, and Assigned To."),
                indicator: "orange",
            });
        } else {
            frm.set_df_property("pending_reason", "reqd", 0);
            frm.set_df_property("next_follow_up_date", "reqd", 0);
        }
    },
});
