frappe.pages["import-wizard"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("Safe Import Wizard (Upload → Map → Validate → Approve → Import)"),
        single_column: true,
    });
    const esc = (v) => frappe.utils.escape_html(String(v ?? ""));

    page.add_inner_button(__("All Import Batches"), () => frappe.set_route("List", "CRM Import Batch"));

    const $body = $(`<div style="padding:12px 0;"></div>`).appendTo(page.body);
    let state = { batch: null, preview: null, mapping: {} };

    function renderUploader() {
        $body.html(`
            <div class="frappe-card" style="padding:18px;max-width:720px;">
                <h5 style="margin-top:0;">Step 1 — Upload Private CSV / XLSX Source Workbook</h5>
                <p class="text-muted" style="font-size:12px;">Duplicate headings (e.g. two <code>ESIC LOGIN ID</code> columns) and unknown columns (e.g. <code>SARO</code>) are automatically flagged and block commit until explicitly resolved and approved.</p>
                <div class="form-group">
                    <label>Batch Title</label>
                    <input type="text" class="form-control input-sm" id="ge-imp-title" placeholder="e.g. Sanitized Pilot Cohort Import">
                </div>
                <div class="form-group">
                    <label>Private File URL (upload via File Manager or CRM Import Batch first)</label>
                    <input type="text" class="form-control input-sm" id="ge-imp-file" placeholder="/private/files/DEMO_SHEET.csv">
                </div>
                <button class="btn btn-primary btn-sm" id="ge-imp-preview-btn">${__("Run Import Preview & Check Ambiguities")}</button>
            </div>
        `);
        $body.find("#ge-imp-preview-btn").on("click", () => {
            const source_file = ($body.find("#ge-imp-file").val() || "").trim();
            const batch_title = ($body.find("#ge-imp-title").val() || "").trim();
            if (!source_file) return frappe.msgprint(__("Provide a private file URL."));
            frappe.call({
                method: "getmyerp_compliance.services.import_engine.import_preview",
                args: { source_file, batch_title },
                freeze: true,
                callback(r) {
                    state.preview = r.message || {};
                    state.batch = state.preview.batch;
                    state.mapping = { ...(state.preview.suggested_mapping || {}) };
                    renderMapper();
                },
            });
        });
    }

    function renderMapper() {
        const p = state.preview;
        const targets = p.allowed_target_fields || [];
        const ambigSet = new Set((p.ambiguous_columns || []).map((a) => a.column_key));
        const ambigBanner = (p.ambiguous_columns || []).length
            ? `<div class="alert alert-warning"><b>Ambiguous headings detected (${p.ambiguous_columns.length}):</b> You must explicitly map or choose <code>__IGNORE__</code> for each highlighted row before validation.</div>`
            : `<div class="alert alert-success">No ambiguous headings detected.</div>`;

        const mapRows = (p.columns || []).map((col) => {
            const isAmb = ambigSet.has(col);
            const cur = state.mapping[col] || "";
            const opts = [`<option value="">-- Select Target --</option>`]
                .concat(targets.map((t) => `<option value="${esc(t)}" ${t === cur ? "selected" : ""}>${esc(t)}</option>`))
                .join("");
            return `
                <tr style="${isAmb ? "background:#fffbeb;" : ""}">
                    <td><b>${esc(col)}</b> ${isAmb ? `<span class="indicator-pill orange">Ambiguous</span>` : ""}</td>
                    <td><select class="form-control input-sm ge-map-sel" data-col="${esc(col)}">${opts}</select></td>
                </tr>
            `;
        }).join("");

        $body.html(`
            <div class="frappe-card" style="padding:16px;margin-bottom:14px;">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <h5 style="margin:0;">Step 2 — Map Columns (${esc(state.batch)} · ${p.total_rows} rows)</h5>
                    <small class="text-muted">SHA-256: ${esc(String(p.checksum || "").slice(0, 16))}…</small>
                </div>
                <div style="margin-top:10px;">${ambigBanner}</div>
                <table class="table table-bordered table-sm" style="font-size:12px;">
                    <thead><tr><th>Source Header</th><th>Target CRM Field</th></tr></thead>
                    <tbody>${mapRows}</tbody>
                </table>
                <div style="display:flex;gap:8px;">
                    <button class="btn btn-default btn-sm" id="ge-imp-back">${__("← Start Over")}</button>
                    <button class="btn btn-primary btn-sm" id="ge-imp-validate">${__("Validate Mapping")}</button>
                    <button class="btn btn-warning btn-sm" id="ge-imp-approve" disabled>${__("Approve Mapping")}</button>
                    <button class="btn btn-success btn-sm" id="ge-imp-commit" disabled>${__("Commit Import")}</button>
                </div>
                <div id="ge-imp-result" style="margin-top:12px;"></div>
            </div>
        `);

        $body.find("#ge-imp-back").on("click", renderUploader);
        $body.find(".ge-map-sel").on("change", function () {
            state.mapping[$(this).data("col")] = $(this).val();
        });
        $body.find("#ge-imp-validate").on("click", () => {
            frappe.call({
                method: "getmyerp_compliance.services.import_engine.validate_mapping",
                args: { batch_name: state.batch, mapping: state.mapping },
                freeze: true,
                callback(r) {
                    const res = r.message || {};
                    $body.find("#ge-imp-result").html(`<div class="alert alert-info">Status: <b>${esc(res.status)}</b> · Valid: ${res.valid_rows} · Errors: ${res.error_rows}</div>`);
                    $body.find("#ge-imp-approve").prop("disabled", res.status !== "Validated");
                },
            });
        });
        $body.find("#ge-imp-approve").on("click", () => {
            frappe.call({
                method: "getmyerp_compliance.services.import_engine.approve_mapping",
                args: { batch_name: state.batch, remarks: "Approved via Import Wizard" },
                callback(r) {
                    $body.find("#ge-imp-result").html(`<div class="alert alert-success">Mapping approved by <b>${esc(r.message.approved_by)}</b>. Ready to commit.</div>`);
                    $body.find("#ge-imp-commit").prop("disabled", false);
                },
            });
        });
        $body.find("#ge-imp-commit").on("click", () => {
            frappe.call({
                method: "getmyerp_compliance.services.import_engine.commit_import",
                args: { batch_name: state.batch },
                freeze: true,
                callback(r) {
                    const res = r.message || {};
                    $body.find("#ge-imp-result").html(`<div class="alert alert-success">Committed! Imported <b>${res.imported_rows}</b> establishment(s); row errors: ${res.error_rows}.</div>`);
                    $body.find("#ge-imp-commit").prop("disabled", true);
                },
            });
        });
    }

    renderUploader();
};
