"""Server-side role, establishment, and consultancy_company permission enforcement."""

from __future__ import annotations

import frappe
from frappe import _

ADMIN_ROLES = {"System Manager", "Compliance Owner"}
MANAGER_ROLES = {"System Manager", "Compliance Owner", "Compliance Manager"}
AUDITOR_ROLES = {"Compliance Auditor"}


def _user_roles(user: str | None = None) -> set[str]:
    user = user or frappe.session.user
    return set(frappe.get_roles(user))


def is_compliance_admin(user: str | None = None) -> bool:
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    return bool(_user_roles(user) & ADMIN_ROLES)


def is_compliance_manager(user: str | None = None) -> bool:
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    return bool(_user_roles(user) & MANAGER_ROLES)


def is_compliance_auditor(user: str | None = None) -> bool:
    user = user or frappe.session.user
    return bool(_user_roles(user) & AUDITOR_ROLES)


def can_view_all_establishments(user: str | None = None) -> bool:
    """Admins, Managers, and Auditors have cross-establishment visibility (within allowed companies)."""
    user = user or frappe.session.user
    return is_compliance_manager(user) or is_compliance_auditor(user)


def get_allowed_companies(user: str | None = None) -> list[str]:
    """Return User Permission allowed companies if configured, else empty list (= unrestricted for managers)."""
    user = user or frappe.session.user
    if user == "Administrator":
        return []
    perms = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company"},
        pluck="for_value",
    )
    return [c for c in perms if c]


def get_accessible_establishments(user: str | None = None) -> list[str] | None:
    """
    Return list of Compliance Establishment names visible to user,
    or None if user can access all establishments (unrestricted company admin).
    """
    user = user or frappe.session.user
    companies = get_allowed_companies(user)

    if can_view_all_establishments(user):
        if not companies:
            return None
        return frappe.get_all(
            "Compliance Establishment",
            filters={"consultancy_company": ["in", companies]},
            pluck="name",
        )

    filters: dict = {}
    if companies:
        filters["consultancy_company"] = ["in", companies]

    # Processors see establishments where they are assigned, backup, or own an assigned tracker
    direct = set(
        frappe.get_all(
            "Compliance Establishment",
            filters={**filters, "assigned_processor": user},
            pluck="name",
        )
    )
    backup = set(
        frappe.get_all(
            "Compliance Establishment",
            filters={**filters, "backup_processor": user},
            pluck="name",
        )
    )
    tracked = set(
        frappe.get_all(
            "CRM Monthly Tracker",
            filters={"assigned_to": user, **({"consultancy_company": ["in", companies]} if companies else {})},
            pluck="establishment",
        )
    )
    return sorted((direct | backup | tracked) - {None, ""})


def assert_manager(user: str | None = None) -> None:
    if not is_compliance_manager(user):
        frappe.throw(_("Only Compliance Owner, Compliance Manager, or System Manager may perform this action."), frappe.PermissionError)


def assert_establishment_access(establishment: str, user: str | None = None) -> None:
    """Strictly block API/report/file access to establishments outside the user's scope."""
    user = user or frappe.session.user
    if not establishment:
        frappe.throw(_("Establishment is required."), frappe.PermissionError)
    accessible = get_accessible_establishments(user)
    if accessible is None:
        return
    if establishment not in accessible:
        frappe.throw(
            _("You do not have permission to access Establishment {0}.").format(establishment),
            frappe.PermissionError,
        )


def _company_sql_clause(table: str, user: str) -> str:
    companies = get_allowed_companies(user)
    if not companies:
        return ""
    escaped = ", ".join(frappe.db.escape(c) for c in companies)
    return f"`{table}`.`consultancy_company` IN ({escaped})"


# ---------------------------------------------------------------------------
# Frappe permission_query_conditions hooks
# ---------------------------------------------------------------------------

def establishment_query_conditions(user=None):
    user = user or frappe.session.user
    table = "tabCompliance Establishment"
    comp_clause = _company_sql_clause(table, user)
    if can_view_all_establishments(user):
        return comp_clause

    eu = frappe.db.escape(user)
    scope = (
        f"(`{table}`.`assigned_processor` = {eu} "
        f"OR `{table}`.`backup_processor` = {eu} "
        f"OR `{table}`.`name` IN ("
        f"SELECT DISTINCT `establishment` FROM `tabCRM Monthly Tracker` WHERE `assigned_to` = {eu}"
        f"))"
    )
    return f"({comp_clause} AND {scope})" if comp_clause else scope


def subscription_query_conditions(user=None):
    user = user or frappe.session.user
    table = "tabCompliance Service Subscription"
    comp_clause = _company_sql_clause(table, user)
    if can_view_all_establishments(user):
        return comp_clause

    eu = frappe.db.escape(user)
    est_list = get_accessible_establishments(user) or []
    parts = [f"`{table}`.`assigned_processor` = {eu}", f"`{table}`.`backup_processor` = {eu}"]
    if est_list:
        escaped_est = ", ".join(frappe.db.escape(e) for e in est_list)
        parts.append(f"`{table}`.`establishment` IN ({escaped_est})")
    scope = f"({' OR '.join(parts)})"
    return f"({comp_clause} AND {scope})" if comp_clause else scope


def tracker_query_conditions(user=None):
    user = user or frappe.session.user
    table = "tabCRM Monthly Tracker"
    comp_clause = _company_sql_clause(table, user)
    if can_view_all_establishments(user):
        return comp_clause

    eu = frappe.db.escape(user)
    est_list = get_accessible_establishments(user) or []
    parts = [f"`{table}`.`assigned_to` = {eu}", f"`{table}`.`backup_processor` = {eu}"]
    if est_list:
        escaped_est = ", ".join(frappe.db.escape(e) for e in est_list)
        parts.append(f"`{table}`.`establishment` IN ({escaped_est})")
    scope = f"({' OR '.join(parts)})"
    return f"({comp_clause} AND {scope})" if comp_clause else scope


def assignment_event_query_conditions(user=None):
    user = user or frappe.session.user
    table = "tabCRM Assignment Event"
    comp_clause = _company_sql_clause(table, user)
    if can_view_all_establishments(user):
        return comp_clause

    eu = frappe.db.escape(user)
    est_list = get_accessible_establishments(user) or []
    parts = [f"`{table}`.`from_user` = {eu}", f"`{table}`.`to_user` = {eu}"]
    if est_list:
        escaped_est = ", ".join(frappe.db.escape(e) for e in est_list)
        parts.append(f"`{table}`.`establishment` IN ({escaped_est})")
    scope = f"({' OR '.join(parts)})"
    return f"({comp_clause} AND {scope})" if comp_clause else scope


def interaction_query_conditions(user=None):
    user = user or frappe.session.user
    table = "tabCRM Interaction"
    comp_clause = _company_sql_clause(table, user)
    if can_view_all_establishments(user):
        return comp_clause

    eu = frappe.db.escape(user)
    est_list = get_accessible_establishments(user) or []
    parts = [f"`{table}`.`assigned_to` = {eu}", f"`{table}`.`owner` = {eu}"]
    if est_list:
        escaped_est = ", ".join(frappe.db.escape(e) for e in est_list)
        parts.append(f"`{table}`.`establishment` IN ({escaped_est})")
    scope = f"({' OR '.join(parts)})"
    return f"({comp_clause} AND {scope})" if comp_clause else scope


def alert_log_query_conditions(user=None):
    user = user or frappe.session.user
    table = "tabCRM Alert Log"
    comp_clause = _company_sql_clause(table, user)
    if can_view_all_establishments(user):
        return comp_clause

    eu = frappe.db.escape(user)
    scope = f"`{table}`.`recipient_user` = {eu}"
    return f"({comp_clause} AND {scope})" if comp_clause else scope


def import_batch_query_conditions(user=None):
    user = user or frappe.session.user
    if not can_view_all_establishments(user):
        return "1=0"
    return _company_sql_clause("tabCRM Import Batch", user)


# ---------------------------------------------------------------------------
# Frappe has_permission hooks
# ---------------------------------------------------------------------------

def _doc_company_allowed(doc, user: str) -> bool:
    companies = get_allowed_companies(user)
    if not companies:
        return True
    comp = getattr(doc, "consultancy_company", None)
    return (not comp) or (comp in companies)


def establishment_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    accessible = get_accessible_establishments(user) or []
    return doc.name in accessible


def subscription_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    accessible = get_accessible_establishments(user) or []
    return (
        getattr(doc, "assigned_processor", None) == user
        or getattr(doc, "backup_processor", None) == user
        or getattr(doc, "establishment", None) in accessible
    )


def tracker_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    accessible = get_accessible_establishments(user) or []
    return (
        getattr(doc, "assigned_to", None) == user
        or getattr(doc, "backup_processor", None) == user
        or getattr(doc, "establishment", None) in accessible
    )


def assignment_event_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    accessible = get_accessible_establishments(user) or []
    return (
        getattr(doc, "from_user", None) == user
        or getattr(doc, "to_user", None) == user
        or getattr(doc, "establishment", None) in accessible
    )


def interaction_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    accessible = get_accessible_establishments(user) or []
    return (
        getattr(doc, "assigned_to", None) == user
        or getattr(doc, "owner", None) == user
        or getattr(doc, "establishment", None) in accessible
    )


def alert_log_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    return getattr(doc, "recipient_user", None) == user


def import_batch_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    return False


def _est_scoped_query(table: str, user=None) -> str:
    user = user or frappe.session.user
    comp_clause = _company_sql_clause(table, user)
    if can_view_all_establishments(user):
        return comp_clause
    est_list = get_accessible_establishments(user) or []
    if not est_list:
        return "1=0"
    escaped = ", ".join(frappe.db.escape(e) for e in est_list)
    scope = f"`{table}`.`establishment` IN ({escaped})"
    return f"({comp_clause} AND {scope})" if comp_clause else scope


def _est_scoped_has_perm(doc, ptype="read", user=None) -> bool:
    user = user or frappe.session.user
    if not _doc_company_allowed(doc, user):
        return False
    if is_compliance_manager(user):
        return True
    if is_compliance_auditor(user):
        return ptype == "read"
    est_list = get_accessible_establishments(user) or []
    return getattr(doc, "establishment", None) in est_list


def compliance_job_query_conditions(user=None):
    return _est_scoped_query("tabCompliance Job", user)


def compliance_job_has_permission(doc, ptype="read", user=None):
    return _est_scoped_has_perm(doc, ptype, user)


def fund_entry_query_conditions(user=None):
    return _est_scoped_query("tabCompliance Fund Entry", user)


def fund_entry_has_permission(doc, ptype="read", user=None):
    return _est_scoped_has_perm(doc, ptype, user)


def billing_agreement_query_conditions(user=None):
    return _est_scoped_query("tabBilling Agreement", user)


def billing_agreement_has_permission(doc, ptype="read", user=None):
    return _est_scoped_has_perm(doc, ptype, user)


def ca_commission_query_conditions(user=None):
    return _est_scoped_query("tabCA Commission Entry", user)


def ca_commission_has_permission(doc, ptype="read", user=None):
    return _est_scoped_has_perm(doc, ptype, user)
