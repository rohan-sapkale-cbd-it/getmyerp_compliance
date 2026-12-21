"""Safe spreadsheet import pipeline: Upload -> Map -> Validate -> Approve -> Import.

Explicitly flags:
- Duplicate column headings (e.g. two 'ESIC LOGIN ID' columns)
- Unknown/ambiguous headings (e.g. 'SARO')

Commit is strictly blocked until all ambiguities are resolved and a manager approves the mapping.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections import Counter

import frappe
from frappe import _
from frappe.utils import now_datetime, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import assert_manager

KNOWN_TARGET_FIELDS = {
    "customer",
    "establishment_name",
    "branch_name",
    "city",
    "state",
    "pf_code",
    "esic_code",
    "esic_login_ref",
    "referred_by",
    "invoice_bill_to",
    "invoice_send_via",
    "assigned_processor",
    "dsc_signatory",
    "dsc_expiry_date",
    "remarks",
    "__IGNORE__",
}

# Columns explicitly requiring human disambiguation during discovery/UAT
UNKNOWN_SENSITIVE_PATTERNS = ("SARO",)

AUTO_MAP_HINTS = {
    "customer": "customer",
    "client": "customer",
    "client name": "customer",
    "customer name": "customer",
    "establishment": "establishment_name",
    "establishment name": "establishment_name",
    "branch": "branch_name",
    "branch name": "branch_name",
    "city": "city",
    "state": "state",
    "pf code": "pf_code",
    "pf no": "pf_code",
    "pf number": "pf_code",
    "epf code": "pf_code",
    "esic code": "esic_code",
    "esic employer code": "esic_code",
    "referred by": "referred_by",
    "ca name": "referred_by",
    "bill to": "invoice_bill_to",
    "invoice bill to": "invoice_bill_to",
    "invoice send via": "invoice_send_via",
    "assigned to": "assigned_processor",
    "processor": "assigned_processor",
    "dsc signatory": "dsc_signatory",
    "dsc expiry": "dsc_expiry_date",
    "remarks": "remarks",
}


def _read_file_bytes(file_url: str) -> bytes:
    file_doc = frappe.db.get_value(
        "File", {"file_url": file_url}, ["name", "file_name"], as_dict=True
    )
    if file_doc:
        doc = frappe.get_doc("File", file_doc.name)
        return doc.get_content() if isinstance(doc.get_content(), bytes) else str(doc.get_content()).encode("utf-8")
    # Direct path fallback for test harnesses
    if frappe.session and hasattr(frappe, "get_site_path"):
        path = frappe.get_site_path(file_url.lstrip("/"))
        with open(path, "rb") as fh:
            return fh.read()
    frappe.throw(_("Unable to load source file: {0}").format(file_url))


def _parse_tabular_bytes(file_url: str, raw: bytes) -> tuple[list[str], list[list[str]]]:
    lower = (file_url or "").lower()
    if lower.endswith(".csv"):
        text = raw.decode("utf-8-sig", errors="replace")
        reader = list(csv.reader(io.StringIO(text)))
        if not reader:
            return [], []
        return [str(h or "").strip() for h in reader[0]], [[str(c or "").strip() for c in r] for r in reader[1:]]

    if lower.endswith((".xlsx", ".xlsm")):
        try:
            import openpyxl
        except ImportError:
            frappe.throw(_("openpyxl is required on the Frappe server to parse XLSX files. Upload CSV or install openpyxl."))
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            return [], []
        headers = [str(h or "").strip() for h in all_rows[0]]
        data = [[str(c).strip() if c is not None else "" for c in r] for r in all_rows[1:]]
        return headers, data

    frappe.throw(_("Unsupported import file format. Please upload .csv or .xlsx."))


def _disambiguate_headers(headers: list[str]) -> tuple[list[str], list[dict]]:
    """Assign unique keys to duplicate headers and flag ambiguous/unknown columns."""
    counts = Counter(h.upper() for h in headers if h)
    seen: dict[str, int] = {}
    unique_keys: list[str] = []
    ambiguous: list[dict] = []

    for idx, h in enumerate(headers):
        norm = h.upper()
        if not h:
            key = f"BLANK_COL_{idx + 1}"
            unique_keys.append(key)
            ambiguous.append({"column_key": key, "header": h, "reason": "Blank header", "column_index": idx + 1})
            continue

        if counts[norm] > 1:
            seen[norm] = seen.get(norm, 0) + 1
            key = f"{h} #{seen[norm]}"
            unique_keys.append(key)
            ambiguous.append(
                {
                    "column_key": key,
                    "header": h,
                    "reason": f"Duplicate column heading '{h}' (occurrence {seen[norm]} of {counts[norm]})",
                    "column_index": idx + 1,
                }
            )
            continue

        unique_keys.append(h)
        if any(pat in norm for pat in UNKNOWN_SENSITIVE_PATTERNS) or (
            norm.replace("_", " ").lower() not in AUTO_MAP_HINTS
            and norm.lower() not in KNOWN_TARGET_FIELDS
            and "ESIC LOGIN" in norm
        ):
            ambiguous.append(
                {
                    "column_key": h,
                    "header": h,
                    "reason": "Unknown / ambiguous heading — requires explicit client mapping or __IGNORE__",
                    "column_index": idx + 1,
                }
            )

    return unique_keys, ambiguous


def _suggest_mapping(unique_keys: list[str], ambiguous_keys: set[str]) -> dict[str, str]:
    suggested: dict[str, str] = {}
    for k in unique_keys:
        if k in ambiguous_keys:
            suggested[k] = ""  # Force explicit decision!
            continue
        norm = k.replace("_", " ").strip().lower()
        suggested[k] = AUTO_MAP_HINTS.get(norm, "")
    return suggested


@frappe.whitelist()
def import_preview(
    source_file: str,
    batch_name: str | None = None,
    batch_title: str | None = None,
    consultancy_company: str | None = None,
) -> dict:
    """Step 1: Compute checksum, parse file, detect duplicate/unknown headers, save preview."""
    assert_manager()

    raw = _read_file_bytes(source_file)
    checksum = hashlib.sha256(raw).hexdigest()
    headers, rows = _parse_tabular_bytes(source_file, raw)
    if not headers:
        frappe.throw(_("Source file contains no header row."))

    unique_keys, ambiguous = _disambiguate_headers(headers)
    ambiguous_keys = {a["column_key"] for a in ambiguous}
    suggested = _suggest_mapping(unique_keys, ambiguous_keys)

    preview_rows = []
    for r in rows[:20]:
        preview_rows.append({unique_keys[i]: (r[i] if i < len(r) else "") for i in range(len(unique_keys))})

    if batch_name and frappe.db.exists("CRM Import Batch", batch_name):
        batch = frappe.get_doc("CRM Import Batch", batch_name)
        batch.source_file = source_file
    else:
        company = (
            consultancy_company
            or frappe.db.get_single_value("GetmyERP Compliance Settings", "default_consultancy_company")
            or frappe.defaults.get_user_default("Company")
            or frappe.db.get_single_value("Global Defaults", "default_company")
        )
        batch = frappe.get_doc(
            {
                "doctype": "CRM Import Batch",
                "consultancy_company": company,
                "batch_title": batch_title or f"Import {nowdate()}",
                "source_file": source_file,
            }
        )

    batch.source_checksum = checksum
    batch.total_rows = len(rows)
    batch.valid_rows = 0
    batch.error_rows = 0
    batch.ambiguous_columns_json = json.dumps(ambiguous, indent=2)
    batch.mapping_json = json.dumps(suggested, indent=2)
    batch.preview_json = json.dumps(preview_rows, indent=2)
    batch.validation_errors_json = json.dumps([], indent=2)
    batch.status = "Mapping Ambiguous" if ambiguous else "Previewed"
    batch.mapping_approved_by = None
    batch.mapping_approved_on = None
    batch.save(ignore_permissions=True)

    return {
        "batch": batch.name,
        "status": batch.status,
        "checksum": checksum,
        "total_rows": len(rows),
        "columns": unique_keys,
        "ambiguous_columns": ambiguous,
        "suggested_mapping": suggested,
        "preview_rows": preview_rows,
        "allowed_target_fields": sorted(KNOWN_TARGET_FIELDS),
    }


@frappe.whitelist()
def validate_mapping(batch_name: str, mapping: dict | str) -> dict:
    """Step 2: Validate all ambiguous headings are explicitly mapped/ignored and check rows."""
    assert_manager()
    if isinstance(mapping, str):
        mapping = json.loads(mapping)

    batch = frappe.get_doc("CRM Import Batch", batch_name)
    raw = _read_file_bytes(batch.source_file)
    checksum = hashlib.sha256(raw).hexdigest()
    if batch.source_checksum and checksum != batch.source_checksum:
        frappe.throw(_("Source file checksum mismatch! File changed after preview; re-run import_preview."))

    headers, rows = _parse_tabular_bytes(batch.source_file, raw)
    unique_keys, ambiguous = _disambiguate_headers(headers)

    unresolved = []
    for a in ambiguous:
        ck = a["column_key"]
        target = (mapping.get(ck) or "").strip()
        if not target or target not in KNOWN_TARGET_FIELDS:
            unresolved.append(f"{ck} ({a['reason']})")

    if unresolved:
        batch.status = "Mapping Ambiguous"
        batch.mapping_json = json.dumps(mapping, indent=2)
        batch.save(ignore_permissions=True)
        frappe.throw(
            _("Cannot validate: resolve ambiguous columns first (map to a target field or '__IGNORE__'): {0}").format(
                "; ".join(unresolved)
            )
        )

    mapped_targets = set(v for v in mapping.values() if v and v != "__IGNORE__")
    for req in ("customer", "establishment_name"):
        if req not in mapped_targets:
            frappe.throw(_("Mapping must include required target field: '{0}'.").format(req))

    row_errors = []
    valid_count = 0
    for idx, r in enumerate(rows, start=2):
        rec: dict[str, str] = {}
        for i, col_key in enumerate(unique_keys):
            tgt = (mapping.get(col_key) or "").strip()
            if tgt and tgt != "__IGNORE__":
                rec[tgt] = r[i] if i < len(r) else ""
        errs = []
        if not rec.get("customer"):
            errs.append("Missing customer")
        if not rec.get("establishment_name"):
            errs.append("Missing establishment_name")
        if errs:
            row_errors.append({"row": idx, "errors": errs})
        else:
            valid_count += 1

    batch.mapping_json = json.dumps(mapping, indent=2)
    batch.valid_rows = valid_count
    batch.error_rows = len(row_errors)
    batch.validation_errors_json = json.dumps(row_errors, indent=2)
    batch.status = "Validated" if valid_count > 0 else "Failed"
    batch.save(ignore_permissions=True)

    return {
        "batch": batch.name,
        "status": batch.status,
        "valid_rows": valid_count,
        "error_rows": len(row_errors),
        "errors": row_errors[:50],
    }


@frappe.whitelist()
def approve_mapping(batch_name: str, remarks: str | None = None) -> dict:
    """Step 3: Manager approval gate required before commit_import."""
    assert_manager()
    batch = frappe.get_doc("CRM Import Batch", batch_name)
    if batch.status != "Validated":
        frappe.throw(_("Batch must be in 'Validated' status before approval (current: {0}).").format(batch.status))
    batch.mapping_approved_by = frappe.session.user
    batch.mapping_approved_on = now_datetime()
    batch.approval_remarks = remarks or "Mapping approved."
    batch.status = "Approved"
    batch.save(ignore_permissions=True)
    return {"batch": batch.name, "status": batch.status, "approved_by": batch.mapping_approved_by}


@frappe.whitelist()
def commit_import(batch_name: str) -> dict:
    """Step 4: Commit approved import batch safely into Customers, Establishments, Registrations & Subscriptions."""
    assert_manager()
    batch = frappe.get_doc("CRM Import Batch", batch_name)
    if batch.status != "Approved" or not batch.mapping_approved_by:
        frappe.throw(
            _("Import commit is blocked until mapping is validated and approved by a manager (current: {0}).").format(
                batch.status
            )
        )

    raw = _read_file_bytes(batch.source_file)
    checksum = hashlib.sha256(raw).hexdigest()
    if batch.source_checksum and checksum != batch.source_checksum:
        frappe.throw(_("Source file checksum mismatch! Commit aborted."))

    mapping = json.loads(batch.mapping_json or "{}")
    headers, rows = _parse_tabular_bytes(batch.source_file, raw)
    unique_keys, ambiguous = _disambiguate_headers(headers)

    for a in ambiguous:
        tgt = (mapping.get(a["column_key"]) or "").strip()
        if not tgt or tgt not in KNOWN_TARGET_FIELDS:
            frappe.throw(_("Unresolved ambiguous column '{0}' — commit blocked.").format(a["column_key"]))

    imported = 0
    row_errors = []
    today_str = nowdate()

    for idx, r in enumerate(rows, start=2):
        rec: dict[str, str] = {}
        reg_source_cols: dict[str, str] = {}
        for i, col_key in enumerate(unique_keys):
            tgt = (mapping.get(col_key) or "").strip()
            if tgt and tgt != "__IGNORE__":
                rec[tgt] = r[i] if i < len(r) else ""
                if tgt in ("pf_code", "esic_code", "esic_login_ref"):
                    reg_source_cols[tgt] = col_key

        if not rec.get("customer") or not rec.get("establishment_name"):
            row_errors.append({"row": idx, "errors": ["Missing required customer or establishment_name"]})
            continue

        try:
            cust_name = rec["customer"].strip()
            if not frappe.db.exists("Customer", cust_name):
                cust_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
                territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
                frappe.get_doc(
                    {
                        "doctype": "Customer",
                        "customer_name": cust_name,
                        "customer_type": "Company",
                        "customer_group": cust_group,
                        "territory": territory,
                    }
                ).insert(ignore_permissions=True)

            est_doc = frappe.get_doc(
                {
                    "doctype": "Compliance Establishment",
                    "consultancy_company": batch.consultancy_company,
                    "customer": cust_name,
                    "establishment_name": rec["establishment_name"].strip(),
                    "branch_name": rec.get("branch_name") or "",
                    "city": rec.get("city") or "",
                    "state": rec.get("state") or "",
                    "referred_by": rec.get("referred_by") or "",
                    "client_category": "CA Referred" if rec.get("referred_by") else "Direct",
                    "invoice_bill_to": rec.get("invoice_bill_to") if rec.get("invoice_bill_to") in ("Client", "CA", "Group Parent", "Other") else "Client",
                    "invoice_send_via": rec.get("invoice_send_via") if rec.get("invoice_send_via") in ("Client Direct", "Via CA", "Email Both", "WhatsApp Approved Only", "Portal Future") else "Client Direct",
                    "assigned_processor": rec.get("assigned_processor") if rec.get("assigned_processor") and frappe.db.exists("User", rec.get("assigned_processor")) else None,
                    "remarks": rec.get("remarks") or "",
                    "legacy_external_id": f"{batch.name}-R{idx}",
                }
            )
            if rec.get("pf_code"):
                est_doc.append(
                    "registrations",
                    {
                        "service_type": "PF",
                        "registration_code": rec["pf_code"],
                        "effective_from": today_str,
                        "status": "Active",
                        "source_legacy_column": reg_source_cols.get("pf_code", ""),
                    },
                )
            if rec.get("esic_code"):
                est_doc.append(
                    "registrations",
                    {
                        "service_type": "ESIC",
                        "registration_code": rec["esic_code"],
                        "effective_from": today_str,
                        "status": "Active",
                        "has_portal_login": 1 if rec.get("esic_login_ref") else 0,
                        "portal_reference_label": "Mapped Employer Login" if rec.get("esic_login_ref") else "",
                        "source_legacy_column": reg_source_cols.get("esic_code", ""),
                    },
                )
            if rec.get("dsc_signatory") and rec.get("dsc_expiry_date"):
                est_doc.append(
                    "signatory_dscs",
                    {
                        "signatory_name": rec["dsc_signatory"],
                        "dsc_holder_name": rec["dsc_signatory"],
                        "expiry_date": rec["dsc_expiry_date"],
                        "renewal_status": "Active",
                    },
                )
            est_doc.insert(ignore_permissions=True)

            # Create independent service subscriptions for PF / ESIC codes present
            for svc_code, field_key in (("PF", "pf_code"), ("ESIC", "esic_code")):
                if rec.get(field_key) and frappe.db.exists("Compliance Service Type", svc_code):
                    frappe.get_doc(
                        {
                            "doctype": "Compliance Service Subscription",
                            "consultancy_company": batch.consultancy_company,
                            "establishment": est_doc.name,
                            "service_type": svc_code,
                            "registration_code_ref": rec[field_key],
                            "effective_from": today_str,
                            "status": "Active",
                            "assigned_processor": est_doc.assigned_processor,
                        }
                    ).insert(ignore_permissions=True)

            imported += 1
        except Exception as exc:
            row_errors.append({"row": idx, "errors": [str(exc)]})

    batch.imported_rows = imported
    batch.error_rows = len(row_errors)
    batch.validation_errors_json = json.dumps(row_errors, indent=2)
    batch.status = "Committed" if imported > 0 else "Failed"
    batch.committed_by = frappe.session.user
    batch.committed_on = now_datetime()
    batch.save(ignore_permissions=True)

    return {
        "batch": batch.name,
        "status": batch.status,
        "imported_rows": imported,
        "error_rows": len(row_errors),
        "errors": row_errors[:50],
    }
