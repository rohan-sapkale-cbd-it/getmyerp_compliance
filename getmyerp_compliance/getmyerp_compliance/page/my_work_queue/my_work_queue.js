frappe.pages["my-work-queue"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("My Work Queue"),
        single_column: true,
    });
    const esc = (v) => frappe.utils.escape_html(String(v ?? ""));

    const f_period = page.add_field({ label: __("Wage Period"), fieldname: "period", fieldtype: "Data", placeholder: "YYYY-MM", change: load });
    const f_service = page.add_field({ label: __("Service"), fieldname: "service_type", fieldtype: "Link", options: "Compliance Service Type", change: load });
    const f_overdue = page.add_field({ label: __("Overdue Only"), fieldname: "only_overdue", fieldtype: "Check", change: load });
    const f_blocked = page.add_field({ label: __("Blocked Only"), fieldname: "only_blocked", fieldtype: "Check", change: load });

    const $body = $(`<div style="padding:12px 0;"></div>`).appendTo(page.body);

    function openQuickUpdate(item) {
        const d = new frappe.ui.Dialog({
            title: __("Update {0} ({1} {2})").format(item.establishment_name, item.service_type, item.period),
            fields: [
                { fieldname: "status", fieldtype: "Select", label: __("Operational Stage"), options: "Awaiting List\nList Received\nChallan Ready\nPayment Reported\nReceipt Collected\nBlocked", default: item.status, reqd: 1 },
                { fieldname: "pending_reason", fieldtype: "Select", label: __("Pending / Blocked Reason"), options: "\nList Missing\nClient Deferred\nFunds Awaited\nPortal Issue\nDSC\nCorrection\nOther", default: item.pending_reason || "" },
                { fieldname: "payment_method", fieldtype: "Select", label: __("Payment Responsibility"), options: "Unknown\nClient Self Pay\nConsultant Paid", default: item.payment_method },
                { fieldname: "payment_confirmation", fieldtype: "Select", label: __("Payment Confirmation"), options: "Not Confirmed\nClient Confirmed\nReceipt Seen\nNeeds Reconciliation", default: item.payment_confirmation },
                { fieldname: "confirmation_source", fieldtype: "Data", label: __("Confirmation Source") },
                { fieldname: "recovery_status", fieldtype: "Select", label: __("Recovery Status (Info Only)"), options: "Not Applicable\nTo Recover\nPartly Recovered\nRecovered\nExcess Held", default: item.recovery_status },
                { fieldname: "next_action", fieldtype: "Data", label: __("Next Action"), default: item.next_action || "" },
                { fieldname: "next_follow_up_date", fieldtype: "Date", label: __("Next Follow-up Date"), default: item.next_follow_up_date || "" },
            ],
            primary_action_label: __("Save Update"),
            primary_action(values) {
                frappe.call({
                    method: "getmyerp_compliance.services.command_center.quick_update_tracker",
                    args: { tracker: item.name, ...values },
                    callback() {
                        d.hide();
                        frappe.show_alert({ message: __("Tracker updated."), indicator: "green" });
                        load();
                    },
                });
            },
        });
        d.show();
    }

    function load() {
        frappe.call({
            method: "getmyerp_compliance.services.command_center.get_my_work",
            args: {
                filters: {
                    period: f_period.get_value() || "",
                    service_type: f_service.get_value() || "",
                    only_overdue: f_overdue.get_value() ? 1 : 0,
                    only_blocked: f_blocked.get_value() ? 1 : 0,
                },
            },
            callback(r) {
                const data = r.message || {};
                const s = data.summary || {};
                const items = data.items || [];
                const rows = items.map((it, idx) => `
                    <tr>
                        <td><a href="/app/establishment-360/${encodeURIComponent(it.establishment)}"><b>${esc(it.establishment_name)}</b></a><br><small class="text-muted">${esc(it.period)}</small></td>
                        <td><span class="indicator-pill ${it.service_type === "PF" ? "blue" : "green"}">${esc(it.service_type)}</span></td>
                        <td>${esc(it.status)} ${it.is_overdue ? `<span class="indicator-pill red">Overdue</span>` : ""}</td>
                        <td><small>${esc(it.payment_method)}<br>${esc(it.payment_confirmation)}</small></td>
                        <td>${esc(it.next_follow_up_date || "-")}</td>
                        <td>
                            <button class="btn btn-xs btn-primary ge-upd" data-idx="${idx}">${__("Update")}</button>
                            <a class="btn btn-xs btn-default" href="/app/crm-monthly-tracker/${encodeURIComponent(it.name)}">${__("Open")}</a>
                        </td>
                    </tr>
                `).join("") || `<tr><td colspan="6" class="text-muted text-center">No trackers assigned to you for these filters.</td></tr>`;

                $body.html(`
                    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px;">
                        <div class="frappe-card" style="padding:12px;"><div class="text-muted" style="font-size:11px;">Open Assigned</div><div style="font-size:22px;font-weight:700;">${s.open || 0}</div></div>
                        <div class="frappe-card" style="padding:12px;"><div class="text-muted" style="font-size:11px;">Overdue Follow-ups</div><div style="font-size:22px;font-weight:700;color:#dc2626;">${s.overdue || 0}</div></div>
                        <div class="frappe-card" style="padding:12px;"><div class="text-muted" style="font-size:11px;">Blocked</div><div style="font-size:22px;font-weight:700;color:#b45309;">${s.blocked || 0}</div></div>
                        <div class="frappe-card" style="padding:12px;"><div class="text-muted" style="font-size:11px;">Completed</div><div style="font-size:22px;font-weight:700;color:#0f766e;">${s.completed || 0}</div></div>
                    </div>
                    <div class="frappe-card" style="padding:14px;overflow-x:auto;">
                        <table class="table table-hover table-sm" style="font-size:12px;margin:0;">
                            <thead><tr><th>Establishment</th><th>Service</th><th>Stage</th><th>Payment / Confirm</th><th>Next Follow-up</th><th>Actions</th></tr></thead>
                            <tbody>${rows}</tbody>
                        </table>
                    </div>
                `);
                $body.find(".ge-upd").on("click", function () {
                    openQuickUpdate(items[Number($(this).data("idx"))]);
                });
            },
        });
    }

    load();
};
