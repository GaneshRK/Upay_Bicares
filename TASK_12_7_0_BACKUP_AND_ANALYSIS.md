# UPAY BICARES — Task 12.7.0
## Backup & Project Analysis Report

**Baseline:** Version 12.6.6 — Customer Amount & UPI App Chooser  
**Scope:** Backup and read-only analysis only. No application source code, templates, database schema, or business logic was changed in this task.

## 1. Backup and archive integrity

- Original baseline archive: `UPAY_BICARES_Task12_6_6_Customer_Amount_UPI_App_Chooser.zip`
- Archive contains 152 entries (approximately 816 KB uncompressed).
- ZIP integrity test: **PASS** (`unzip -t` reported no errors).
- Python syntax compilation: **PASS** (`python -m compileall -q apps config`).
- No live database, `.env`, private uploads, or production secrets were present in the supplied archive. This is a source-code backup, not a backup of the live VPS database or uploaded customer documents.

## 2. Project structure inspected

- Django project: `config/`
- Main application: `apps/core/`
- Models, services, forms, views, middleware, storage and validators are concentrated in `apps/core/`.
- Templates: 35 files across customer, collector, admin, authentication and shared portals.
- Static assets: 2 files (`static/css/style.css`, `static/js/app.js`).
- Test module: `apps/core/tests.py` (57 test methods detected).
- Requirements include Django 5.1–5.x, PostgreSQL driver, Pillow, dotenv, ReportLab, openpyxl and qrcode.

## 3. Existing data model and workflow findings

- User roles currently include `CUSTOMER`, `COLLECTOR`, and `ADMIN`; Supervisor is represented by `is_supervisor`, not a separate role. There is no dedicated `SUPER_COLLECTOR` role yet.
- Per-Collector permissions already exist in `CollectorLoanPermission`, including application review, approval, terms modification, activation and payment verification flags.
- `ActiveCollectorAssignment` exists and enforces a single active receiving Collector.
- Collector UPI details and approval fields currently exist on `User` (`upi_id`, `upi_approved`). A Collector UPI profile and related approval route/template are present.
- `Loan` stores principal, annual rate, interest method, total interest, total payable, duration, frequency and start date.
- Loan contract fields are currently guarded as immutable after activation by `Loan.save()`.
- `Installment` stores numbered schedule rows, due dates, scheduled amounts and components; existing schedule rows are immutable.
- `Payment` supports pending, verified, rejected and reversed states. Payment identity/amount fields are protected by model-level validation.
- `PaymentAllocation` records allocations against installments and prevents repeated allocation to the same installment.
- `AuditLog` is append-only.
- Current customer My Loans view prepares next installment, next payment amount, payment history, overdue details and active receiving Collector data. The current template displays interest, total repayment, next due, installment status/history and downloadable payment receipts. This conflicts with the newly specified simplified Customer Portal and must be addressed in the relevant future task.
- Current customer payment flow is a personal UPI bill/app handoff and creates a pending payment; it is not a PhonePe Payment Gateway checkout.

## 4. Important implementation constraints for 12.7

1. Preserve existing customer, Collector and Admin accounts and all existing application, loan, installment, payment, allocation and audit records.
2. Do not delete `ActiveCollectorAssignment`, UPI columns or related historical data as a first step. Any retirement should use a reviewed, non-destructive migration/compatibility plan.
3. Introduce a dedicated Super Collector role/authority model carefully; retain existing Supervisor behavior until permissions are migrated and tested.
4. Replace immutable-loan-field assumptions only through a controlled loan-term revision workflow. Preserve old values, new values, actor, reason and timestamp in audit history.
5. Add per-loan collection start date, weekly collection day and first due date as explicit schedule inputs. Do not infer schedule solely from application submission or approval date.
6. Rework installment generation/allocation so partial payments remain outstanding and excess payments can flow to later installments without duplicate allocation.
7. Keep customer-facing templates and messages English-only. Customer Portal should expose only Principal Amount, Weekly Installment Amount and Current Outstanding among the financial summary fields specified by the user.
8. Keep PhonePe integration disabled/on hold; the future dummy checkout must not mark real production payments as verified.

## 5. Migration and runtime test findings

- `apps/core/migrations/` currently contains only `__init__.py`; there are no Django migration files in this archive.
- SQL schema snapshot files exist under `database/`, but they are not a substitute for a tracked Django migration history.
- Django is not installed in the analysis runtime (`ModuleNotFoundError: No module named 'django'`). Therefore Django system checks, database migration checks and the 57 Django test methods could not be executed here.
- Python compile check passed, but it does not prove Django runtime correctness.
- Before any schema-changing task, establish and verify the live database schema and backup/restore procedure. Do not run `makemigrations`, `migrate`, or destructive schema operations against production without a tested migration plan and verified backup.

## 6. Task 12.7.0 completion checklist

- [x] Locate and identify the Version 12.6.6 baseline ZIP.
- [x] Verify ZIP archive integrity.
- [x] Extract a working analysis copy; original ZIP remains unchanged.
- [x] Inspect project structure, models, views, routes, templates, services, tests and settings.
- [x] Run Python syntax compilation.
- [x] Document migration, runtime-test and production-data limitations.
- [x] Record compatibility and data-preservation constraints for future tasks.
- [x] Package a complete source ZIP with this report.
- [ ] Run Django checks and Django test suite in an environment with project dependencies installed.
- [ ] Verify a live database backup and restore; this requires access to the actual deployment database and is not part of the supplied source ZIP.

## 7. Approval gate

Task 12.7.0 is complete for source backup and static analysis. The two unchecked runtime/production items are explicitly outstanding. No 12.7.1 code changes have been started. Proceed to Task 12.7.1 only after the user reviews and approves this report and ZIP.
