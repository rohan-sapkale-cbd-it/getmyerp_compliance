"""Serve the GetmyERP Compliance Vue 3 SPA at /compliance (login required)."""

from __future__ import annotations

from pathlib import Path
import re

import frappe

no_cache = 1


def _extract_built_assets() -> tuple[list[str], list[str]]:
    """Read exact hashed JS/CSS tags from public/frontend/index.html so rebuilds stay in sync."""
    index_path = Path(frappe.get_app_path("getmyerp_compliance", "public", "frontend", "index.html"))
    if not index_path.exists():
        return [], []
    html = index_path.read_text(encoding="utf-8")
    scripts = re.findall(r'<script[^>]+src="([^"]+)"[^>]*>', html)
    styles = re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"[^>]*>', html)
    return scripts, styles


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/compliance"
        raise frappe.Redirect

    scripts, styles = _extract_built_assets()
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.spa_scripts = scripts
    context.spa_styles = styles
    context.title = "GetmyERP Compliance"
    context.no_header = 1
    context.no_breadcrumbs = 1
    return context
