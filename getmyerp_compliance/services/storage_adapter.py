"""Document storage service abstraction (Managed Server default; OneDrive Future gated).

Implements the Phase 1 contract:
- put_private_file
- get_authorized_file
- list_versions

Raw OneDrive share links are strictly prohibited as access controls.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Protocol

import frappe
from frappe import _
from frappe.utils import cint

RESTRICTED_DOCTYPES = {
    "Compliance Establishment",
    "CRM Monthly Tracker",
    "CRM Interaction",
    "CRM Import Batch",
    "Compliance Job",
    "Compliance Fund Entry",
}


class StorageProvider(Protocol):
    def put_private_file(
        self, doctype: str, docname: str, filename: str, content: bytes, policy: dict
    ) -> dict: ...

    def get_authorized_file(self, file_name: str, policy: dict) -> dict: ...

    def list_versions(self, doctype: str, docname: str, policy: dict) -> list[dict]: ...


def resolve_storage_policy(doctype: str | None = None, docname: str | None = None) -> dict:
    """Resolve effective Document Storage Policy with establishment-level override support."""
    policy_name = None
    override_provider = None

    if doctype and docname and frappe.db.exists(doctype, docname):
        est_name = None
        if doctype == "Compliance Establishment":
            est_name = docname
        elif frappe.get_meta(doctype).has_field("establishment"):
            est_name = frappe.db.get_value(doctype, docname, "establishment")

        if est_name:
            est = frappe.db.get_value(
                "Compliance Establishment",
                est_name,
                ["storage_provider_override", "storage_policy"],
                as_dict=True,
            )
            if est:
                policy_name = est.storage_policy
                if est.storage_provider_override and est.storage_provider_override != "Use Policy Default":
                    override_provider = est.storage_provider_override

    if not policy_name:
        policy_name = frappe.db.get_single_value("GetmyERP Compliance Settings", "default_storage_policy")

    policy = (
        frappe.db.get_value(
            "Document Storage Policy",
            policy_name,
            [
                "name",
                "provider",
                "visibility",
                "retention_days",
                "max_file_size_mb",
                "allowed_extensions",
                "onedrive_tenant_configured",
            ],
            as_dict=True,
        )
        if policy_name
        else None
    ) or {
        "name": "Implicit Default",
        "provider": "Managed Server",
        "visibility": "Private Only",
        "retention_days": 2555,
        "max_file_size_mb": 25,
        "allowed_extensions": "pdf,xlsx,xls,csv,png,jpg,jpeg,doc,docx",
        "onedrive_tenant_configured": 0,
    }

    if override_provider:
        policy["provider"] = override_provider
    return policy


class ManagedServerStorageProvider:
    """Phase 1 default: private Frappe File records on CBD IT-managed server."""

    def put_private_file(
        self, doctype: str, docname: str, filename: str, content: bytes, policy: dict
    ) -> dict:
        ext = Path(filename).suffix.lower().lstrip(".")
        allowed = {
            e.strip().lower()
            for e in (policy.get("allowed_extensions") or "").split(",")
            if e.strip()
        }
        if allowed and ext not in allowed:
            frappe.throw(
                _("File extension '.{0}' is not permitted by storage policy '{1}'.").format(
                    ext, policy.get("name")
                )
            )
        max_bytes = cint(policy.get("max_file_size_mb") or 25) * 1024 * 1024
        if len(content) > max_bytes:
            frappe.throw(
                _("File size exceeds policy limit of {0} MB.").format(policy.get("max_file_size_mb") or 25)
            )

        file_doc = frappe.get_doc(
            {
                "doctype": "File",
                "file_name": filename,
                "attached_to_doctype": doctype,
                "attached_to_name": docname,
                "content": content,
                "is_private": 1,
            }
        )
        file_doc.insert(ignore_permissions=False)
        return {
            "name": file_doc.name,
            "file_name": file_doc.file_name,
            "file_url": file_doc.file_url,
            "is_private": 1,
            "provider": "Managed Server",
            "policy": policy.get("name"),
        }

    def get_authorized_file(self, file_name: str, policy: dict) -> dict:
        file_doc = frappe.get_doc("File", file_name)
        if file_doc.attached_to_doctype and file_doc.attached_to_name:
            if not frappe.has_permission(file_doc.attached_to_doctype, "read", file_doc.attached_to_name):
                frappe.throw(
                    _("You do not have permission to access this file."),
                    frappe.PermissionError,
                )
        return {
            "name": file_doc.name,
            "file_name": file_doc.file_name,
            "file_url": file_doc.file_url,
            "is_private": file_doc.is_private,
            "attached_to_doctype": file_doc.attached_to_doctype,
            "attached_to_name": file_doc.attached_to_name,
            "provider": "Managed Server",
        }

    def list_versions(self, doctype: str, docname: str, policy: dict) -> list[dict]:
        return frappe.get_all(
            "File",
            filters={"attached_to_doctype": doctype, "attached_to_name": docname},
            fields=["name", "file_name", "file_url", "file_size", "is_private", "creation", "owner"],
            order_by="creation desc",
        )


class OneDriveFutureStorageProvider:
    """Gated stub for future Microsoft 365 OneDrive OAuth/Graph connector."""

    def _raise_gated(self):
        frappe.throw(
            _(
                "Microsoft 365 OneDrive connector is gated in Phase 1. Tenant OAuth/Graph "
                "authorization, signed access control, and deletion reconciliation must be deployed "
                "before enabling. Raw share links are not permitted."
            )
        )

    def put_private_file(self, doctype, docname, filename, content, policy):
        self._raise_gated()

    def get_authorized_file(self, file_name, policy):
        self._raise_gated()

    def list_versions(self, doctype, docname, policy):
        self._raise_gated()


def _get_provider(policy: dict) -> StorageProvider:
    if policy.get("provider") == "OneDrive Future" and cint(policy.get("onedrive_tenant_configured")):
        return OneDriveFutureStorageProvider()
    return ManagedServerStorageProvider()


def validate_private_compliance_file(doc, method=None) -> None:
    """doc_event hook on File.validate: enforce private files & reject raw OneDrive share links."""
    if doc.attached_to_doctype not in RESTRICTED_DOCTYPES:
        return

    url = (doc.file_url or "").lower()
    if "1drv.ms" in url or "sharepoint.com" in url or "onedrive.live.com" in url:
        frappe.throw(
            _(
                "Raw OneDrive/SharePoint share links cannot be attached to compliance records. "
                "Upload a private file to the managed server or await the OAuth/Graph connector."
            )
        )

    # Always force compliance evidence and import files to be private
    doc.is_private = 1


@frappe.whitelist()
def put_private_file(
    doctype: str,
    docname: str,
    filename: str,
    content_base64: str,
) -> dict:
    """Whitelisted upload endpoint enforcing document permission and storage policy."""
    if doctype not in RESTRICTED_DOCTYPES:
        frappe.throw(_("Unsupported DocType for compliance file storage: {0}").format(doctype))
    if not frappe.has_permission(doctype, "write", docname):
        frappe.throw(_("You do not have write permission on {0} {1}.").format(doctype, docname), frappe.PermissionError)

    raw_bytes = base64.b64decode(content_base64)
    policy = resolve_storage_policy(doctype, docname)
    provider = _get_provider(policy)
    return provider.put_private_file(doctype, docname, filename, raw_bytes, policy)


@frappe.whitelist()
def get_authorized_file(file_name: str) -> dict:
    """Whitelisted metadata endpoint checking linked establishment/tracker permission."""
    file_doc = frappe.db.get_value(
        "File", file_name, ["attached_to_doctype", "attached_to_name"], as_dict=True
    )
    if not file_doc:
        frappe.throw(_("File {0} not found.").format(file_name), frappe.DoesNotExistError)
    policy = resolve_storage_policy(file_doc.attached_to_doctype, file_doc.attached_to_name)
    provider = _get_provider(policy)
    return provider.get_authorized_file(file_name, policy)


@frappe.whitelist()
def list_versions(doctype: str, docname: str) -> list[dict]:
    """List attached file versions for a compliance record after checking read permission."""
    if not frappe.has_permission(doctype, "read", docname):
        frappe.throw(_("You do not have read permission on {0} {1}.").format(doctype, docname), frappe.PermissionError)
    policy = resolve_storage_policy(doctype, docname)
    provider = _get_provider(policy)
    return provider.list_versions(doctype, docname, policy)
