"""Phase 2 Statutory Engine: Member/wage intake, rule calculation, PF ECR / ESIC CSV output & official challan tracking."""

from __future__ import annotations

import csv
import io
import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import (
    assert_establishment_access,
    get_accessible_establishments,
)


def _round_inr(val: float) -> float:
    return float(round(flt(val)))


def _calculate_lines(job_doc, rule: dict) -> dict:
    service = (job_doc.service_type or "").upper()
    ceiling = flt(rule.get("wage_ceiling"))
    ee_pct = flt(rule.get("employee_rate_pct"))
    er_epf_pct = flt(rule.get("employer_epf_rate_pct"))
    er_eps_pct = flt(rule.get("employer_eps_rate_pct"))
    edli_pct = flt(rule.get("edli_rate_pct"))
    admin_pct = flt(rule.get("admin_charge_rate_pct"))
    min_admin = flt(rule.get("min_admin_charge"))

    tot_gross = tot_stat = tot_ee = tot_er_epf = tot_er_eps = tot_edli = tot_admin = 0.0

    for row in job_doc.members or []:
        gross = flt(row.gross_wages)
        tot_gross += gross

        if service == "PF":
            epf_w = min(gross, ceiling) if ceiling > 0 else gross
            eps_w = min(gross, ceiling) if ceiling > 0 else gross
            edli_w = min(gross, ceiling) if ceiling > 0 else gross
            ee = _round_inr(epf_w * ee_pct / 100.0)
            eps = _round_inr(eps_w * er_eps_pct / 100.0)
            # EPF employer share balances total 12% split cleanly
            er_epf = _round_inr(epf_w * (er_epf_pct + er_eps_pct) / 100.0) - eps if er_eps_pct > 0 else _round_inr(epf_w * er_epf_pct / 100.0)
            edli = _round_inr(edli_w * edli_pct / 100.0)
            admin = _round_inr(epf_w * admin_pct / 100.0)
            row.epf_wages = epf_w
            row.eps_wages = eps_w
            row.edli_wages = edli_w
            row.ee_share = ee
            row.er_epf_share = max(0.0, er_epf)
            row.er_eps_share = eps
            row.edli_contrib = edli
            row.admin_share = admin
            row.total_contrib = ee + row.er_epf_share + eps + edli + admin
            tot_stat += epf_w
            tot_ee += ee
            tot_er_epf += row.er_epf_share
            tot_er_eps += eps
            tot_edli += edli
            tot_admin += admin
        else:
            # ESIC: eligible when gross <= wage_ceiling
            eligible = ceiling <= 0 or gross <= ceiling
            w = gross if eligible else 0.0
            ee = _round_inr(w * ee_pct / 100.0)
            er = _round_inr(w * er_epf_pct / 100.0)
            row.epf_wages = w
            row.eps_wages = 0.0
            row.edli_wages = 0.0
            row.ee_share = ee
            row.er_epf_share = er
            row.er_eps_share = 0.0
            row.edli_contrib = 0.0
            row.admin_share = 0.0
            row.total_contrib = ee + er
            if not eligible and not row.remarks:
                row.remarks = f"Above ESIC ceiling ({int(ceiling)})"
            tot_stat += w
            tot_ee += ee
            tot_er_epf += er

    if service == "PF" and (job_doc.members or []) and min_admin > 0 and tot_admin < min_admin:
        tot_admin = min_admin

    total_challan = tot_ee + tot_er_epf + tot_er_eps + tot_edli + tot_admin
    return {
        "member_count": len(job_doc.members or []),
        "total_gross_wages": round(tot_gross, 2),
        "total_statutory_wages": round(tot_stat, 2),
        "total_employee_share": round(tot_ee, 2),
        "total_employer_epf": round(tot_er_epf, 2),
        "total_employer_eps": round(tot_er_eps, 2),
        "total_edli": round(tot_edli, 2),
        "total_admin_charges": round(tot_admin, 2),
        "total_challan_amount": round(total_challan, 2),
    }


@frappe.whitelist()
def get_statutory_overview() -> dict:
    accessible = get_accessible_establishments()
    jf: dict = {}
    if accessible is not None:
        jf["establishment"] = ["in", accessible] if accessible else ["in", ["__NONE__"]]
    jobs = frappe.get_all(
        "Compliance Job",
        filters=jf,
        fields=[
            "name", "establishment", "customer", "monthly_tracker", "service_type",
            "period", "rule_set", "status", "challan_due_date", "member_count",
            "total_gross_wages", "total_employee_share", "total_employer_epf",
            "total_employer_eps", "total_edli", "total_admin_charges",
            "total_challan_amount", "challan_status", "trrn_or_challan_no",
            "paid_amount", "ecr_or_return_filename", "filing_evidence",
        ],
        order_by="modified desc",
        limit=200,
    )
    est_ids = list({j.establishment for j in jobs if j.establishment})
    est_names = {}
    if est_ids:
        for e in frappe.get_all("Compliance Establishment", filters={"name": ["in", est_ids]}, fields=["name", "establishment_name"]):
            est_names[e.name] = e.establishment_name
    for j in jobs:
        j["establishment_name"] = est_names.get(j.establishment, j.establishment)

    rules = frappe.get_all(
        "Statutory Rule Set",
        fields=[
            "name", "rule_code", "service_type", "is_active", "effective_from",
            "wage_ceiling", "employee_rate_pct", "employer_epf_rate_pct",
            "employer_eps_rate_pct", "edli_rate_pct", "admin_charge_rate_pct",
            "min_admin_charge", "due_day_of_month",
        ],
        order_by="service_type asc, rule_code asc",
    )
    return {"jobs": jobs, "rules": rules}


@frappe.whitelist()
def get_job_detail(job_name: str) -> dict:
    doc = frappe.get_doc("Compliance Job", job_name)
    assert_establishment_access(doc.establishment)
    return doc.as_dict()


@frappe.whitelist()
def create_or_calculate_job(
    establishment: str,
    service_type: str,
    period: str,
    members: list[dict] | str,
    rule_set: str | None = None,
    monthly_tracker: str | None = None,
    job_name: str | None = None,
) -> dict:
    assert_establishment_access(establishment)
    if isinstance(members, str):
        members = json.loads(members)
    if not rule_set:
        rule_set = frappe.db.get_value(
            "Statutory Rule Set",
            {"service_type": service_type, "is_active": 1},
            "name",
            order_by="effective_from desc",
        )
    if not rule_set:
        frappe.throw(_("No active Statutory Rule Set found for service {0}.").format(service_type))

    if job_name and frappe.db.exists("Compliance Job", job_name):
        doc = frappe.get_doc("Compliance Job", job_name)
        doc.set("members", [])
    else:
        est = frappe.db.get_value("Compliance Establishment", establishment, ["consultancy_company", "customer"], as_dict=True)
        doc = frappe.get_doc(
            {
                "doctype": "Compliance Job",
                "consultancy_company": est.consultancy_company,
                "establishment": establishment,
                "customer": est.customer,
                "monthly_tracker": monthly_tracker,
                "service_type": service_type,
                "period": period,
                "rule_set": rule_set,
                "status": "Wages Loaded",
            }
        )

    for m in members or []:
        if not (m.get("member_name") and m.get("member_uan_or_ip")):
            continue
        doc.append(
            "members",
            {
                "member_uan_or_ip": str(m["member_uan_or_ip"]).strip(),
                "member_name": str(m["member_name"]).strip(),
                "gross_wages": flt(m.get("gross_wages")),
                "ncp_days": cint(m.get("ncp_days")),
            },
        )

    rule = frappe.db.get_value(
        "Statutory Rule Set",
        rule_set,
        [
            "wage_ceiling", "employee_rate_pct", "employer_epf_rate_pct",
            "employer_eps_rate_pct", "edli_rate_pct", "admin_charge_rate_pct", "min_admin_charge",
        ],
        as_dict=True,
    )
    totals = _calculate_lines(doc, rule)
    for k, v in totals.items():
        doc.set(k, v)
    doc.status = "Calculated"
    doc.save(ignore_permissions=True)
    return doc.as_dict()


@frappe.whitelist()
def generate_ecr_output(job_name: str) -> dict:
    """Generate EPFO #~# ECR text file (PF) or CSV return (ESIC)."""
    doc = frappe.get_doc("Compliance Job", job_name)
    assert_establishment_access(doc.establishment)
    if not doc.members:
        frappe.throw(_("Add member wage lines and calculate before generating output."))

    if doc.service_type == "PF":
        lines = []
        for r in doc.members:
            lines.append(
                "#~#".join(
                    [
                        str(r.member_uan_or_ip),
                        str(r.member_name),
                        str(int(round(flt(r.gross_wages)))),
                        str(int(round(flt(r.epf_wages)))),
                        str(int(round(flt(r.eps_wages)))),
                        str(int(round(flt(r.edli_wages)))),
                        str(int(round(flt(r.ee_share)))),
                        str(int(round(flt(r.er_eps_share)))),
                        str(int(round(flt(r.er_epf_share)))),
                        str(cint(r.ncp_days)),
                        "0",
                    ]
                )
            )
        content = "\n".join(lines)
        filename = f"PF_ECR_{doc.establishment}_{doc.period}.txt"
    else:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["IP Number", "IP Name", "Gross Wages", "Eligible Wages", "Employee Share", "Employer Share", "Total", "Remarks"])
        for r in doc.members:
            w.writerow([r.member_uan_or_ip, r.member_name, r.gross_wages, r.epf_wages, r.ee_share, r.er_epf_share, r.total_contrib, r.remarks or ""])
        content = buf.getvalue()
        filename = f"ESIC_RETURN_{doc.establishment}_{doc.period}.csv"

    doc.ecr_or_return_filename = filename
    doc.ecr_content_preview = content
    doc.generated_on = now_datetime()
    doc.status = "ECR / Return Generated"
    doc.challan_status = "Generated"
    doc.save(ignore_permissions=True)
    return {"job": doc.name, "filename": filename, "content": content, "status": doc.status}


@frappe.whitelist()
def update_job_filing(
    job_name: str,
    trrn_or_challan_no: str | None = None,
    filing_ack_ref: str | None = None,
    paid_amount: float = 0,
    official_challan_date: str | None = None,
    challan_status: str = "Paid",
    filing_evidence: str | None = None,
) -> dict:
    doc = frappe.get_doc("Compliance Job", job_name)
    assert_establishment_access(doc.establishment)
    if trrn_or_challan_no is not None:
        doc.trrn_or_challan_no = trrn_or_challan_no
    if filing_ack_ref is not None:
        doc.filing_ack_ref = filing_ack_ref
    if filing_evidence is not None:
        doc.filing_evidence = filing_evidence
    if official_challan_date:
        doc.official_challan_date = official_challan_date
    elif challan_status in ("Paid", "Verified") and not doc.official_challan_date:
        doc.official_challan_date = nowdate()
    doc.paid_amount = flt(paid_amount) or flt(doc.total_challan_amount)
    doc.challan_status = challan_status
    doc.status = "Reconciled" if challan_status == "Verified" else ("Challan Paid" if challan_status == "Paid" else "Filed")
    doc.save(ignore_permissions=True)
    return {"job": doc.name, "status": doc.status, "challan_status": doc.challan_status, "trrn_or_challan_no": doc.trrn_or_challan_no}
