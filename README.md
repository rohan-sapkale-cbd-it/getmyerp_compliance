# GetmyERP Payroll & Statutory Compliance Operations (Phase 1 CRM)

Custom **Frappe / ERPNext v16** application built to match the exact repository & configuration conventions discovered in `cbd_automation_2` (`frappe >=16.0.0,<17.0.0`, Python `>=3.14`, `setuptools`, Frappe v16 `Sidebar` JSON, `setup/install.py` hooks).

> **Phase 1 Scope Notice:** This application is an **operations-first CRM**, **not** a government challan/payment engine and **not** an accounting/payroll module. Operational stages, payment responsibility, payment confirmation, and recovery status are strictly separated. Zero ERPNext core tables are customized directly.

---

## 1. Architecture & Workflow Overview

```mermaid
flowchart LR
    C["ERPNext Customer (1)"] --> E["Compliance Establishment (N)"]
    E --> R["Establishment Registration (1:N)<br/>PF / ESIC codes + effective dates"]
    E --> D["Establishment Signatory DSC (1:N)<br/>30 / 15 / 7d expiry alerts"]
    E --> S["Compliance Service Subscription (1:N)<br/>PF & ESIC independent"]
    S --> T["CRM Monthly Tracker (1:N by period)<br/>Unique generation_key"]
    T --> A["CRM Assignment Event<br/>Append-only immutable audit"]
    T --> I["CRM Interaction<br/>Follow-ups & deferrals"]
    T -. "0..1 ref (P2+)" .-> J["Future Statutory Job"]
```

### Key Business Rules Bound into the Application
| Business Need | Implementation |
|---|---|
| 1 Customer → N Establishments / Codes | `Customer` 1:N `Compliance Establishment` 1:N `Establishment Registration` & `Compliance Service Subscription` |
| PF & ESIC tracked independently | Separate subscriptions, separate `CRM Monthly Tracker` rows, separate KPI/report splits |
| Split `CHALLAN OK / PAID / SELF PAYMENT` | 4 separate fields: `status`, `payment_method`, `payment_confirmation`, `recovery_status` (informational only in P1) |
| Blocked items accountability | Server-side validation requires `pending_reason`, `next_follow_up_date`, and `assigned_to` when `status == "Blocked"` |
| Audited bulk reassignment | Manager-only `reassign_trackers()` moves **open items only**, writes immutable `CRM Assignment Event` records with shared `batch_reference`, notifies target user |
| No hard-coded 15th deadline | `target_date` populated only if configured on Subscription / Establishment / Service Type |
| Multiple signatories & DSC alerts | Child table `Establishment Signatory DSC` + configurable `30,15,7` scheduler with unique `dedupe_key` in `CRM Alert Log` |
| CA referral vs legal bill-to | `invoice_bill_to` separated from `invoice_send_via`; CA commission is metadata-only in P1 |
| Configurable pilot cohort | `pilot_cohort_size` in `GetmyERP Compliance Settings` (default 20, not hard-coded) |
| Safe spreadsheet import | `import_preview` → `validate_mapping` → `approve_mapping` → `commit_import`; flags duplicate `ESIC LOGIN ID` headings and unknown `SARO` column; SHA-256 checksum enforced |
| Document Storage Policy | Default `Managed Server` (private Frappe `File` records); `OneDrive Future` gated; raw OneDrive/SharePoint share links blocked on `File.validate` |
| Notification Adapter | Native Frappe `Notification Log` active; optional Email; `Raven` auto-detected only if installed; external `WhatsApp` gated behind provider approval & consent |
| Security & Privacy | Server-side `permission_query_conditions`, `has_permission`, and API/report scoping on every DocType; zero raw portal passwords/PINs stored |

---

## 2. Deployment & Server Connection SOP (Frappe v16 Bench)

Matches the same Frappe v16 bench environment where `cbd_automation` runs (`Python >= 3.14`, `frappe >= 16.0.0, < 17.0.0`, ERPNext installed).

### Option A — Push via Git & Install with `bench get-app`
```bash
# 1. Initialize & push from your local machine
cd getmyerp_compliance
git init
git add .
git commit -m "Initial GetmyERP Compliance Phase 1 Frappe v16 app"
git remote add origin <YOUR_GIT_REPO_URL>
git push -u origin main

# 2. On your Frappe v16 server
cd ~/frappe-bench
bench get-app <YOUR_GIT_REPO_URL>
bench --site <YOUR_SITE> install-app getmyerp_compliance
bench --site <YOUR_SITE> migrate
bench --site <YOUR_SITE> clear-cache
bench restart
```

### Option B — Direct Copy to `apps/`
```bash
scp -r getmyerp_compliance user@server:~/frappe-bench/apps/
cd ~/frappe-bench
./env/bin/pip install -e apps/getmyerp_compliance
bench --site <YOUR_SITE> install-app getmyerp_compliance
bench --site <YOUR_SITE> migrate
bench --site <YOUR_SITE> clear-cache
bench restart
```

### Post-Install Checklist
1. Open **GetmyERP Compliance Settings** → set `Default Consultancy Company`, verify `Pilot Cohort Size` (default `20`), `DSC Alert Windows` (`30,15,7`), and optional Email/Raven flags.
2. Assign roles to users:
   - `Compliance Owner` — full access, import approval, bulk reassignment, settings
   - `Compliance Manager` — cross-establishment oversight, bulk reassignment, import approval
   - `Compliance Processor` — restricted to assigned/backup establishments & trackers (6-person ops team)
   - `Compliance Auditor` — read-only oversight
3. *(Optional)* Load sanitized pilot demo data (configurable cohort size):
   ```bash
   bench --site <YOUR_SITE> execute getmyerp_compliance.setup.demo_seed.load_sanitized_pilot_data --kwargs '{"cohort_size": 20, "period": "2026-11"}'
   ```
4. *(Optional)* Test the **Import Wizard** using `sample_data/sanitized_import_sample.csv` (upload as a private file first in File Manager, then pass its `/private/files/...` URL).
5. Run automated UAT test suite:
   ```bash
   bench --site <YOUR_SITE> run-tests --app getmyerp_compliance
   ```

---

## 3. Included Components

- **10 Core CRM DocTypes**: `Compliance Establishment`, `Establishment Registration` (child), `Establishment Signatory DSC` (child), `Compliance Service Type`, `Compliance Service Subscription`, `CRM Monthly Tracker`, `CRM Assignment Event`, `CRM Interaction`, `CRM Import Batch`, `CRM Alert Log`
- **2 Config DocTypes**: `Document Storage Policy`, `GetmyERP Compliance Settings`
- **5 Desk Pages**: `command-center`, `establishment-360`, `my-work-queue`, `team-reassignment`, `import-wizard`
- **4 Script Reports**: `DSC Expiry Watchlist`, `Monthly Compliance Summary`, `Staff Workload Summary`, `CA Referral Billing Notes`
- **Navigation**: Frappe v16 `Sidebar` (`GetmyERP Compliance`) + classic `Workspace` (`GetmyERP Compliance`)
- **APIs**:
  - `getmyerp_compliance.services.tracker_scheduler.generate_monthly_trackers`
  - `getmyerp_compliance.services.tracker_scheduler.reassign_trackers`
  - `getmyerp_compliance.services.tracker_scheduler.get_reassignment_candidates`
  - `getmyerp_compliance.services.command_center.get_command_center`
  - `getmyerp_compliance.services.command_center.get_my_work`
  - `getmyerp_compliance.services.command_center.get_establishment_360`
  - `getmyerp_compliance.services.command_center.quick_update_tracker`
  - `getmyerp_compliance.services.command_center.log_quick_interaction`
  - `getmyerp_compliance.services.import_engine.import_preview`
  - `getmyerp_compliance.services.import_engine.validate_mapping`
  - `getmyerp_compliance.services.import_engine.approve_mapping`
  - `getmyerp_compliance.services.import_engine.commit_import`
  - `getmyerp_compliance.services.storage_adapter.put_private_file`
  - `getmyerp_compliance.services.storage_adapter.get_authorized_file`
  - `getmyerp_compliance.services.storage_adapter.list_versions`
  - `getmyerp_compliance.services.alerts.run_dsc_expiry_alerts`
  - `getmyerp_compliance.services.alerts.run_followup_reminders`
  - `getmyerp_compliance.services.alerts.run_owner_daily_digest`

---

## 4. Open Decisions Register (Do Not Silently Assume)

| Open Item | Current Safe Behavior in P1 | Required Client Validation |
|---|---|---|
| `SARO` column | Flagged as ambiguous in Import Wizard; blocks commit until resolved | Client defines exact business meaning |
| Two `ESIC LOGIN ID` headings | Auto-split as `#1` and `#2` and flagged ambiguous | Client maps code vs login/other |
| Existing PythonAnywhere CRM | `legacy_external_id` field reserved | Walkthrough, export & ownership |
| Payment reported vs verified | Split `payment_confirmation` + `confirmation_source` | Define proof & approver owner |
| CA commission | Metadata-only fields, zero accounting postings | Formula, tax, approval & P3 timing |
| OneDrive storage option | Gated stub; private Frappe Files default | Tenant, licensing & Graph auth |
| Raven / WhatsApp | Native Frappe active; Raven auto-detect; WhatsApp gated | Confirm Raven install & WA provider |
| Pilot scope | Configurable `pilot_cohort_size` (default 20) | Finalize PF/ESIC/CA sample list |
