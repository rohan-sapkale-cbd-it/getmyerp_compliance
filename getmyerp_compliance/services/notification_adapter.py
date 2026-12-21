"""Notification transport adapter interface.

Phase 1 uses native Frappe Notification Log (and optional configured Email).
Raven is auto-detected only if installed and enabled.
External WhatsApp is strictly gated behind provider approval and opt-in consent.
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe.utils import cint, now_datetime


def _record_alert_log(
    *,
    dedupe_key: str,
    event_type: str,
    channel: str,
    delivery_status: str,
    recipient_user: str | None,
    subject: str,
    message: str,
    consultancy_company: str | None = None,
    establishment: str | None = None,
    monthly_tracker: str | None = None,
    error_message: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> str | None:
    if frappe.db.exists("CRM Alert Log", {"dedupe_key": dedupe_key}):
        return None
    try:
        log = frappe.get_doc(
            {
                "doctype": "CRM Alert Log",
                "dedupe_key": dedupe_key,
                "event_type": event_type,
                "channel": channel,
                "delivery_status": delivery_status,
                "recipient_user": recipient_user,
                "subject": subject[:140],
                "message": message,
                "consultancy_company": consultancy_company,
                "establishment": establishment,
                "monthly_tracker": monthly_tracker,
                "sent_on": now_datetime() if delivery_status == "Sent" else None,
                "error_message": error_message,
                "metadata_json": json.dumps(metadata or {}, default=str, indent=2),
            }
        )
        log.insert(ignore_permissions=True)
        return log.name
    except frappe.DuplicateEntryError:
        return None


class FrappeNotificationAdapter:
    channel = "Frappe In-App"

    def send(
        self,
        *,
        dedupe_key: str,
        event_type: str,
        recipient_user: str,
        subject: str,
        message: str,
        consultancy_company: str | None = None,
        establishment: str | None = None,
        monthly_tracker: str | None = None,
        reference_doctype: str | None = None,
        reference_name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict:
        if frappe.db.exists("CRM Alert Log", {"dedupe_key": dedupe_key}):
            return {"status": "Skipped - Dedupe", "channel": self.channel}

        delivery_status = "Sent"
        error_msg = None
        try:
            nl = frappe.get_doc(
                {
                    "doctype": "Notification Log",
                    "for_user": recipient_user,
                    "from_user": frappe.session.user or "Administrator",
                    "subject": subject[:140],
                    "email_content": message,
                    "type": "Alert",
                    "document_type": reference_doctype or ("CRM Monthly Tracker" if monthly_tracker else "Compliance Establishment" if establishment else None),
                    "document_name": reference_name or monthly_tracker or establishment,
                }
            )
            nl.insert(ignore_permissions=True)
        except Exception as exc:
            delivery_status = "Failed"
            error_msg = str(exc)

        log_name = _record_alert_log(
            dedupe_key=dedupe_key,
            event_type=event_type,
            channel=self.channel,
            delivery_status=delivery_status,
            recipient_user=recipient_user,
            subject=subject,
            message=message,
            consultancy_company=consultancy_company,
            establishment=establishment,
            monthly_tracker=monthly_tracker,
            error_message=error_msg,
            metadata=metadata,
        )
        return {"status": delivery_status, "channel": self.channel, "log": log_name}


class EmailNotificationAdapter:
    channel = "Email"

    def send(
        self,
        *,
        dedupe_key: str,
        event_type: str,
        recipient_user: str,
        subject: str,
        message: str,
        **kwargs,
    ) -> dict:
        if frappe.db.exists("CRM Alert Log", {"dedupe_key": dedupe_key}):
            return {"status": "Skipped - Dedupe", "channel": self.channel}

        email = frappe.db.get_value("User", recipient_user, "email") or recipient_user
        delivery_status = "Sent"
        error_msg = None
        try:
            frappe.sendmail(recipients=[email], subject=subject, message=message, delayed=True)
        except Exception as exc:
            delivery_status = "Failed"
            error_msg = str(exc)

        log_name = _record_alert_log(
            dedupe_key=dedupe_key,
            event_type=event_type,
            channel=self.channel,
            delivery_status=delivery_status,
            recipient_user=recipient_user,
            subject=subject,
            message=message,
            consultancy_company=kwargs.get("consultancy_company"),
            establishment=kwargs.get("establishment"),
            monthly_tracker=kwargs.get("monthly_tracker"),
            error_message=error_msg,
            metadata=kwargs.get("metadata"),
        )
        return {"status": delivery_status, "channel": self.channel, "log": log_name}


class RavenNotificationAdapter:
    """Candidate internal collaboration channel — invoked only when Raven app is installed."""

    channel = "Raven Future"

    def is_available(self) -> bool:
        try:
            return "raven" in (frappe.get_installed_apps() or [])
        except Exception:
            return False

    def send(self, *, dedupe_key: str, event_type: str, recipient_user: str, subject: str, message: str, **kwargs) -> dict:
        if not self.is_available():
            log_name = _record_alert_log(
                dedupe_key=dedupe_key,
                event_type=event_type,
                channel=self.channel,
                delivery_status="Gated Channel",
                recipient_user=recipient_user,
                subject=subject,
                message=message,
                consultancy_company=kwargs.get("consultancy_company"),
                establishment=kwargs.get("establishment"),
                monthly_tracker=kwargs.get("monthly_tracker"),
                error_message="Raven app is not installed on this bench.",
                metadata=kwargs.get("metadata"),
            )
            return {"status": "Gated Channel", "channel": self.channel, "log": log_name}

        # Safe hook point for future Raven message integration without rewriting business events
        log_name = _record_alert_log(
            dedupe_key=dedupe_key,
            event_type=event_type,
            channel=self.channel,
            delivery_status="Queued",
            recipient_user=recipient_user,
            subject=subject,
            message=message,
            consultancy_company=kwargs.get("consultancy_company"),
            establishment=kwargs.get("establishment"),
            monthly_tracker=kwargs.get("monthly_tracker"),
            metadata={**(kwargs.get("metadata") or {}), "raven_channel": kwargs.get("raven_channel")},
        )
        return {"status": "Queued", "channel": self.channel, "log": log_name}


class WhatsAppNotificationAdapter:
    """Gated external WhatsApp channel — requires provider approval and explicit consent."""

    channel = "WhatsApp Future"

    def send(self, *, dedupe_key: str, event_type: str, recipient_user: str, subject: str, message: str, **kwargs) -> dict:
        log_name = _record_alert_log(
            dedupe_key=dedupe_key,
            event_type=event_type,
            channel=self.channel,
            delivery_status="Gated Channel",
            recipient_user=recipient_user,
            subject=subject,
            message=message,
            consultancy_company=kwargs.get("consultancy_company"),
            establishment=kwargs.get("establishment"),
            monthly_tracker=kwargs.get("monthly_tracker"),
            error_message="External WhatsApp is gated in Phase 1 until provider approval and consent review.",
            metadata=kwargs.get("metadata"),
        )
        return {"status": "Gated Channel", "channel": self.channel, "log": log_name}


def send_event(
    *,
    dedupe_key: str,
    event_type: str,
    recipient_user: str | None,
    subject: str,
    message: str,
    consultancy_company: str | None = None,
    establishment: str | None = None,
    monthly_tracker: str | None = None,
    reference_doctype: str | None = None,
    reference_name: str | None = None,
    metadata: dict[str, Any] | None = None,
    include_email: bool | None = None,
) -> list[dict]:
    """Dispatch a business compliance event across all active/configured adapters."""
    if not recipient_user:
        return []

    settings = frappe.db.get_value(
        "GetmyERP Compliance Settings",
        "GetmyERP Compliance Settings",
        [
            "enable_email_channel",
            "enable_raven_adapter",
            "raven_channel_name",
            "enable_whatsapp_adapter",
            "whatsapp_provider_approved",
        ],
        as_dict=True,
    ) or {}

    results: list[dict] = []
    common = {
        "event_type": event_type,
        "recipient_user": recipient_user,
        "subject": subject,
        "message": message,
        "consultancy_company": consultancy_company,
        "establishment": establishment,
        "monthly_tracker": monthly_tracker,
        "reference_doctype": reference_doctype,
        "reference_name": reference_name,
        "metadata": metadata,
    }

    # Always dispatch native Frappe In-App notification in Phase 1
    results.append(FrappeNotificationAdapter().send(dedupe_key=f"{dedupe_key}::INAPP", **common))

    use_email = cint(settings.get("enable_email_channel")) if include_email is None else bool(include_email)
    if use_email:
        results.append(EmailNotificationAdapter().send(dedupe_key=f"{dedupe_key}::EMAIL", **common))

    if cint(settings.get("enable_raven_adapter")):
        results.append(
            RavenNotificationAdapter().send(
                dedupe_key=f"{dedupe_key}::RAVEN",
                raven_channel=settings.get("raven_channel_name"),
                **common,
            )
        )

    if cint(settings.get("enable_whatsapp_adapter")) and cint(settings.get("whatsapp_provider_approved")):
        results.append(WhatsAppNotificationAdapter().send(dedupe_key=f"{dedupe_key}::WA", **common))

    return results
