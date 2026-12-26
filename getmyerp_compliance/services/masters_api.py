"""Whitelisted APIs for Customers, Contacts, Follow-ups, Subscriptions, and Masters/Rules in the Vue 3 UI."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint, flt

from getmyerp_compliance.getmyerp_compliance.permissions import (
    assert_establishment_access,
    assert_manager,
    get_accessible_establishments,
)


def _as_dict(val) -> dict:
    if isinstance(val, str):
        return json.loads(val)
    return dict(val or {})


# ---------------------------------------------------------------------------
# Customers (ERPNext core, reused non-destructively)
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_customers() -> list[dict]:
    customers = frappe.get_all(
        "Customer",
        fields=[
            "name", "customer_name", "customer_type", "customer_group",
            "territory", "disabled", "mobile_no", "email_id", "tax_id",
        ],
        order_by="customer_name asc",
        limit=500,
    )
    est_counts = {}
    accessible = get_accessible_establishments()
    ef = {}
    if accessible is not None:
        ef["name"] = ["in", accessible] if accessible else ["in", ["__NONE__"]]
    for e in frappe.get_all("Compliance Establishment", filters=ef, fields=["customer"]):
        if e.customer:
            est_counts[e.customer] = est_counts.get(e.customer, 0) + 1
    for c in customers:
        c["establishment_count"] = est_counts.get(c.name, 0)
    return customers


@frappe.whitelist()
def create_customer(payload: dict | str) -> dict:
    data = _as_dict(payload)
    cust_name = (data.get("customer_name") or "").strip()
    if not cust_name:
        frappe.throw(_("Customer Name is required."))

    if frappe.db.exists("Customer", cust_name):
        frappe.throw(_("Customer '{0}' already exists.").format(cust_name))

    customer_group = (
        data.get("customer_group")
        or frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
        or "All Customer Groups"
    )
    territory = (
        data.get("territory")
        or frappe.db.get_value("Territory", {"is_group": 0}, "name")
        or "All Territories"
    )

    doc = frappe.get_doc(
        {
            "doctype": "Customer",
            "customer_name": cust_name,
            "customer_type": data.get("customer_type") or "Company",
            "customer_group": customer_group,
            "territory": territory,
            "tax_id": data.get("tax_id") or "",
            "mobile_no": data.get("mobile_no") or "",
            "email_id": data.get("email_id") or "",
            "disabled": cint(data.get("disabled")),
        }
    )
    doc.insert(ignore_permissions=False)
    return {
        "name": doc.name,
        "customer_name": doc.customer_name,
        "customer_type": doc.customer_type,
        "customer_group": doc.customer_group,
        "territory": doc.territory,
        "mobile_no": doc.mobile_no,
        "email_id": doc.email_id,
        "tax_id": doc.tax_id,
        "disabled": doc.disabled,
        "establishment_count": 0,
    }


@frappe.whitelist()
def update_customer(name: str, payload: dict | str) -> dict:
    data = _as_dict(payload)
    doc = frappe.get_doc("Customer", name)
    for k in ("customer_name", "customer_type", "customer_group", "territory", "tax_id", "mobile_no", "email_id", "disabled"):
        if k in data:
            doc.set(k, data[k])
    doc.save(ignore_permissions=False)
    return doc.as_dict()


# ---------------------------------------------------------------------------
# Contacts (reused ERPNext Contact)
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_contacts() -> list[dict]:
    contacts = frappe.get_all(
        "Contact",
        fields=["name", "first_name", "last_name", "full_name", "designation", "company_name", "email_id", "mobile_no", "phone"],
        order_by="modified desc",
        limit=300,
    )
    links_map: dict[str, list[str]] = {}
    if contacts:
        for dl in frappe.get_all(
            "Dynamic Link",
            filters={"parenttype": "Contact", "parent": ["in", [c.name for c in contacts]], "link_doctype": "Customer"},
            fields=["parent", "link_name"],
        ):
            links_map.setdefault(dl.parent, []).append(dl.link_name)
    for c in contacts:
        c["linked_customers"] = ", ".join(links_map.get(c.name, []))
    return contacts


@frappe.whitelist()
def create_contact(payload: dict | str) -> dict:
    data = _as_dict(payload)
    first_name = (data.get("first_name") or "").strip()
    if not first_name:
        frappe.throw(_("First Name is required."))

    doc = frappe.get_doc(
        {
            "doctype": "Contact",
            "first_name": first_name,
            "last_name": (data.get("last_name") or "").strip(),
            "designation": (data.get("designation") or "").strip(),
            "company_name": (data.get("company_name") or "").strip(),
        }
    )
    email = (data.get("email_id") or "").strip()
    if email:
        doc.append("email_ids", {"email_id": email, "is_primary": 1})
    phone = (data.get("mobile_no") or "").strip()
    if phone:
        doc.append("phone_nos", {"phone": phone, "is_primary_mobile_no": 1})
    customer = (data.get("customer") or "").strip()
    if customer and frappe.db.exists("Customer", customer):
        doc.append("links", {"link_doctype": "Customer", "link_name": customer})
    doc.insert(ignore_permissions=False)
    return {
        "name": doc.name,
        "full_name": doc.full_name or first_name,
        "designation": doc.designation,
        "company_name": doc.company_name,
        "email_id": email,
        "mobile_no": phone,
        "linked_customers": customer,
    }


# ---------------------------------------------------------------------------
# Global Follow-ups / Interactions
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_all_interactions(filters: dict | str | None = None) -> list[dict]:
    f = _as_dict(filters) if filters else {}
    accessible = get_accessible_establishments()
    q: dict = {}
    if accessible is not None:
        if not accessible:
            return []
        q["establishment"] = ["in", accessible]
    if f.get("establishment"):
        assert_establishment_access(f["establishment"])
        q["establishment"] = f["establishment"]
    if f.get("interaction_type"):
        q["interaction_type"] = f["interaction_type"]
    if cint(f.get("only_deferrals")):
        q["is_client_deferral"] = 1

    rows = frappe.get_all(
        "CRM Interaction",
        filters=q,
        fields=[
            "name", "establishment", "customer", "monthly_tracker", "service_type",
            "interaction_type", "direction", "interaction_on", "summary", "details",
            "outcome", "is_client_deferral", "next_action", "next_follow_up_date", "assigned_to",
            "evidence_attachment",
        ],
        order_by="interaction_on desc",
        limit=300,
    )
    est_ids = list({r.establishment for r in rows if r.establishment})
    est_names = {}
    if est_ids:
        for e in frappe.get_all("Compliance Establishment", filters={"name": ["in", est_ids]}, fields=["name", "establishment_name"]):
            est_names[e.name] = e.establishment_name
    for r in rows:
        r["establishment_name"] = est_names.get(r.establishment, r.establishment)
    return rows


@frappe.whitelist()
def set_interaction_proof(interaction_name: str, evidence_attachment: str) -> dict:
    doc = frappe.get_doc("CRM Interaction", interaction_name)
    assert_establishment_access(doc.establishment)
    doc.evidence_attachment = evidence_attachment
    doc.save(ignore_permissions=True)
    return {"name": doc.name, "evidence_attachment": doc.evidence_attachment}


# ---------------------------------------------------------------------------
# Global Service Subscriptions
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_all_subscriptions(filters: dict | str | None = None) -> list[dict]:
    f = _as_dict(filters) if filters else {}
    accessible = get_accessible_establishments()
    q: dict = {}
    if accessible is not None:
        if not accessible:
            return []
        q["establishment"] = ["in", accessible]
    if f.get("service_type"):
        q["service_type"] = f["service_type"]
    if f.get("status"):
        q["status"] = f["status"]

    rows = frappe.get_all(
        "Compliance Service Subscription",
        filters=q,
        fields=[
            "name", "establishment", "customer", "service_type", "registration_code_ref",
            "frequency", "effective_from", "effective_to", "status",
            "assigned_processor", "backup_processor", "auto_generate_tracker", "target_day_of_month",
        ],
        order_by="modified desc",
        limit=400,
    )
    est_ids = list({r.establishment for r in rows if r.establishment})
    est_names = {}
    if est_ids:
        for e in frappe.get_all("Compliance Establishment", filters={"name": ["in", est_ids]}, fields=["name", "establishment_name"]):
            est_names[e.name] = e.establishment_name
    for r in rows:
        r["establishment_name"] = est_names.get(r.establishment, r.establishment)
    return rows


@frappe.whitelist()
def update_subscription_status(name: str, status: str) -> dict:
    assert_manager()
    if status not in ("Active", "Paused", "Ended"):
        frappe.throw(_("Invalid subscription status: {0}").format(status))
    doc = frappe.get_doc("Compliance Service Subscription", name)
    doc.status = status
    doc.save(ignore_permissions=False)
    return {"name": doc.name, "status": doc.status}


# ---------------------------------------------------------------------------
# Masters & Rules (Service Types, Statutory Rule Sets, Storage Policies, Users)
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_masters_overview() -> dict:
    service_types = frappe.get_all(
        "Compliance Service Type",
        fields=["name", "service_code", "service_name", "is_phase_1_active", "default_frequency", "default_target_day", "color_badge", "sort_order", "description"],
        order_by="sort_order asc, service_code asc",
    )
    rule_sets = frappe.get_all(
        "Statutory Rule Set",
        fields=[
            "name", "rule_code", "service_type", "is_active", "effective_from",
            "wage_ceiling", "employee_rate_pct", "employer_epf_rate_pct",
            "employer_eps_rate_pct", "edli_rate_pct", "admin_charge_rate_pct",
            "min_admin_charge", "due_day_of_month", "notes",
        ],
        order_by="service_type asc, rule_code asc",
    )
    storage_policies = frappe.get_all(
        "Document Storage Policy",
        fields=["name", "policy_name", "is_default", "provider", "visibility", "retention_days", "max_file_size_mb", "allowed_extensions", "onedrive_tenant_configured", "notes"],
        order_by="is_default desc, policy_name asc",
    )
    users = frappe.get_all(
        "User",
        filters={"enabled": 1, "user_type": "System User"},
        fields=["name", "full_name", "email", "enabled"],
        order_by="full_name asc",
        limit=200,
    )
    for u in users:
        u["roles"] = frappe.get_roles(u.name)

    customer_groups = frappe.get_all("Customer Group", filters={"is_group": 0}, pluck="name", limit=100)
    territories = frappe.get_all("Territory", filters={"is_group": 0}, pluck="name", limit=100)
    companies = frappe.get_all("Company", pluck="name", limit=50)

    return {
        "service_types": service_types,
        "rule_sets": rule_sets,
        "storage_policies": storage_policies,
        "users": users,
        "customer_groups": customer_groups,
        "territories": territories,
        "companies": companies,
    }


@frappe.whitelist()
def save_service_type(payload: dict | str) -> dict:
    assert_manager()
    data = _as_dict(payload)
    code = (data.get("service_code") or "").strip().upper()
    if not code or not data.get("service_name"):
        frappe.throw(_("Service Code and Service Name are required."))
    if frappe.db.exists("Compliance Service Type", code):
        doc = frappe.get_doc("Compliance Service Type", code)
    else:
        doc = frappe.new_doc("Compliance Service Type")
        doc.service_code = code
    for k in ("service_name", "is_phase_1_active", "default_frequency", "default_target_day", "color_badge", "sort_order", "description"):
        if k in data:
            doc.set(k, data[k])
    doc.save(ignore_permissions=True)
    return doc.as_dict()


@frappe.whitelist()
def save_statutory_rule(payload: dict | str) -> dict:
    assert_manager()
    data = _as_dict(payload)
    code = (data.get("rule_code") or "").strip().upper()
    if not code or not data.get("service_type"):
        frappe.throw(_("Rule Code and Service Type are required."))
    if frappe.db.exists("Statutory Rule Set", code):
        doc = frappe.get_doc("Statutory Rule Set", code)
    else:
        doc = frappe.new_doc("Statutory Rule Set")
        doc.rule_code = code
    for k in (
        "service_type", "is_active", "effective_from", "wage_ceiling",
        "employee_rate_pct", "employer_epf_rate_pct", "employer_eps_rate_pct",
        "edli_rate_pct", "admin_charge_rate_pct", "min_admin_charge", "due_day_of_month", "notes",
    ):
        if k in data:
            doc.set(k, flt(data[k]) if k.endswith("_pct") or k in ("wage_ceiling", "min_admin_charge") else data[k])
    doc.save(ignore_permissions=True)
    return doc.as_dict()


@frappe.whitelist()
def create_ops_user(email: str, first_name: str, last_name: str = "", role: str = "Compliance Processor") -> dict:
    assert_manager()
    email = (email or "").strip().lower()
    if not email or not first_name:
        frappe.throw(_("Email and First Name are required."))
    if frappe.db.exists("User", email):
        frappe.throw(_("User '{0}' already exists.").format(email))
    allowed_roles = {"Compliance Processor", "Compliance Manager", "Compliance Auditor", "Compliance Owner"}
    if role not in allowed_roles:
        role = "Compliance Processor"
    doc = frappe.get_doc(
        {
            "doctype": "User",
            "email": email,
            "first_name": first_name.strip(),
            "last_name": last_name.strip(),
            "enabled": 1,
            "send_welcome_email": 0,
            "roles": [{"role": role}],
        }
    )
    doc.insert(ignore_permissions=True)
    return {"name": doc.name, "full_name": doc.full_name, "email": doc.email, "roles": [role]}
