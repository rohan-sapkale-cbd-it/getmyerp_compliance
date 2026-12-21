frappe.pages["establishment-360"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("Establishment 360"),
        single_column: true,
    });

    const esc = (v) => frappe.utils.escape_html(String(v ?? ""));
    const f_est = page.add_field({
        label: __("Select Establishment"),
        fieldname: "establishment",
        fieldtype: "Link",
        options: "Compliance Establishment",
        change() {
            const val = f_est.get_value();
            if (val) load(val);
        },
    });

    page.set_primary_action(__("Edit Profile"), () => {
        const val = f_est.get_value();
        if (val) frappe.set_route("Form", "Compliance Establishment", val);
    });

    page.add_inner_button(__("Log Follow-up"), () => {
        const est = f_est.get_value();
        if (!est) return frappe.msgprint(__("Select an establishment first."));
        const d = new frappe.ui.Dialog({
            title: __("Log Client Follow-up"),
            fields: [
                { fieldname: "interaction_type", fieldtype: "Select", label: __("Type"), options: "Phone Call\nWhatsApp Note\nEmail\nClient Remark\nMeeting\nDSC Follow-up\nDeferral Notice", default: "Phone Call", reqd: 1 },
                { fieldname: "outcome", fieldtype: "Select", label: __("Outcome"), options: "List Promised\nList Received\nClient Deferred\nPayment Reported\nFollow-up Required\nEscalated\nNo Response\nInfo Logged", default: "Info Logged" },
                { fieldname: "summary", fieldtype: "Data", label: __("Summary"), reqd: 1 },
                { fieldname: "next_action", fieldtype: "Data", label: __("Next Action") },
                { fieldname: "next_follow_up_date", fieldtype: "Date", label: __("Next Follow-up Date") },
                { fieldname: "details", fieldtype: "Small Text", label: __("Details") },
            ],
            primary_action_label: __("Save Follow-up"),
            primary_action(values) {
                frappe.call({
                    method: "getmyerp_compliance.services.command_center.log_quick_interaction",
                    args: { establishment: est, ...values },
                    callback() {
                        d.hide();
                        frappe.show_alert({ message: __("Follow-up logged."), indicator: "green" });
                        load(est);
                    },
                });
            },
        });
        d.show();
    });

    const $body = $(`<div style="padding:12px 0;"></div>`).appendTo(page.body);

    function render(data) {
        const e = data.establishment || {};
        const regs = (data.registrations || []).map((r) => `
            <tr>
                <td><span class="indicator-pill ${r.service_type === "PF" ? "blue" : "green"}">${esc(r.service_type)}</span></td>
                <td><b>${esc(r.registration_code)}</b></td>
                <td>${esc(r.effective_from)} → ${esc(r.effective_to || "Open")}</td>
                <td>${esc(r.regional_office || "-")}</td>
                <td>${esc(r.status)}</td>
                <td><small class="text-muted">${esc(r.portal_reference_label || (r.has_portal_login ? "Login exists (no secret stored)" : "-"))}</small></td>
            </tr>
        `).join("") || `<tr><td colspan="6" class="text-muted text-center">No registrations recorded.</td></tr>`;

        const dscs = (data.signatory_dscs || []).map((d) => {
            const color = d.days_to_expiry !== null && d.days_to_expiry <= 7 ? "red" : d.days_to_expiry <= 30 ? "orange" : "green";
            return `
                <tr>
                    <td><b>${esc(d.signatory_name)}</b><br><small class="text-muted">${esc(d.designation || "")}</small></td>
                    <td>${esc(d.dsc_holder_name)}</td>
                    <td>${esc(d.service_scope)}</td>
                    <td>${esc(d.expiry_date)} <span class="indicator-pill ${color}">${d.days_to_expiry} d</span></td>
                    <td>${esc(d.renewal_owner || "-")}</td>
                    <td>${esc(d.renewal_status)} / <small>${esc(d.alert_state)}</small></td>
                </tr>
            `;
        }).join("") || `<tr><td colspan="6" class="text-muted text-center">No DSC signatories recorded.</td></tr>`;

        const subs = (data.subscriptions || []).map((s) => `
            <tr>
                <td><a href="/app/compliance-service-subscription/${encodeURIComponent(s.name)}">${esc(s.name)}</a></td>
                <td><span class="indicator-pill ${s.service_type === "PF" ? "blue" : "green"}">${esc(s.service_type)}</span></td>
                <td>${esc(s.registration_code_ref || "-")}</td>
                <td>${esc(s.frequency)}</td>
                <td>${esc(s.effective_from)}</td>
                <td>${esc(s.status)}</td>
                <td>${esc(s.assigned_processor || "-")}</td>
            </tr>
        `).join("") || `<tr><td colspan="7" class="text-muted text-center">No active subscriptions.</td></tr>`;

        const history = (data.monthly_history || []).map((h) => `
            <tr>
                <td><b>${esc(h.period_label)}</b></td>
                <td>${h.PF ? `<a href="/app/crm-monthly-tracker/${encodeURIComponent(h.PF.name)}">${esc(h.PF.status)}</a><br><small class="text-muted">${esc(h.PF.payment_method)} · ${esc(h.PF.payment_confirmation)}</small>` : "-"}</td>
                <td>${h.ESIC ? `<a href="/app/crm-monthly-tracker/${encodeURIComponent(h.ESIC.name)}">${esc(h.ESIC.status)}</a><br><small class="text-muted">${esc(h.ESIC.payment_method)} · ${esc(h.ESIC.payment_confirmation)}</small>` : "-"}</td>
                <td>${esc(h.assigned_to || "-")}</td>
            </tr>
        `).join("") || `<tr><td colspan="4" class="text-muted text-center">No monthly tracker history yet.</td></tr>`;

        const ints = (data.interactions || []).map((i) => `
            <div style="border-bottom:1px solid #e5e7eb;padding:8px 0;">
                <div style="display:flex;justify-content:space-between;font-size:12px;">
                    <b>${esc(i.summary)}</b>
                    <span class="text-muted">${esc(String(i.interaction_on || "").slice(0, 16))}</span>
                </div>
                <div style="font-size:11px;margin-top:2px;">
                    <span class="indicator-pill ${i.is_client_deferral ? "red" : "grey"}">${esc(i.interaction_type)}</span>
                    <span style="margin-left:6px;">${esc(i.outcome || "")}</span>
                    ${i.next_follow_up_date ? `<span style="margin-left:8px;color:#1d4ed8;">Next: ${esc(i.next_follow_up_date)}</span>` : ""}
                </div>
                ${i.details ? `<div style="font-size:12px;margin-top:4px;color:#374151;">${esc(i.details)}</div>` : ""}
            </div>
        `).join("") || `<div class="text-muted">No interactions logged yet.</div>`;

        $body.html(`
            <div class="frappe-card" style="padding:16px;margin-bottom:14px;">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;">
                    <div>
                        <h3 style="margin:0;">${esc(e.establishment_name)} ${e.branch_name ? `<small class="text-muted">(${esc(e.branch_name)})</small>` : ""}</h3>
                        <div class="text-muted" style="font-size:12px;margin-top:4px;">
                            Customer: <b>${esc(e.customer)}</b> · Company: ${esc(e.consultancy_company)} · Active Members: ${e.active_member_count || 0}
                            ${e.is_pilot_cohort ? `<span class="indicator-pill blue" style="margin-left:8px;">Pilot Cohort</span>` : ""}
                        </div>
                    </div>
                    <div><span class="indicator-pill ${e.status === "Active" ? "green" : "orange"}">${esc(e.status)}</span></div>
                </div>
                <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:14px;font-size:12px;">
                    <div><b>Processor:</b> ${esc(e.assigned_processor || "-")}</div>
                    <div><b>Backup:</b> ${esc(e.backup_processor || "-")}</div>
                    <div><b>CA Referrer:</b> ${esc(e.referred_by || "Direct")}</div>
                    <div><b>Legal Bill To:</b> ${esc(e.invoice_bill_to)} ${e.bill_to_customer ? `(${esc(e.bill_to_customer)})` : ""}</div>
                    <div><b>Invoice Send Via:</b> ${esc(e.invoice_send_via)}</div>
                    <div><b>CA Comm. (CRM Only):</b> ${esc(e.ca_commission_model)} · ${esc(e.ca_commission_status)}</div>
                </div>
            </div>

            <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:14px;">
                <div class="frappe-card" style="padding:14px;">
                    <h5 style="margin-top:0;">Statutory Registrations (1:N)</h5>
                    <div style="overflow-x:auto;"><table class="table table-bordered table-sm" style="font-size:12px;margin:0;"><thead><tr><th>Service</th><th>Code</th><th>Effective</th><th>Office</th><th>Status</th><th>Portal Ref</th></tr></thead><tbody>${regs}</tbody></table></div>
                </div>
                <div class="frappe-card" style="padding:14px;">
                    <h5 style="margin-top:0;">Authorized Signatories & DSCs</h5>
                    <div style="overflow-x:auto;"><table class="table table-bordered table-sm" style="font-size:12px;margin:0;"><thead><tr><th>Signatory</th><th>Holder</th><th>Scope</th><th>Expiry</th><th>Owner</th><th>Status</th></tr></thead><tbody>${dscs}</tbody></table></div>
                </div>
            </div>

            <div class="frappe-card" style="padding:14px;margin-bottom:14px;">
                <h5 style="margin-top:0;">Service Subscriptions (PF & ESIC Independent)</h5>
                <div style="overflow-x:auto;"><table class="table table-bordered table-sm" style="font-size:12px;margin:0;"><thead><tr><th>Subscription</th><th>Service</th><th>Code Ref</th><th>Freq</th><th>Effective</th><th>Status</th><th>Assignee</th></tr></thead><tbody>${subs}</tbody></table></div>
            </div>

            <div style="display:grid;grid-template-columns:1.4fr 1fr;gap:14px;">
                <div class="frappe-card" style="padding:14px;">
                    <h5 style="margin-top:0;">Monthly History (PF vs ESIC Side-by-Side)</h5>
                    <div style="overflow-x:auto;"><table class="table table-bordered table-sm" style="font-size:12px;margin:0;"><thead><tr><th>Wage Month</th><th>PF Status</th><th>ESIC Status</th><th>Assigned To</th></tr></thead><tbody>${history}</tbody></table></div>
                </div>
                <div class="frappe-card" style="padding:14px;">
                    <h5 style="margin-top:0;">Follow-ups & Client Remarks</h5>
                    ${ints}
                </div>
            </div>
        `);
    }

    function load(est) {
        frappe.call({
            method: "getmyerp_compliance.services.command_center.get_establishment_360",
            args: { establishment: est },
            callback(r) {
                render(r.message || {});
            },
        });
    }

    const routeParts = frappe.get_route();
    if (routeParts && routeParts[1]) {
        f_est.set_value(routeParts[1]);
        load(routeParts[1]);
    } else {
        $body.html(`<div class="frappe-card text-muted" style="padding:32px;text-align:center;">Select an Establishment above to open its 360° profile.</div>`);
    }
};

frappe.pages["establishment-360"].on_page_show = function () {
    const routeParts = frappe.get_route();
    if (routeParts && routeParts[1]) {
        const inp = $(this).find("input[data-fieldname='establishment']");
        if (inp.length && inp.val() !== routeParts[1]) {
            inp.val(routeParts[1]).trigger("change");
        }
    }
};
