"""Automated test suite covering Phase 1 UAT & release gates (Roadmap Section 12).

Run on Frappe bench:
    bench --site <your-site> run-tests --app getmyerp_compliance
"""

from __future__ import annotations

import json
import unittest

import frappe
from frappe.utils import add_days, nowdate

from getmyerp_compliance.services.command_center import get_command_center
from getmyerp_compliance.services.import_engine import _disambiguate_headers
from getmyerp_compliance.services.tracker_scheduler import generate_monthly_trackers, reassign_trackers


class TestGetmyERPComplianceUAT(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name", limit=1)[0]
        cls.cust = cls._ensure_customer("_Test Multi Est Customer")
        cls.u1 = cls._ensure_processor("_proc1@example.com")
        cls.u2 = cls._ensure_processor("_proc2@example.com")

    @staticmethod
    def _ensure_customer(name: str) -> str:
        if not frappe.db.exists("Customer", name):
            cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
            terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
            frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Company", "customer_group": cg, "territory": terr}).insert(ignore_permissions=True)
        return name

    @staticmethod
    def _ensure_processor(email: str) -> str:
        if not frappe.db.exists("User", email):
            frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0, "roles": [{"role": "Compliance Processor"}]}).insert(ignore_permissions=True)
        return email

    def test_01_one_customer_three_establishments(self):
        ests = []
        for idx in range(1, 4):
            e = frappe.get_doc(
                {
                    "doctype": "Compliance Establishment",
                    "consultancy_company": self.company,
                    "customer": self.cust,
                    "establishment_name": f"_Test Branch {idx}",
                    "status": "Active",
                    "assigned_processor": self.u1,
                    "registrations": [{"service_type": "PF", "registration_code": f"PF-T-{idx}", "effective_from": nowdate(), "status": "Active"}],
                }
            ).insert(ignore_permissions=True)
            ests.append(e.name)
        self.assertEqual(len(set(ests)), 3)

    def test_02_pf_esic_independent_and_scheduler_idempotent(self):
        est = frappe.get_doc(
            {
                "doctype": "Compliance Establishment",
                "consultancy_company": self.company,
                "customer": self.cust,
                "establishment_name": "_Test Dual Service Est",
                "status": "Active",
                "assigned_processor": self.u1,
            }
        ).insert(ignore_permissions=True)

        for svc in ("PF", "ESIC"):
            frappe.get_doc(
                {
                    "doctype": "Compliance Service Subscription",
                    "consultancy_company": self.company,
                    "establishment": est.name,
                    "service_type": svc,
                    "effective_from": "2026-01-01",
                    "status": "Active",
                    "assigned_processor": self.u1,
                }
            ).insert(ignore_permissions=True)

        r1 = generate_monthly_trackers(period="2026-10", consultancy_company=self.company)
        r2 = generate_monthly_trackers(period="2026-10", consultancy_company=self.company)
        self.assertGreaterEqual(r1["created"], 2)
        self.assertEqual(r2["created"], 0)

        trackers = frappe.get_all("CRM Monthly Tracker", filters={"establishment": est.name, "period": "2026-10"}, fields=["name", "service_type", "status"])
        self.assertEqual({t.service_type for t in trackers}, {"PF", "ESIC"})

    def test_03_blocked_requires_reason_followup_and_owner(self):
        est = frappe.get_doc(
            {
                "doctype": "Compliance Establishment",
                "consultancy_company": self.company,
                "customer": self.cust,
                "establishment_name": "_Test Blocked Rule Est",
                "status": "Active",
                "assigned_processor": self.u1,
            }
        ).insert(ignore_permissions=True)
        sub = frappe.get_doc(
            {
                "doctype": "Compliance Service Subscription",
                "consultancy_company": self.company,
                "establishment": est.name,
                "service_type": "PF",
                "effective_from": "2026-01-01",
                "status": "Active",
                "assigned_processor": self.u1,
            }
        ).insert(ignore_permissions=True)
        trk = frappe.get_doc(
            {
                "doctype": "CRM Monthly Tracker",
                "consultancy_company": self.company,
                "establishment": est.name,
                "subscription": sub.name,
                "service_type": "PF",
                "period": "2026-09",
                "assigned_to": self.u1,
                "status": "Blocked",
            }
        )
        with self.assertRaises(frappe.ValidationError):
            trk.insert(ignore_permissions=True)

    def test_04_bulk_reassignment_only_open_and_immutable_event(self):
        est = frappe.get_doc(
            {
                "doctype": "Compliance Establishment",
                "consultancy_company": self.company,
                "customer": self.cust,
                "establishment_name": "_Test Reassign Est",
                "status": "Active",
                "assigned_processor": self.u1,
            }
        ).insert(ignore_permissions=True)
        sub = frappe.get_doc(
            {
                "doctype": "Compliance Service Subscription",
                "consultancy_company": self.company,
                "establishment": est.name,
                "service_type": "ESIC",
                "effective_from": "2026-01-01",
                "status": "Active",
                "assigned_processor": self.u1,
            }
        ).insert(ignore_permissions=True)
        open_trk = frappe.get_doc(
            {
                "doctype": "CRM Monthly Tracker",
                "consultancy_company": self.company,
                "establishment": est.name,
                "subscription": sub.name,
                "service_type": "ESIC",
                "period": "2026-08",
                "assigned_to": self.u1,
                "status": "Awaiting List",
            }
        ).insert(ignore_permissions=True)

        res = reassign_trackers([open_trk.name], self.u2, "Planned leave handover", "Handover on Leave")
        self.assertEqual(res["reassigned_count"], 1)

        ev_name = res["moved"][0]["event"]
        ev = frappe.get_doc("CRM Assignment Event", ev_name)
        with self.assertRaises(frappe.ValidationError):
            ev.delete()

    def test_05_ambiguous_import_headers_detected(self):
        headers = ["Customer", "Establishment Name", "PF Code", "ESIC LOGIN ID", "ESIC LOGIN ID", "SARO"]
        unique_keys, ambiguous = _disambiguate_headers(headers)
        amb_keys = {a["column_key"] for a in ambiguous}
        self.assertIn("ESIC LOGIN ID #1", amb_keys)
        self.assertIn("ESIC LOGIN ID #2", amb_keys)
        self.assertIn("SARO", amb_keys)
        self.assertEqual(len(unique_keys), 6)

    def test_06_cross_establishment_access_denied_for_processor(self):
        est_other = frappe.get_doc(
            {
                "doctype": "Compliance Establishment",
                "consultancy_company": self.company,
                "customer": self.cust,
                "establishment_name": "_Test Private Est U2",
                "status": "Active",
                "assigned_processor": self.u2,
            }
        ).insert(ignore_permissions=True)

        prev_user = frappe.session.user
        try:
            frappe.set_user(self.u1)
            self.assertFalse(frappe.has_permission("Compliance Establishment", "read", est_other.name))
            cc = get_command_center({})
            visible = {r["establishment"] for r in cc.get("pending_worklist", [])}
            self.assertNotIn(est_other.name, visible)
        finally:
            frappe.set_user(prev_user)
