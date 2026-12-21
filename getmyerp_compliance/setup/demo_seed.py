"""Optional sanitized pilot cohort seed helper for client demos and UAT.

Usage on Frappe bench:
    bench --site <your-site> execute getmyerp_compliance.setup.demo_seed.load_sanitized_pilot_data --kwargs '{"cohort_size": 20}'
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, cint, nowdate

from getmyerp_compliance.services.tracker_scheduler import generate_monthly_trackers

DEMO_TEAM = [
    ("asha.demo@getmyerp.local", "Asha", "Patel"),
    ("rohan.demo@getmyerp.local", "Rohan", "Deshmukh"),
    ("neha.demo@getmyerp.local", "Neha", "Rao"),
    ("meera.demo@getmyerp.local", "Meera", "Kulkarni"),
    ("kiran.demo@getmyerp.local", "Kiran", "Joshi"),
    ("sonal.demo@getmyerp.local", "Sonal", "Nair"),
]


def _ensure_demo_users() -> list[str]:
    users = []
    for email, first, last in DEMO_TEAM:
        if not frappe.db.exists("User", email):
            u = frappe.get_doc(
                {
                    "doctype": "User",
                    "email": email,
                    "first_name": first,
                    "last_name": last,
                    "send_welcome_email": 0,
                    "roles": [{"role": "Compliance Processor"}],
                }
            )
            u.insert(ignore_permissions=True)
        users.append(email)
    return users


def _ensure_customer(name: str) -> str:
    if frappe.db.exists("Customer", name):
        return name
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
    frappe.get_doc(
        {
            "doctype": "Customer",
            "customer_name": name,
            "customer_type": "Company",
            "customer_group": cg,
            "territory": terr,
        }
    ).insert(ignore_permissions=True)
    return name


@frappe.whitelist()
def load_sanitized_pilot_data(cohort_size: int | None = None, period: str = "2026-11") -> dict:
    """Create a configurable sanitized pilot cohort (default reads GetmyERP Compliance Settings)."""
    frappe.only_for(["System Manager", "Compliance Owner"])
    if cohort_size is None:
        cohort_size = cint(
            frappe.db.get_single_value("GetmyERP Compliance Settings", "pilot_cohort_size") or 20
        )
    cohort_size = max(3, min(cint(cohort_size), 50))

    company = (
        frappe.db.get_single_value("GetmyERP Compliance Settings", "default_consultancy_company")
        or frappe.db.get_single_value("Global Defaults", "default_company")
    )
    if not company:
        frappe.throw("Set a Default Consultancy Company in GetmyERP Compliance Settings first.")

    team = _ensure_demo_users()
    today = nowdate()
    created_ests = []

    # Showcase 1 Customer -> 3 Establishments (UAT Gate #1)
    multi_cust = _ensure_customer("Apex Components Group (DEMO)")
    specs = [
        ("Apex Components - Plant 1 (DEMO)", multi_cust, "HQ", ["PF", "ESIC"], "CA Referred", "Meridian Advisory", "Client", "Via CA", 5),
        ("Apex Components - Plant 2 (DEMO)", multi_cust, "Branch B", ["PF"], "CA Referred", "Meridian Advisory", "CA", "Via CA", 12),
        ("Apex Components - Depot (DEMO)", multi_cust, "Depot", ["ESIC"], "Direct", "", "Client", "Client Direct", 25),
    ]

    for i in range(cohort_size - len(specs)):
        idx = i + 1
        cust = _ensure_customer(f"Pilot Client {idx:02d} (DEMO)")
        svcs = ["PF", "ESIC"] if idx % 3 == 0 else (["PF"] if idx % 2 == 0 else ["ESIC"])
        is_ca = idx % 4 == 0
        specs.append(
            (
                f"Pilot Establishment {idx:02d} (DEMO)",
                cust,
                "Main Unit",
                svcs,
                "CA Referred" if is_ca else "Direct",
                "Kulkarni & Associates" if is_ca else "",
                "CA" if idx % 8 == 0 else "Client",
                "Via CA" if is_ca else "Client Direct",
                [6, 14, 27, 65, 120][idx % 5],
            )
        )

    for idx, (ename, cust, branch, svcs, cat, ref, bill_to, send_via, dsc_days) in enumerate(specs):
        existing = frappe.db.get_value("Compliance Establishment", {"establishment_name": ename}, "name")
        if existing:
            created_ests.append(existing)
            continue
        owner = team[idx % len(team)]
        backup = team[(idx + 1) % len(team)]
        est = frappe.get_doc(
            {
                "doctype": "Compliance Establishment",
                "consultancy_company": company,
                "customer": cust,
                "establishment_name": ename,
                "branch_name": branch,
                "status": "Active",
                "is_pilot_cohort": 1,
                "active_member_count": 20 + (idx * 5),
                "assigned_processor": owner,
                "backup_processor": backup,
                "client_category": cat,
                "referred_by": ref,
                "invoice_bill_to": bill_to,
                "invoice_send_via": send_via,
                "ca_commission_model": "Percentage" if cat == "CA Referred" else "None",
                "ca_commission_rate_note": "10% demo metadata" if cat == "CA Referred" else "",
                "ca_commission_status": "Accrued" if cat == "CA Referred" else "Not Due",
                "legacy_external_id": f"DEMO-{idx + 1:03d}",
            }
        )
        for s in svcs:
            est.append(
                "registrations",
                {
                    "service_type": s,
                    "registration_code": f"{s}-DEMO-{idx + 1:03d}",
                    "effective_from": "2025-04-01",
                    "status": "Active",
                    "has_portal_login": 1,
                    "portal_reference_label": f"{s} Primary Login (No Secret)",
                },
            )
        est.append(
            "signatory_dscs",
            {
                "signatory_name": f"Director {idx + 1}",
                "dsc_holder_name": f"Director {idx + 1}",
                "dsc_class": "Class 3",
                "dsc_serial_masked": f"****{(idx + 1000)}",
                "expiry_date": add_days(today, dsc_days),
                "renewal_owner": owner,
                "renewal_status": "Active",
            },
        )
        est.insert(ignore_permissions=True)
        created_ests.append(est.name)

        for s in svcs:
            frappe.get_doc(
                {
                    "doctype": "Compliance Service Subscription",
                    "consultancy_company": company,
                    "establishment": est.name,
                    "service_type": s,
                    "registration_code_ref": f"{s}-DEMO-{idx + 1:03d}",
                    "effective_from": "2025-04-01",
                    "status": "Active",
                    "assigned_processor": owner,
                    "backup_processor": backup,
                }
            ).insert(ignore_permissions=True)

    gen = generate_monthly_trackers(period=period, consultancy_company=company)
    frappe.db.commit()
    return {
        "cohort_size": cohort_size,
        "establishments": len(created_ests),
        "trackers_generated": gen.get("created", 0),
        "period": period,
    }
