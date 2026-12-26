"""Phase 3 Finance Engine: Payment Entries, Fund Ledger (advances/shortfall), Billing Agreements, CA Commissions & Tally Outbox."""

from __future__ import annotations

from xml.sax.saxutils import escape as xml_escape

import frappe
from frappe import _
from frappe.utils import flt, now_datetime, nowdate

from getmyerp_compliance.getmyerp_compliance.permissions import (
    assert_establishment_access,
    assert_manager,
    get_accessible_establishments,
)

INFLOW_TYPES = {"Advance Received", "Client Recovery", "Fee Receipt"}


def _build_tally_xml(voucher_type: str, posting_date: str, party_ledger: str, contra_ledger: str, amount: float, narration: str) -> str:
    t_date = str(posting_date).replace("-", "")
    amt = f"{flt(amount):.2f}"
    return (
        f"<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>"
        f"<BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME></REQUESTDESC>"
        f"<REQUESTDATA><TALLYMESSAGE xmlns:UDF=\"TallyUDF\">"
        f"<VOUCHER VCHTYPE=\"{xml_escape(voucher_type)}\" ACTION=\"Create\">"
        f"<DATE>{t_date}</DATE><VOUCHERTYPENAME>{xml_escape(voucher_type)}</VOUCHERTYPENAME>"
        f"<NARRATION>{xml_escape(narration or '')}</NARRATION>"
        f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{xml_escape(party_ledger)}</LEDGERNAME>"
        f"<ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE><AMOUNT>-{amt}</AMOUNT></ALLLEDGERENTRIES.LIST>"
        f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{xml_escape(contra_ledger or 'Bank Account')}</LEDGERNAME>"
        f"<ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE><AMOUNT>{amt}</AMOUNT></ALLLEDGERENTRIES.LIST>"
        f"</VOUCHER></TALLYMESSAGE></REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"
    )


def _try_create_erpnext_payment_entry(fund_doc) -> tuple[str | None, str]:
    """Safely attempt creating a real ERPNext Payment Entry when Company accounts are configured."""
    if not frappe.db.exists("DocType", "Payment Entry"):
        return None, "ERPNext Payment Entry DocType not available on this site."
    if fund_doc.entry_type not in ("Advance Received", "Client Recovery", "Fee Receipt", "CA Commission Payout"):
        return None, "Tracked in Compliance Fund Ledger (non-party settlement entry)."

    pe_type = "Pay" if fund_doc.entry_type == "CA Commission Payout" else "Receive"
    party_type = "Supplier" if pe_type == "Pay" else "Customer"
    party = fund_doc.party_name or fund_doc.customer
    if not party or not frappe.db.exists(party_type, party):
        return None, f"ERPNext {party_type} '{party}' not found; saved in Compliance Fund Ledger only."

    company = fund_doc.consultancy_company
    bank_or_cash = frappe.db.get_value(
        "Account",
        {"company": company, "account_type": ["in", ["Bank", "Cash"]], "is_group": 0},
        "name",
    )
    if not bank_or_cash:
        return None, f"No Bank/Cash account configured for {company}; saved in Compliance Fund Ledger only."

    try:
        from erpnext.accounts.doctype.payment_entry.payment_entry import get_party_account

        party_acc = get_party_account(party_type, party, company)
        pe = frappe.get_doc(
            {
                "doctype": "Payment Entry",
                "payment_type": pe_type,
                "posting_date": fund_doc.posting_date,
                "company": company,
                "party_type": party_type,
                "party": party,
                "paid_from": bank_or_cash if pe_type == "Pay" else party_acc,
                "paid_to": party_acc if pe_type == "Pay" else bank_or_cash,
                "paid_amount": flt(fund_doc.amount),
                "received_amount": flt(fund_doc.amount),
                "reference_no": fund_doc.reference_no or fund_doc.name,
                "reference_date": fund_doc.reference_date or fund_doc.posting_date,
                "remarks": fund_doc.remarks or f"{fund_doc.entry_type} for {fund_doc.establishment}",
            }
        )
        pe.insert(ignore_permissions=True)
        return pe.name, f"Draft ERPNext Payment Entry {pe.name} created successfully."
    except Exception as exc:
        return None, f"Saved in Compliance Fund Ledger. ERPNext Payment Entry skipped: {str(exc)[:180]}"


def _sync_tracker_recovery_status(establishment: str, monthly_tracker: str | None = None):
    if not monthly_tracker or not frappe.db.exists("CRM Monthly Tracker", monthly_tracker):
        return
    entries = frappe.get_all(
        "Compliance Fund Entry",
        filters={"monthly_tracker": monthly_tracker, "status": "Posted"},
        fields=["entry_type", "amount"],
    )
    outflow = sum(flt(e.amount) for e in entries if e.entry_type == "Challan Paid (Consultant)")
    recovered = sum(flt(e.amount) for e in entries if e.entry_type in ("Client Recovery", "Advance Received"))
    if outflow <= 0 and recovered <= 0:
        return
    if recovered > outflow and outflow >= 0:
        rec_status = "Excess Held"
    elif outflow > 0 and recovered >= outflow:
        rec_status = "Recovered"
    elif recovered > 0:
        rec_status = "Partly Recovered"
    else:
        rec_status = "To Recover"
    frappe.db.set_value("CRM Monthly Tracker", monthly_tracker, "recovery_status", rec_status, update_modified=False)


def _queue_tally_voucher(fund_doc) -> str:
    vtype = "Receipt" if fund_doc.entry_type in INFLOW_TYPES else "Payment"
    party_ledger = (
        frappe.db.get_value("Billing Agreement", {"establishment": fund_doc.establishment, "status": "Active"}, "tally_ledger_name")
        or fund_doc.party_name
        or fund_doc.customer
        or fund_doc.establishment
    )
    contra = fund_doc.payment_mode or "Bank Account"
    narration = f"{fund_doc.entry_type} | {fund_doc.establishment} | Ref: {fund_doc.reference_no or '-'} | {fund_doc.remarks or ''}"
    xml = _build_tally_xml(vtype, str(fund_doc.posting_date), party_ledger, contra, fund_doc.amount, narration)
    tly = frappe.get_doc(
        {
            "doctype": "Tally Outbox Entry",
            "consultancy_company": fund_doc.consultancy_company,
            "voucher_type": vtype,
            "posting_date": fund_doc.posting_date,
            "status": "Pending Export",
            "party_ledger": party_ledger,
            "contra_ledger": contra,
            "amount": fund_doc.amount,
            "source_doctype": "Compliance Fund Entry",
            "source_name": fund_doc.name,
            "narration": narration,
            "payload_xml": xml,
        }
    )
    tly.insert(ignore_permissions=True)
    return tly.name


@frappe.whitelist()
def set_fund_entry_proof(entry_name: str, proof_attachment: str) -> dict:
    doc = frappe.get_doc("Compliance Fund Entry", entry_name)
    assert_establishment_access(doc.establishment)
    doc.proof_attachment = proof_attachment
    doc.save(ignore_permissions=True)
    return {"name": doc.name, "proof_attachment": doc.proof_attachment}


@frappe.whitelist()
def record_payment_entry(
    establishment: str,
    entry_type: str,
    amount: float,
    posting_date: str | None = None,
    payment_mode: str = "Bank Transfer / NEFT",
    party_type: str = "Customer",
    party_name: str | None = None,
    reference_no: str | None = None,
    reference_date: str | None = None,
    monthly_tracker: str | None = None,
    compliance_job: str | None = None,
    remarks: str | None = None,
    create_erpnext_pe: int | str = 1,
) -> dict:
    """Primary Phase 3 Payment Entry & Fund Ledger endpoint (also queues Tally voucher)."""
    assert_establishment_access(establishment)
    amt = flt(amount)
    if amt <= 0:
        frappe.throw(_("Amount must be greater than zero."))

    est = frappe.db.get_value(
        "Compliance Establishment",
        establishment,
        ["consultancy_company", "customer", "establishment_name"],
        as_dict=True,
    )
    if not est:
        frappe.throw(_("Establishment {0} not found.").format(establishment))

    doc = frappe.get_doc(
        {
            "doctype": "Compliance Fund Entry",
            "consultancy_company": est.consultancy_company,
            "establishment": establishment,
            "customer": est.customer,
            "monthly_tracker": monthly_tracker or None,
            "compliance_job": compliance_job or None,
            "entry_type": entry_type,
            "status": "Posted",
            "posting_date": posting_date or nowdate(),
            "amount": amt,
            "party_type": party_type,
            "party_name": party_name or est.customer,
            "payment_mode": payment_mode,
            "reference_no": reference_no or "",
            "reference_date": reference_date or posting_date or nowdate(),
            "remarks": remarks or "",
        }
    )
    doc.insert(ignore_permissions=True)

    pe_name = None
    sync_msg = "ERPNext Payment Entry creation skipped by user."
    if int(str(create_erpnext_pe or 0)):
        pe_name, sync_msg = _try_create_erpnext_payment_entry(doc)
        if pe_name:
            doc.erpnext_payment_entry = pe_name
    doc.sync_message = sync_msg
    doc.save(ignore_permissions=True)

    _sync_tracker_recovery_status(establishment, monthly_tracker)
    tally_entry = _queue_tally_voucher(doc)

    return {
        "name": doc.name,
        "direction": doc.direction,
        "amount": doc.amount,
        "erpnext_payment_entry": pe_name,
        "sync_message": sync_msg,
        "tally_outbox_entry": tally_entry,
    }


@frappe.whitelist()
def get_finance_overview() -> dict:
    accessible = get_accessible_establishments()
    ef: dict = {}
    if accessible is not None:
        ef["establishment"] = ["in", accessible] if accessible else ["in", ["__NONE__"]]

    entries = frappe.get_all(
        "Compliance Fund Entry",
        filters=ef,
        fields=[
            "name", "establishment", "customer", "monthly_tracker", "compliance_job",
            "entry_type", "direction", "status", "posting_date", "amount",
            "party_type", "party_name", "payment_mode", "reference_no",
            "proof_attachment", "erpnext_payment_entry", "sync_message", "remarks",
        ],
        order_by="posting_date desc, creation desc",
        limit=300,
    )
    agreements = frappe.get_all(
        "Billing Agreement",
        filters=ef,
        fields=[
            "name", "establishment", "customer", "status", "bill_to_type", "bill_to_customer",
            "invoice_send_via", "billing_cycle", "retainer_fee", "per_member_fee",
            "gst_rate_pct", "tally_ledger_name", "ca_partner_name", "ca_commission_model",
            "ca_commission_value", "effective_from",
        ],
        order_by="modified desc",
        limit=200,
    )
    commissions = frappe.get_all(
        "CA Commission Entry",
        filters=ef,
        fields=[
            "name", "establishment", "billing_agreement", "period", "ca_partner_name",
            "status", "fee_base_amount", "commission_model", "commission_rate_or_fixed",
            "commission_amount", "paid_amount", "approved_by", "fund_entry_ref",
        ],
        order_by="modified desc",
        limit=200,
    )
    tally_outbox = frappe.get_all(
        "Tally Outbox Entry",
        fields=[
            "name", "voucher_type", "posting_date", "status", "party_ledger",
            "contra_ledger", "amount", "source_doctype", "source_name",
            "tally_voucher_no", "narration", "payload_xml",
        ],
        order_by="creation desc",
        limit=200,
    )

    est_ids = list({x.establishment for x in (*entries, *agreements, *commissions) if x.establishment})
    est_names = {}
    if est_ids:
        for e in frappe.get_all("Compliance Establishment", filters={"name": ["in", est_ids]}, fields=["name", "establishment_name"]):
            est_names[e.name] = e.establishment_name
    for lst in (entries, agreements, commissions):
        for row in lst:
            row["establishment_name"] = est_names.get(row.establishment, row.establishment)

    advances = sum(flt(e.amount) for e in entries if e.status == "Posted" and e.entry_type == "Advance Received")
    paid_out = sum(flt(e.amount) for e in entries if e.status == "Posted" and e.entry_type == "Challan Paid (Consultant)")
    recovered = sum(flt(e.amount) for e in entries if e.status == "Posted" and e.entry_type == "Client Recovery")
    fees = sum(flt(e.amount) for e in entries if e.status == "Posted" and e.entry_type == "Fee Receipt")
    comm_payable = sum(max(0.0, flt(c.commission_amount) - flt(c.paid_amount)) for c in commissions if c.status in ("Accrued", "Approved", "Part Paid"))
    tally_pending = sum(1 for t in tally_outbox if t.status == "Pending Export")

    return {
        "kpis": {
            "advances_received": round(advances, 2),
            "consultant_paid": round(paid_out, 2),
            "client_recovered": round(recovered, 2),
            "net_to_recover": round(max(0.0, paid_out - recovered), 2),
            "fee_receipts": round(fees, 2),
            "ca_commission_payable": round(comm_payable, 2),
            "tally_pending": tally_pending,
        },
        "entries": entries,
        "agreements": agreements,
        "commissions": commissions,
        "tally_outbox": tally_outbox,
    }


@frappe.whitelist()
def create_billing_agreement(payload: dict | str) -> dict:
    assert_manager()
    if isinstance(payload, str):
        import json
        payload = json.loads(payload)
    assert_establishment_access(payload.get("establishment", ""))
    doc = frappe.get_doc({"doctype": "Billing Agreement", **payload})
    doc.insert(ignore_permissions=True)
    return doc.as_dict()


@frappe.whitelist()
def accrue_ca_commission(
    establishment: str,
    period: str,
    ca_partner_name: str,
    fee_base_amount: float,
    commission_model: str = "Percentage",
    commission_rate_or_fixed: float = 10,
    billing_agreement: str | None = None,
) -> dict:
    assert_manager()
    assert_establishment_access(establishment)
    est = frappe.db.get_value("Compliance Establishment", establishment, "consultancy_company")
    doc = frappe.get_doc(
        {
            "doctype": "CA Commission Entry",
            "consultancy_company": est,
            "establishment": establishment,
            "billing_agreement": billing_agreement or None,
            "period": period,
            "ca_partner_name": ca_partner_name,
            "fee_base_amount": flt(fee_base_amount),
            "commission_model": commission_model,
            "commission_rate_or_fixed": flt(commission_rate_or_fixed),
            "status": "Accrued",
        }
    )
    doc.insert(ignore_permissions=True)
    return doc.as_dict()


@frappe.whitelist()
def approve_ca_commission(commission_name: str) -> dict:
    assert_manager()
    doc = frappe.get_doc("CA Commission Entry", commission_name)
    doc.status = "Approved"
    doc.approved_by = frappe.session.user
    doc.approved_on = now_datetime()
    doc.save(ignore_permissions=True)
    return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
def pay_ca_commission(commission_name: str, amount: float, payment_mode: str = "Bank Transfer / NEFT", reference_no: str | None = None) -> dict:
    assert_manager()
    doc = frappe.get_doc("CA Commission Entry", commission_name)
    if doc.status not in ("Approved", "Part Paid"):
        frappe.throw(_("Approve the CA Commission Entry before recording payout."))
    amt = flt(amount)
    pe = record_payment_entry(
        establishment=doc.establishment,
        entry_type="CA Commission Payout",
        amount=amt,
        payment_mode=payment_mode,
        party_type="Supplier",
        party_name=doc.ca_supplier or doc.ca_partner_name,
        reference_no=reference_no,
        remarks=f"CA commission payout for {doc.name} ({doc.period})",
    )
    doc.paid_amount = round(flt(doc.paid_amount) + amt, 2)
    doc.status = "Paid" if doc.paid_amount >= flt(doc.commission_amount) else "Part Paid"
    doc.fund_entry_ref = pe["name"]
    doc.erpnext_payment_entry = pe.get("erpnext_payment_entry")
    doc.save(ignore_permissions=True)
    return {"name": doc.name, "status": doc.status, "paid_amount": doc.paid_amount, "fund_entry": pe["name"]}


@frappe.whitelist()
def reconcile_tally_voucher(outbox_name: str, tally_voucher_no: str) -> dict:
    assert_manager()
    doc = frappe.get_doc("Tally Outbox Entry", outbox_name)
    doc.tally_voucher_no = tally_voucher_no
    doc.status = "Reconciled"
    doc.reconciled_on = now_datetime()
    if not doc.exported_on:
        doc.exported_on = now_datetime()
    doc.save(ignore_permissions=True)
    return {"name": doc.name, "status": doc.status, "tally_voucher_no": doc.tally_voucher_no}
