app_name = "getmyerp_compliance"
app_title = "GetmyERP Compliance"
app_publisher = "CBD IT Solutions Pvt. Ltd."
app_description = "GetmyERP Payroll & Statutory Compliance Operations CRM (Phase 1)"
app_email = "admin@cbditsolutions.com"
app_license = "mit"
app_logo_url = "/assets/getmyerp_compliance/images/cbd-emblem.png"

# Matches CBD Automation / Field Sales v16 hooks conventions.
# Frappe & ERPNext v16 dependencies are declared in pyproject.toml under
# [tool.bench.frappe-dependencies] (avoiding older Pilot validator bugs with required_apps).

# Lifecycle hooks (aligned with CBD Automation Frappe v16 conventions)
after_install = "getmyerp_compliance.setup.install.after_install"
after_migrate = "getmyerp_compliance.setup.install.after_migrate"
setup_wizard_complete = "getmyerp_compliance.setup.install.setup_wizard_complete"

# Scheduled jobs — idempotent with unique generation_key / dedupe_key
scheduler_events = {
    "daily": [
        "getmyerp_compliance.services.tracker_scheduler.scheduled_generate_current_period",
        "getmyerp_compliance.services.alerts.run_dsc_expiry_alerts",
        "getmyerp_compliance.services.alerts.run_followup_reminders",
        "getmyerp_compliance.services.alerts.run_owner_daily_digest",
    ],
    "monthly": [
        "getmyerp_compliance.services.tracker_scheduler.scheduled_generate_current_period",
    ],
}

# Server-side establishment & company isolation (Phase 1 security gate)
permission_query_conditions = {
    "Compliance Establishment": "getmyerp_compliance.getmyerp_compliance.permissions.establishment_query_conditions",
    "Compliance Service Subscription": "getmyerp_compliance.getmyerp_compliance.permissions.subscription_query_conditions",
    "CRM Monthly Tracker": "getmyerp_compliance.getmyerp_compliance.permissions.tracker_query_conditions",
    "CRM Assignment Event": "getmyerp_compliance.getmyerp_compliance.permissions.assignment_event_query_conditions",
    "CRM Interaction": "getmyerp_compliance.getmyerp_compliance.permissions.interaction_query_conditions",
    "CRM Alert Log": "getmyerp_compliance.getmyerp_compliance.permissions.alert_log_query_conditions",
    "CRM Import Batch": "getmyerp_compliance.getmyerp_compliance.permissions.import_batch_query_conditions",
    "Compliance Job": "getmyerp_compliance.getmyerp_compliance.permissions.compliance_job_query_conditions",
    "Compliance Fund Entry": "getmyerp_compliance.getmyerp_compliance.permissions.fund_entry_query_conditions",
    "Billing Agreement": "getmyerp_compliance.getmyerp_compliance.permissions.billing_agreement_query_conditions",
    "CA Commission Entry": "getmyerp_compliance.getmyerp_compliance.permissions.ca_commission_query_conditions",
}

has_permission = {
    "Compliance Establishment": "getmyerp_compliance.getmyerp_compliance.permissions.establishment_has_permission",
    "Compliance Service Subscription": "getmyerp_compliance.getmyerp_compliance.permissions.subscription_has_permission",
    "CRM Monthly Tracker": "getmyerp_compliance.getmyerp_compliance.permissions.tracker_has_permission",
    "CRM Assignment Event": "getmyerp_compliance.getmyerp_compliance.permissions.assignment_event_has_permission",
    "CRM Interaction": "getmyerp_compliance.getmyerp_compliance.permissions.interaction_has_permission",
    "CRM Alert Log": "getmyerp_compliance.getmyerp_compliance.permissions.alert_log_has_permission",
    "CRM Import Batch": "getmyerp_compliance.getmyerp_compliance.permissions.import_batch_has_permission",
    "Compliance Job": "getmyerp_compliance.getmyerp_compliance.permissions.compliance_job_has_permission",
    "Compliance Fund Entry": "getmyerp_compliance.getmyerp_compliance.permissions.fund_entry_has_permission",
    "Billing Agreement": "getmyerp_compliance.getmyerp_compliance.permissions.billing_agreement_has_permission",
    "CA Commission Entry": "getmyerp_compliance.getmyerp_compliance.permissions.ca_commission_has_permission",
}

# Block unauthorized direct download of private files attached to restricted compliance docs
doc_events = {
    "File": {
        "validate": "getmyerp_compliance.services.storage_adapter.validate_private_compliance_file",
    },
}

# Note: Zero ERPNext core table customizations. We reuse Customer, Contact,
# Address, Company, User, ToDo, Lead, and Opportunity strictly via Link fields.
