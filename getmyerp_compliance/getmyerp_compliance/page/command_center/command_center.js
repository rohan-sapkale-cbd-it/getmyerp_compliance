frappe.pages["command-center"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("Operations Command Center"),
        single_column: true,
    });

    const esc = (v) => frappe.utils.escape_html(String(v ?? ""));

    // Filters matching Wireframe A acceptance test (every KPI & table respects the same filters)
    const f_period = page.add_field({ label: __("Wage Period"), fieldname: "period", fieldtype: "Data", placeholder: "YYYY-MM", change: load });
    const f_service = page.add_field({ label: __("Service"), fieldname: "service_type", fieldtype: "Link", options: "Compliance Service Type", change: load });
    const f_staff = page.add_field({ label: __("Staff"), fieldname: "assigned_to", fieldtype: "Link", options: "User", change: load });
    const f_est_status = page.add_field({
        label: __("Est. Status"),
        fieldname: "establishment_status",
        fieldtype: "Select",
        options: "\nActive\nOn Hold\nDormant\nClosed",
        change: load,
    });

    page.set_primary_action(__("Generate Monthly Trackers"), () => {
        const d = new frappe.ui.Dialog({
            title: __("Generate Monthly Trackers (Idempotent)"),
            fields: [
                { fieldname: "period", fieldtype: "Data", label: __("Wage Period (YYYY-MM)"), reqd: 1, default: f_period.get_value() || frappe.datetime.get_today().slice(0, 7) },
            ],
            primary_action_label: __("Generate"),
            primary_action(values) {
                frappe.call({
                    method: "getmyerp_compliance.services.tracker_scheduler.generate_monthly_trackers",
                    args: { period: values.period },
                    freeze: true,
                    callback(r) {
                        d.hide();
                        const res = r.message || {};
                        frappe.show_alert({
                            message: __("Created {0} tracker(s); skipped {1} existing.").format(res.created || 0, res.skipped_existing || 0),
                            indicator: "green",
                        });
                        load();
                    },
                });
            },
        });
        d.show();
    });

    page.add_inner_button(__("Team Reassignment"), () => frappe.set_route("team-reassignment"));
    page.add_inner_button(__("My Work Queue"), () => frappe.set_route("my-work-queue"));
    page.add_inner_button(__("DSC Watchlist"), () => frappe.set_route("query-report", "DSC Expiry Watchlist"));

    const $body = $(`<div class="ge-cc-wrap" style="padding:12px 0;"></div>`).appendTo(page.body);

    function badgeForStage(status) {
        const map = {
            "Awaiting List": "blue",
            "List Received": "cyan",
            "Challan Ready": "green",
            "Payment Reported": "orange",
            "Receipt Collected": "green",
            "Blocked": "red",
        };
        return `<span class="indicator-pill ${map[status] || "grey"}">${esc(status)}</span>`;
    }

    function render(data) {
        const k = data.kpis || {};
        const rr = data.risk_ribbon || {};
        const fa = data.financial_attention_crm_only || {};
        const pc = data.pilot_cohort || {};

        const kpiCards = [
            { label: __("Awaiting List"), val: k.awaiting_list || 0, color: "#1d4ed8", filter: { status: "Awaiting List" } },
            { label: __("Challan Ready (Manual)"), val: k.challan_ready || 0, color: "#0f766e", filter: { status: "Challan Ready" } },
            { label: __("Payment Follow-up"), val: k.payment_followup || 0, color: "#b45309", filter: { status: "Payment Reported" } },
            { label: __("Receipt Pending"), val: k.receipt_pending || 0, color: "#dc2626", filter: { status: "Payment Reported" } },
        ];

        const serviceRows = (data.service_split || []).map((s) => `
            <tr>
                <td><span class="indicator-pill ${s.service_type === "PF" ? "blue" : "green"}">${esc(s.service_type)}</span></td>
                <td><b>${s.total}</b></td>
                <td>${s.awaiting_list}</td>
                <td>${s.list_received}</td>
                <td>${s.challan_ready}</td>
                <td>${s.payment_reported}</td>
                <td>${s.receipt_collected}</td>
                <td style="color:${s.blocked ? "#dc2626" : "inherit"};font-weight:${s.blocked ? 700 : 400};">${s.blocked}</td>
            </tr>
        `).join("") || `<tr><td colspan="8" class="text-muted text-center">No trackers match selected filters.</td></tr>`;

        const staffRows = (data.staff_workload || []).map((u) => {
            const pct = u.assigned ? Math.round((u.completed / u.assigned) * 100) : 0;
            return `
                <div style="margin-bottom:12px;">
                    <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px;">
                        <span><b>${esc(u.full_name)}</b> ${u.blocked ? `<span class="text-danger">(${u.blocked} blocked)</span>` : ""}</span>
                        <span>${u.completed} / ${u.assigned} (${u.pending} open)</span>
                    </div>
                    <div style="height:8px;background:#e5e7eb;border-radius:4px;overflow:hidden;">
                        <div style="height:100%;width:${pct}%;background:#0f766e;"></div>
                    </div>
                </div>
            `;
        }).join("") || `<div class="text-muted">No staff workload found.</div>`;

        const workRows = (data.pending_worklist || []).slice(0, 50).map((r) => `
            <tr class="ge-cc-row" data-est="${esc(r.establishment)}" data-trk="${esc(r.name)}" style="cursor:pointer;">
                <td><b>${esc(r.establishment_name)}</b><br><small class="text-muted">${esc(r.period)}</small></td>
                <td><span class="indicator-pill ${r.service_type === "PF" ? "blue" : "green"}">${esc(r.service_type)}</span></td>
                <td>${esc(r.owner_name)}</td>
                <td>${badgeForStage(r.status)} ${r.pending_reason ? `<br><small class="text-danger">${esc(r.pending_reason)}</small>` : ""}</td>
                <td>${r.aging_days} d</td>
                <td><small>${esc(r.payment_method)}<br>${esc(r.payment_confirmation)}</small></td>
                <td><a href="/app/crm-monthly-tracker/${encodeURIComponent(r.name)}">${esc(r.next_action)}</a></td>
            </tr>
        `).join("") || `<tr><td colspan="7" class="text-muted text-center">No open intervention items.</td></tr>`;

        $body.html(`
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
                <div>
                    <span class="indicator-pill orange">Manual tracking only — Phase 1</span>
                    <span class="text-muted" style="margin-left:8px;font-size:12px;">Pilot cohort: ${pc.tagged_establishments || 0} tagged (configured target: ${pc.configured_size || 20})</span>
                </div>
                <div class="text-muted" style="font-size:12px;">Available periods: ${(data.available_periods || []).map((p) => `<a href="#" class="ge-pick-period" data-p="${esc(p)}" style="margin-left:6px;">${esc(p)}</a>`).join("") || "None yet"}</div>
            </div>

            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:14px;">
                ${kpiCards.map((c) => `
                    <div class="frappe-card ge-kpi-card" style="padding:16px;border-left:4px solid ${c.color};cursor:pointer;" data-status="${esc(c.filter.status)}">
                        <div class="text-muted" style="font-size:12px;font-weight:600;">${c.label}</div>
                        <div style="font-size:30px;font-weight:700;color:${c.color};margin-top:4px;">${c.val}</div>
                    </div>
                `).join("")}
            </div>

            <div class="frappe-card" style="padding:10px 14px;margin-bottom:14px;display:flex;flex-wrap:wrap;gap:14px;align-items:center;background:#fffbeb;border:1px solid #fde68a;">
                <b style="color:#92400e;">What Needs Intervention Today:</b>
                <a href="/app/query-report/DSC%20Expiry%20Watchlist">DSC Expiring (≤30d): <b>${rr.dsc_expiring_30d || 0}</b> (Expired: ${rr.dsc_expired || 0})</a>
                <span>Overdue Follow-ups: <b class="text-danger">${rr.overdue_followups || 0}</b></span>
                <span>Unresolved Confirmations: <b>${rr.unresolved_confirmations || 0}</b></span>
                <span>Client Deferrals: <b>${rr.repeat_deferrals || 0}</b></span>
                <span class="text-muted" style="font-size:11px;">| CRM Financial Hint (no postings): Consultant-Paid Unconfirmed <b>${fa.consultant_paid_unconfirmed || 0}</b>, To Recover <b>${fa.to_recover || 0}</b></span>
            </div>

            <div style="display:grid;grid-template-columns:2fr 1fr;gap:14px;margin-bottom:14px;">
                <div class="frappe-card" style="padding:14px;">
                    <h5 style="margin-top:0;">PF vs ESIC Independent Breakdown</h5>
                    <div style="overflow-x:auto;">
                        <table class="table table-bordered table-sm" style="font-size:12px;margin-bottom:0;">
                            <thead><tr><th>Service</th><th>Total</th><th>Awaiting</th><th>List Rcvd</th><th>Challan Rdy</th><th>Pay Rptd</th><th>Receipt Ok</th><th>Blocked</th></tr></thead>
                            <tbody>${serviceRows}</tbody>
                        </table>
                    </div>
                </div>
                <div class="frappe-card" style="padding:14px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                        <h5 style="margin:0;">Staff Workload</h5>
                        <a href="/app/team-reassignment" style="font-size:12px;">Bulk Reassign →</a>
                    </div>
                    ${staffRows}
                </div>
            </div>

            <div class="frappe-card" style="padding:14px;">
                <h5 style="margin-top:0;">Priority Pending Worklist <small class="text-muted">(Blocked → Overdue → Target Approaching → Unassigned)</small></h5>
                <div style="overflow-x:auto;">
                    <table class="table table-hover table-sm" style="font-size:12px;margin-bottom:0;">
                        <thead><tr><th>Establishment</th><th>Service</th><th>Owner</th><th>Stage</th><th>Age</th><th>Payer / Confirmation</th><th>Next Action</th></tr></thead>
                        <tbody>${workRows}</tbody>
                    </table>
                </div>
            </div>
        `);

        $body.find(".ge-pick-period").on("click", function (e) {
            e.preventDefault();
            f_period.set_value($(this).data("p"));
            load();
        });
        $body.find(".ge-kpi-card").on("click", function () {
            const st = $(this).data("status");
            const opts = { status: st };
            if (f_period.get_value()) opts.period = f_period.get_value();
            if (f_service.get_value()) opts.service_type = f_service.get_value();
            frappe.route_options = opts;
            frappe.set_route("List", "CRM Monthly Tracker");
        });
        $body.find(".ge-cc-row").on("click", function (e) {
            if ($(e.target).is("a")) return;
            frappe.set_route("establishment-360", $(this).data("est"));
        });
    }

    function load() {
        frappe.call({
            method: "getmyerp_compliance.services.command_center.get_command_center",
            args: {
                filters: {
                    period: f_period.get_value() || "",
                    service_type: f_service.get_value() || "",
                    assigned_to: f_staff.get_value() || "",
                    establishment_status: f_est_status.get_value() || "",
                },
            },
            callback(r) {
                render(r.message || {});
            },
        });
    }

    load();
};
