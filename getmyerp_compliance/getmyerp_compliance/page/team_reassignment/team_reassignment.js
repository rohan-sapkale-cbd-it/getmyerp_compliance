frappe.pages["team-reassignment"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("Team Reassignment & Audited Handover"),
        single_column: true,
    });
    const esc = (v) => frappe.utils.escape_html(String(v ?? ""));

    const f_from = page.add_field({ label: __("Absent / Source User"), fieldname: "from_user", fieldtype: "Link", options: "User", change: load });
    const f_service = page.add_field({ label: __("Service"), fieldname: "service_type", fieldtype: "Link", options: "Compliance Service Type", change: load });
    const f_period = page.add_field({ label: __("Period"), fieldname: "period", fieldtype: "Data", placeholder: "YYYY-MM", change: load });
    const f_pending = page.add_field({ label: __("Pending Only"), fieldname: "pending_only", fieldtype: "Check", default: 1, change: load });

    page.add_inner_button(__("Assignment Audit Log"), () => frappe.set_route("List", "CRM Assignment Event"));

    const $body = $(`<div style="padding:12px 0;"></div>`).appendTo(page.body);
    let currentRows = [];

    function render(data) {
        currentRows = data.trackers || [];
        const wl = (data.workload_preview || []).map((w) => `
            <div style="display:flex;justify-content:space-between;font-size:12px;padding:4px 0;border-bottom:1px solid #f1f5f9;">
                <span>${esc(w.user)}</span>
                <span><b>${w.open}</b> open ${w.blocked ? `<span class="text-danger">(${w.blocked} blk)</span>` : ""}</span>
            </div>
        `).join("") || `<div class="text-muted">No open workload.</div>`;

        const trs = currentRows.map((r) => `
            <tr>
                <td><input type="checkbox" class="ge-chk" value="${esc(r.name)}" ${r.is_open ? "" : "disabled"}></td>
                <td><a href="/app/crm-monthly-tracker/${encodeURIComponent(r.name)}">${esc(r.name)}</a></td>
                <td>${esc(r.establishment_name)}</td>
                <td><span class="indicator-pill ${r.service_type === "PF" ? "blue" : "green"}">${esc(r.service_type)}</span></td>
                <td>${esc(r.period)}</td>
                <td>${esc(r.status)}</td>
                <td>${esc(r.assigned_to)}</td>
            </tr>
        `).join("") || `<tr><td colspan="7" class="text-muted text-center">No trackers match these filters.</td></tr>`;

        $body.html(`
            <div style="display:grid;grid-template-columns:2.3fr 1fr;gap:14px;">
                <div class="frappe-card" style="padding:14px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                        <h5 style="margin:0;">Select Open Trackers (${currentRows.length})</h5>
                        <div>
                            <button class="btn btn-xs btn-default" id="ge-sel-all">${__("Select All Open")}</button>
                            <button class="btn btn-xs btn-default" id="ge-sel-none">${__("Clear")}</button>
                        </div>
                    </div>
                    <div style="overflow-x:auto;max-height:55vh;">
                        <table class="table table-sm table-hover" style="font-size:12px;">
                            <thead><tr><th></th><th>Tracker</th><th>Establishment</th><th>Service</th><th>Period</th><th>Stage</th><th>Current Owner</th></tr></thead>
                            <tbody>${trs}</tbody>
                        </table>
                    </div>
                </div>
                <div>
                    <div class="frappe-card" style="padding:14px;margin-bottom:14px;">
                        <h5 style="margin-top:0;">Target Workload Preview</h5>
                        ${wl}
                    </div>
                    <div class="frappe-card" style="padding:14px;">
                        <h5 style="margin-top:0;">Confirm Audited Handover</h5>
                        <div class="form-group">
                            <label class="control-label">Target User (Email / ID)</label>
                            <div id="ge-target-user-wrap"></div>
                        </div>
                        <div class="form-group">
                            <label class="control-label">Event Type</label>
                            <select class="form-control input-sm" id="ge-ev-type">
                                <option>Handover on Leave</option>
                                <option>Bulk Reassignment</option>
                                <option>Backup Activation</option>
                                <option>Reassignment</option>
                            </select>
                        </div>
                        <div class="form-group">
                            <label class="control-label">Reason (Required for Audit)</label>
                            <textarea class="form-control input-sm" id="ge-reason" rows="3" placeholder="e.g. Staff on planned leave until 28 Dec"></textarea>
                        </div>
                        <button class="btn btn-primary btn-sm btn-block" id="ge-confirm-btn">${__("Reassign Selected Open Items")}</button>
                    </div>
                </div>
            </div>
        `);

        const targetCtrl = frappe.ui.form.make_control({
            parent: $body.find("#ge-target-user-wrap"),
            df: {
                fieldtype: "Link",
                fieldname: "target_user",
                options: "User",
                placeholder: __("Select target user"),
                get_query: () => ({ filters: { enabled: 1 } }),
            },
            render_input: true,
        });
        targetCtrl.refresh();

        $body.find("#ge-sel-all").on("click", () => $body.find(".ge-chk:not(:disabled)").prop("checked", true));
        $body.find("#ge-sel-none").on("click", () => $body.find(".ge-chk").prop("checked", false));
        $body.find("#ge-confirm-btn").on("click", () => {
            const ids = $body.find(".ge-chk:checked").map((_, el) => $(el).val()).get();
            const target = (targetCtrl.get_value() || "").trim();
            const reason = ($body.find("#ge-reason").val() || "").trim();
            const event_type = $body.find("#ge-ev-type").val();
            if (!ids.length) return frappe.msgprint(__("Select at least one open tracker."));
            if (!target) return frappe.msgprint(__("Select a target user."));
            if (!reason) return frappe.msgprint(__("Provide a handover reason."));

            const selectedRows = currentRows.filter((r) => ids.includes(r.name));
            const previewRows = selectedRows.slice(0, 15).map((r) => `
                <tr>
                    <td>${esc(r.name)}</td>
                    <td>${esc(r.establishment_name)}</td>
                    <td>${esc(r.service_type)}</td>
                    <td>${esc(r.period)}</td>
                    <td>${esc(r.assigned_to)}</td>
                </tr>
            `).join("");
            const extraRow = selectedRows.length > 15
                ? `<tr><td colspan="5" class="text-muted text-center">...and ${selectedRows.length - 15} more item(s)</td></tr>`
                : "";

            const confirmDialog = new frappe.ui.Dialog({
                title: __("Confirm Handover & Notify User"),
                size: "large",
                fields: [
                    {
                        fieldtype: "HTML",
                        fieldname: "summary_html",
                        options: `
                            <div style="font-size:13px;">
                                <p>You are about to reassign <b>${selectedRows.length}</b> open tracker(s) to <b>${esc(target)}</b>.</p>
                                <p><b>Event Type:</b> ${esc(event_type)} &nbsp;|&nbsp; <b>Reason:</b> ${esc(reason)}</p>
                                <div class="alert alert-info" style="padding:8px 12px;margin:10px 0;">
                                    An immutable audit log will be saved, and <b>${esc(target)}</b> will receive a notification (Frappe in-app bell notification + live popup if online, and email if enabled in settings).
                                </div>
                                <div style="max-height:220px;overflow-y:auto;">
                                    <table class="table table-bordered table-sm" style="font-size:12px;margin-bottom:0;">
                                        <thead><tr><th>Tracker</th><th>Establishment</th><th>Service</th><th>Period</th><th>From User</th></tr></thead>
                                        <tbody>${previewRows}${extraRow}</tbody>
                                    </table>
                                </div>
                            </div>
                        `,
                    },
                ],
                primary_action_label: __("Confirm & Reassign"),
                primary_action() {
                    confirmDialog.hide();
                    frappe.call({
                        method: "getmyerp_compliance.services.tracker_scheduler.reassign_trackers",
                        args: { ids, target_user: target, reason, event_type },
                        freeze: true,
                        freeze_message: __("Reassigning trackers and notifying {0}...").format(target),
                        callback(r) {
                            const res = r.message || {};
                            const count = res.reassigned_count || 0;
                            const targetLabel = res.target_user_full_name
                                ? `${esc(res.target_user_full_name)} (${esc(res.target_user || target)})`
                                : esc(res.target_user || target);

                            if (!count) {
                                frappe.msgprint({
                                    title: __("No Trackers Moved"),
                                    indicator: "orange",
                                    message: __("All selected tracker(s) were already assigned to {0}.", [targetLabel]),
                                });
                                return;
                            }

                            const notifBadges = (res.notifications || []).map((n) => {
                                const color = n.status === "Sent" ? "green" : n.status === "Failed" ? "red" : "orange";
                                return `<span class="indicator-pill ${color}" style="margin-right:6px;">${esc(n.channel)}: ${esc(n.status)}</span>`;
                            }).join("") || `<span class="text-muted">${__("Logged")}</span>`;

                            const doneDialog = new frappe.ui.Dialog({
                                title: __("Reassignment Complete"),
                                fields: [
                                    {
                                        fieldtype: "HTML",
                                        fieldname: "done_html",
                                        options: `
                                            <div style="font-size:13px;">
                                                <p><b style="color:#0f766e;">✓ Moved ${count} open tracker(s)</b> to <b>${targetLabel}</b>.</p>
                                                <p><b>Batch Reference:</b> <code>${esc(res.batch_reference || "")}</code></p>
                                                <p><b>Notification Status:</b><br><div style="margin-top:6px;">${notifBadges}</div></p>
                                                <p class="text-muted" style="font-size:12px;margin-top:10px;">
                                                    An immutable <b>CRM Assignment Event</b> has been saved for each moved tracker.
                                                </p>
                                            </div>
                                        `,
                                    },
                                ],
                                primary_action_label: __("View Assignment Audit Log"),
                                primary_action() {
                                    doneDialog.hide();
                                    frappe.route_options = { batch_reference: res.batch_reference };
                                    frappe.set_route("List", "CRM Assignment Event");
                                },
                                secondary_action_label: __("Close"),
                                secondary_action() {
                                    doneDialog.hide();
                                },
                            });
                            doneDialog.show();
                            load();
                        },
                    });
                },
                secondary_action_label: __("Cancel"),
            });
            confirmDialog.show();
        });
    }

    function load() {
        frappe.call({
            method: "getmyerp_compliance.services.tracker_scheduler.get_reassignment_candidates",
            args: {
                from_user: f_from.get_value() || "",
                service_type: f_service.get_value() || "",
                period: f_period.get_value() || "",
                pending_only: f_pending.get_value() ? 1 : 0,
            },
            callback(r) {
                render(r.message || {});
            },
        });
    }

    load();
};
