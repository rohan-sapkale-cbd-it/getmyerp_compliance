"""Idempotent installation and migration hooks for GetmyERP Compliance (Phase 1)."""

from __future__ import annotations

import frappe

COMPLIANCE_ROLES = [
    ("Compliance Owner", 1),
    ("Compliance Manager", 1),
    ("Compliance Processor", 1),
    ("Compliance Auditor", 1),
]

SERVICE_TYPES = [
    {
        "service_code": "PF",
        "service_name": "Provident Fund (EPF)",
        "is_phase_1_active": 1,
        "default_frequency": "Monthly",
        "default_target_day": 0,  # Never hard-code the 15th!
        "color_badge": "blue",
        "sort_order": 1,
        "description": "EPF monthly statutory compliance tracking (Phase 1 manual workflow).",
    },
    {
        "service_code": "ESIC",
        "service_name": "Employees' State Insurance (ESIC)",
        "is_phase_1_active": 1,
        "default_frequency": "Monthly",
        "default_target_day": 0,
        "color_badge": "green",
        "sort_order": 2,
        "description": "ESIC monthly statutory compliance tracking (Phase 1 manual workflow).",
    },
    {
        "service_code": "PT",
        "service_name": "Professional Tax (PT)",
        "is_phase_1_active": 0,
        "default_frequency": "Monthly",
        "default_target_day": 0,
        "color_badge": "orange",
        "sort_order": 3,
        "description": "Reserved for Phase 5 expansion.",
    },
    {
        "service_code": "LWF",
        "service_name": "Labour Welfare Fund (LWF)",
        "is_phase_1_active": 0,
        "default_frequency": "Half-Yearly",
        "default_target_day": 0,
        "color_badge": "purple",
        "sort_order": 4,
        "description": "Reserved for Phase 5 expansion.",
    },
    {
        "service_code": "TDS",
        "service_name": "TDS Statutory Filing",
        "is_phase_1_active": 0,
        "default_frequency": "Monthly",
        "default_target_day": 0,
        "color_badge": "grey",
        "sort_order": 5,
        "description": "Reserved for Phase 5 expansion.",
    },
]

STORAGE_POLICIES = [
    {
        "policy_name": "Managed Server Default",
        "is_default": 1,
        "provider": "Managed Server",
        "visibility": "Private Only",
        "retention_days": 2555,
        "max_file_size_mb": 25,
        "allowed_extensions": "pdf,xlsx,xls,csv,png,jpg,jpeg,doc,docx",
        "onedrive_tenant_configured": 0,
        "notes": "Phase 1 default: private Frappe File records hosted on CBD IT-managed server.",
    },
    {
        "policy_name": "OneDrive Future (Gated)",
        "is_default": 0,
        "provider": "OneDrive Future",
        "visibility": "Private Only",
        "retention_days": 2555,
        "max_file_size_mb": 25,
        "allowed_extensions": "pdf,xlsx,xls,csv,png,jpg,jpeg,doc,docx",
        "onedrive_tenant_configured": 0,
        "notes": "Reserved for future Microsoft 365 OneDrive OAuth/Graph connector. Raw share links prohibited.",
    },
]


def ensure_roles() -> None:
    for role_name, desk_access in COMPLIANCE_ROLES:
        if not frappe.db.exists("Role", role_name):
            frappe.get_doc(
                {
                    "doctype": "Role",
                    "role_name": role_name,
                    "desk_access": desk_access,
                }
            ).insert(ignore_permissions=True)


def seed_service_types() -> None:
    for spec in SERVICE_TYPES:
        if not frappe.db.exists("Compliance Service Type", spec["service_code"]):
            frappe.get_doc({"doctype": "Compliance Service Type", **spec}).insert(ignore_permissions=True)


def seed_storage_policies() -> None:
    for spec in STORAGE_POLICIES:
        if not frappe.db.exists("Document Storage Policy", spec["policy_name"]):
            frappe.get_doc({"doctype": "Document Storage Policy", **spec}).insert(ignore_permissions=True)


STATUTORY_RULE_SETS = [
    {
        "rule_code": "EPF-2026",
        "service_type": "PF",
        "is_active": 1,
        "effective_from": "2026-04-01",
        "wage_ceiling": 15000,
        "employee_rate_pct": 12.0,
        "employer_epf_rate_pct": 3.67,
        "employer_eps_rate_pct": 8.33,
        "edli_rate_pct": 0.50,
        "admin_charge_rate_pct": 0.50,
        "min_admin_charge": 500,
        "due_day_of_month": 15,
        "notes": "Seeded default configurable EPF statutory rule set. Verify before production filing.",
    },
    {
        "rule_code": "ESIC-2026",
        "service_type": "ESIC",
        "is_active": 1,
        "effective_from": "2026-04-01",
        "wage_ceiling": 21000,
        "employee_rate_pct": 0.75,
        "employer_epf_rate_pct": 3.25,
        "employer_eps_rate_pct": 0.0,
        "edli_rate_pct": 0.0,
        "admin_charge_rate_pct": 0.0,
        "min_admin_charge": 0,
        "due_day_of_month": 15,
        "notes": "Seeded default configurable ESIC statutory rule set. Verify before production filing.",
    },
]


def seed_statutory_rules() -> None:
    if not frappe.db.exists("DocType", "Statutory Rule Set"):
        return
    for spec in STATUTORY_RULE_SETS:
        if not frappe.db.exists("Statutory Rule Set", spec["rule_code"]):
            frappe.get_doc({"doctype": "Statutory Rule Set", **spec}).insert(ignore_permissions=True)


def seed_settings() -> None:
    if not frappe.db.exists("DocType", "GetmyERP Compliance Settings"):
        return
    settings = frappe.get_single("GetmyERP Compliance Settings")
    changed = False

    if not settings.default_consultancy_company:
        comp = frappe.db.get_single_value("Global Defaults", "default_company")
        if comp:
            settings.default_consultancy_company = comp
            changed = True

    if not settings.default_storage_policy and frappe.db.exists("Document Storage Policy", "Managed Server Default"):
        settings.default_storage_policy = "Managed Server Default"
        changed = True

    if not settings.pilot_cohort_size:
        settings.pilot_cohort_size = 20
        changed = True

    if not settings.operations_team_size_hint:
        settings.operations_team_size_hint = 6
        changed = True

    if not settings.dsc_alert_windows:
        settings.dsc_alert_windows = "30,15,7"
        changed = True

    if changed:
        settings.save(ignore_permissions=True)


def bootstrap() -> None:
    ensure_roles()
    seed_service_types()
    seed_storage_policies()
    seed_statutory_rules()
    seed_settings()


def after_install():
    bootstrap()
    frappe.db.commit()


def after_migrate():
    bootstrap()
    frappe.db.commit()


def setup_wizard_complete(args=None):
    bootstrap()
