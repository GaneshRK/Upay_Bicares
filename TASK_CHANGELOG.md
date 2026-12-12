## V12.8.2 – Versioned loan restructuring and FIFO payment reallocation

See `V12_8_2_CHANGELOG_AND_SETUP.md` for the PostgreSQL upgrade steps and verification commands.

# UPAY BICARES – Task Change Log

## Task 1 – Customer My Loans and payment submission

### Updated existing files
- `apps/core/views.py`
  - Expanded the customer My Loans view to prepare next-due installment and recent payment history for each loan.
  - Added a customer-owned loan payment submission endpoint.
  - Validates positive payment amounts, prevents amounts above the outstanding loan balance, requires a UPI transaction reference, and snapshots the active approved receiving Collector on the pending payment record.
  - Creates an audit log and customer notification. Payments remain pending until independently verified by an authorized Admin.
- `config/urls.py`
  - Added `customer/loans/<int:pk>/pay/` route.
- `templates/customer/loans.html`
  - Added principal, interest, total repayment, paid amount, remaining balance, next EMI/due date, installment schedule, recent payment history, and Pay Now form.

### New files
- `TASK_CHANGELOG.md` – running record of completed tasks and changed files.

### Database changes
- No model/schema changes; no migration required for Task 1.

### Payment safety note
- This task implements customer-submitted UPI payment details only. It does not integrate a payment gateway or independently confirm a bank/UPI settlement. The customer must transfer to the displayed approved UPI ID and submit the UTR; the payment stays pending and does not reduce the loan balance until Admin verification. A verified payment gateway/webhook is a separate future integration.

### Validation
- Python source compilation passed (`compileall`).
- Django runtime checks could not be run in this build environment because Django is not installed and package installation is unavailable. Run `python manage.py check` and the application test flow after installing `requirements.txt` locally.

## Task 2 – Customer mobile number and profile

### Updated existing files
- `apps/core/forms.py`
  - Made mobile number mandatory on customer signup.
  - Added server-side Indian mobile validation: accepts a 10-digit number or a number prefixed with 91 / +91, validates the first national digit, and stores a canonical `+91XXXXXXXXXX` value.
  - Added `CustomerProfileForm` for editing first name, last name, mobile number and residential address.
  - Preserved the existing login, loan application and payment form behaviour.
- `apps/core/views.py`
  - Kept existing signup flow and now saves the validated, normalized phone number through `SignupForm`.
  - Added customer-only profile view with audit logging after successful edits.
- `config/urls.py`
  - Added `/customer/profile/` route named `customer_profile`.
- `templates/base.html`
  - Added a customer-only My Profile navigation link.

### New files
- `templates/customer/profile.html` – customer profile display and edit page.

### Database changes
- No model/schema change and no migration required. Reuses the existing `User.phone` and `User.address` fields. Existing accounts remain intact; customers with no saved phone number can add one through My Profile.

### Validation notes
- Mobile validation is enforced server-side and is not dependent on browser input attributes.
- Existing phone values are not rewritten automatically. On signup/profile save, the value is normalized to `+91XXXXXXXXXX`.

## Task 3 – Customer loan application form and document submission

### Updated existing files
- `apps/core/models.py`
  - Extended `LoanApplication` with applicant identity snapshots, address, date of birth, employment type, existing-loan declaration/details, optional Aadhaar/PAN numbers, and three supporting-document fields.
  - Added an age property calculated from date of birth. Existing records remain compatible because the added model fields are blank/null/defaulted.
  - Application document fields use private filesystem storage, not the public `MEDIA_ROOT`.
- `apps/core/forms.py`
  - Expanded `ApplicationForm` with product selection, personal/employment/financial information, optional KYC numbers and uploads.
  - Added server-side age, Aadhaar, PAN, file-extension, file-signature and 5 MB size validation.
  - Preserves existing signup, profile, login and payment forms.
- `apps/core/views.py`
  - Updated the customer loan application view to accept multipart uploads, prefill address, and snapshot customer name/email/mobile at submission.
  - Adds a submission audit entry without writing Aadhaar/PAN values into logs and notifies the customer.

### New files
- `apps/core/storage.py` – private document storage; public URL access is deliberately disabled.
- `templates/customer/apply_loan.html` – structured loan application form with prefilled registered customer information, document upload controls and client-side file guidance.

### Database changes
- New `LoanApplication` fields require a migration. From the project root, run:
  - First run `python manage.py makemigrations core` to generate the initial migration from the complete current model definitions.
- For a **fresh database**, run `python manage.py migrate`.
- For an **existing database created by the earlier migration-free project**, back it up, execute the matching SQL file in `database/` to add the 13 new columns, then run `python manage.py migrate --fake-initial` to register the generated initial migration without recreating existing tables. Do not run the SQL upgrade script on a fresh database. Review the migration output before continuing.

### Document security
- Uploaded files are saved under `private_uploads/`, outside the public `media/` directory.
- No public document URL is generated. A future Admin/Collector review task must use an authenticated, permission-checked download endpoint; do not expose these FileField paths directly in templates.
- File checks include permitted extensions, matching PDF/JPEG/PNG signatures and a 5 MB maximum per file. Browser-side checks are supplementary only.

### Validation notes
- Python syntax compilation passed. Django runtime checks and migration generation could not be run in this environment because Django is not installed. Run the migration commands and test upload flows locally before using the application with real customer data.

## Task 4 – Individual Collector loan permissions

### Updated existing files
- `apps/core/models.py`
  - Added `CollectorLoanPermission`, a one-to-one permission profile for each Collector.
  - Added `LoanApplication.assigned_collector` so application visibility can be restricted to the Collector explicitly assigned to it.
  - Defaults: view, review, edit, approve, reject and modify terms enabled; activate loans disabled.
- `apps/core/views.py`
  - Creates default permission records for new and existing Collectors.
  - Added Admin-only permission update endpoint with audit logging.
  - Allows Collectors to see only assigned applications and enforces individual view/review/approve/reject permissions server-side.
  - Collector approval does not activate a loan unless the separate activation permission is enabled. Admin behaviour remains unchanged.
- `config/urls.py`
  - Added the Admin-only Collector permission update route.
- `templates/admin/collectors.html`
  - Added individual permission controls for each Collector.
- `templates/admin/applications.html`
  - Shows only action buttons the current Collector is allowed to use; server-side checks remain authoritative.

### New files
- `database/task4_existing_postgresql.sql` – schema upgrade for existing PostgreSQL databases.
- `database/task4_existing_sqlite.sql` – schema upgrade for existing SQLite databases.

### Database changes
- Adds `assigned_collector_id` to `core_loanapplication`.
- Adds `core_collectorloanpermission` with independent flags and audit metadata.
- Back up the database and run the SQL file matching your database before using the new permission screen. Do not run both scripts. For SQLite, the script is intended for the existing project schema where this column has not already been added.

### Scope note
- Task 4 establishes permission storage and enforcement. The Admin assignment control and full application review/edit interface are part of the following application-review task. Until an application is assigned, it is visible to Admin but not to any Collector.

### Validation
- Python syntax compilation passed. Django runtime checks and database integration tests were not available in the build environment; run `python manage.py check` and test each permission combination locally.


## Task 5 – Complete loan application review workflow

### Updated existing files
- `apps/core/models.py` – added proposed terms, reviewer/approval/rejection/activation timestamps, review notes, separate approver/rejector attribution and immutable application revision records. Original requested terms remain unchanged.
- `apps/core/forms.py` – added proposed-terms validation and review-note form.
- `apps/core/views.py` – added application detail, permission-aware term editing, notes, Admin assignment, status transitions, separate approval/activation and authenticated private-document viewing.
- `apps/core/services.py` – loan activation now uses the approved proposed terms when present and records activation time.
- `config/urls.py` – added detail, terms, note, assignment and private document routes.
- `templates/admin/applications.html` – replaced inline decision controls with a full review-page link.

### New files
- `templates/admin/application_detail.html` – complete application review screen.
- `database/task5_existing_sqlite.sql` and `database/task5_existing_postgresql.sql` – existing-database schema upgrade scripts.

### Workflow and security
- Admin can assign an application to an active Collector. Collectors can open only applications assigned to them and still require their Task 4 permissions for review/edit/terms/approve/reject/activate actions.
- Aadhaar and PAN are masked by default. Uploaded documents are served only through an authenticated role/assignment-checked endpoint; document views are audited.
- Requested terms are preserved. Reviewers save proposed terms separately; activation uses those proposed terms when set.
- Approval and activation are separate actions. Rejection and document requests require a reason.
- Notes, assignment, term revisions and decisions are recorded in audit/history records.

### Database changes
- Existing DB: back up first, then run the matching Task 5 SQL script after Task 3 and Task 4 upgrade scripts. Do not run the Task 5 script on a fresh DB.
- Fresh DB: generate migrations from the complete current models using `python manage.py makemigrations core`, then `python manage.py migrate`.
- The repository has no committed initial migration; follow the existing project's initial-migration procedure for a database already created before migrations were introduced.

### Validation
- Python syntax compilation and ZIP integrity checks passed. Django runtime/migration tests could not be executed in this environment because Django is not installed.

## Task 6 – Collector creation, UPI destination and account administration

### Updated existing files
- `apps/core/forms.py` – added `CollectorCreationForm` with unique email validation, normalized Indian mobile number, basic UPI VPA format validation, password confirmation and Django password validators; includes optional group, supervising permission and active state.
- `apps/core/views.py` – replaced the minimal Collector creation handler with validated transactional creation; generates the existing automatic Collector ID through the User model, assigns the selected group, creates default loan permissions, leaves UPI approval pending, and records audit details. Added Admin-only UPI approval/revocation and Collector activation/deactivation handlers.
- `config/urls.py` – added Admin-only routes for UPI approval and Collector account status.
- `templates/admin/collectors.html` – complete Collector creation form and management table showing Collector ID, contact details, UPI approval, group, supervisor status, active/inactive state and individual Task 4 permissions.

### Existing fields reused; no model migration
- `User.phone`, `User.upi_id`, `User.upi_approved`, `User.is_supervisor`, `User.is_active`, `User.public_id` and `CollectorGroup` already existed in the Task 5 project.
- Collector IDs continue to be generated by the existing `User.save()` logic. Existing Collector IDs are not rewritten.
- UPI approval defaults to false. Admin approval is a manual administrative attestation after independent verification; syntax validation is not proof of UPI ownership or payment settlement.
- The selected Collector group is assigned through the existing `CollectorGroup.members` relation.
- Existing `CollectorLoanPermission` defaults and permission editing are preserved.

### Database changes
- No schema changes and no migration are required for Task 6.

### Validation
- Python syntax compilation and ZIP integrity checks passed. Django runtime checks and database integration tests must still be run in the local project environment.


## Task 7 – Password management and account recovery

### Updated existing files
- `apps/core/models.py` – added `User.must_change_password`, default false for existing customers/admins and ordinary new signups.
- `apps/core/views.py` – added authenticated password change using Django's `PasswordChangeForm`, updates the current session safely, clears the forced-change flag, and audits successful changes. Login redirects users with the temporary-password flag to the change-password page. Newly created Collectors are marked to change their temporary password.
- `apps/core/middleware.py` – restricts a Collector with a temporary password to the password-change, logout and password-reset flow until the password is changed.
- `config/settings.py` – enabled the middleware and configurable email settings. Console email is the safe local-development default; configure SMTP for production.
- `config/urls.py` – added password change and Django's token-based password reset routes.
- `templates/auth/form.html` and `templates/base.html` – added Forgot Password and Change Password navigation.

### New files
- `templates/auth/password_change.html`
- `templates/auth/password_reset.html`
- `templates/auth/password_reset_done.html`
- `templates/auth/password_reset_confirm.html`
- `templates/auth/password_reset_complete.html`
- `templates/auth/password_reset_email.html`
- `templates/auth/password_reset_subject.txt`
- `database/task7_existing_postgresql.sql` and `database/task7_existing_sqlite.sql`

### Security behaviour
- Django's configured password validators are used for password changes and resets.
- Password reset uses Django's one-time, time-limited token flow. The app does not reveal whether an email address exists.
- Django's password-hash session invalidation logs out other sessions after a password change; the current session is retained with `update_session_auth_hash`.
- New Collector temporary passwords must be changed before the rest of the application can be accessed. Existing accounts are not forced to reset.
- Local development uses the console email backend by default. Production must configure a real SMTP provider and HTTPS.

### Database changes
- Add `must_change_password` to `core_user` using the matching Task 7 SQL script for an existing database. For a fresh database, generate and apply migrations normally. If migration history already exists, run `makemigrations core` then apply the generated migration after applying the SQL column change with `migrate --fake` for that specific migration. If this project is still using the migration-free existing-schema procedure, apply the SQL and follow the existing initial-migration/fake-initial procedure documented above.

### Validation
- Python syntax compilation and ZIP integrity checks passed. Django runtime checks and email delivery tests must be run locally.


## Task 8 – Active receiving Collector, permissioned switching and payment attribution

### Updated existing files
- `apps/core/models.py`
  - Added `ActiveCollectorAssignment.upi_id_snapshot` so each assignment retains the UPI destination that was selected at the time.
  - Added a conditional unique constraint (`one_active_receiving_collector`) that permits only one row with `ended_at IS NULL`, including on fresh databases.
  - Added `Payment.receiving_upi_id` to retain the destination used when a payment was submitted/recorded.
- `apps/core/forms.py`
  - Added a separate receiver-switch permission to Collector creation. It can only be granted when Supervising Collector privileges are enabled.
- `apps/core/views.py`
  - Updated customer UPI payment submission and staff-recorded payments to snapshot both the receiving Collector FK and the assignment's UPI destination.
  - Reworked the receiving Collector screen to permit Admin or a Supervising Collector with `can_switch_receiver=True` only.
  - Only active Collectors with Admin-approved, non-empty UPI IDs are eligible.
  - Assignment changes close the prior active assignment, create a new history row, snapshot the UPI destination, and write an audit log. The database partial unique index prevents concurrent multiple-active assignments.
  - Added an Admin endpoint to configure Supervisor and receiver-switch permissions for existing Collectors.
- `config/urls.py` – added the Admin receiver-permission endpoint; retained the receiving-Collector route for role-checked Admin/Supervisor access.
- `templates/admin/collectors.html` – added controls for enabling Supervising Collector status and receiver-switch permission.
- `templates/admin/active_collector.html` – added current Collector contact/UPI details, eligibility-based selector and assignment history.
- `templates/base.html` – shows Receiving Collector navigation only to authorized Supervising Collectors.
- `templates/customer/loans.html` and `templates/admin/dashboard.html` – display the assignment's UPI snapshot.
- `templates/admin/payments.html` – displays the payment's stored receiving UPI snapshot alongside the receiving Collector.

### New files
- `database/task8_existing_sqlite.sql` – existing SQLite schema upgrade.
- `database/task8_existing_postgresql.sql` – existing PostgreSQL schema upgrade.

### Database update
- Existing database: back up first, then run only the Task 8 SQL script matching your database, after Task 7's schema upgrade. It adds the payment UPI snapshot and assignment UPI snapshot, closes duplicate active assignment rows (retaining the newest row), initializes the current active assignment snapshot from the current Collector UPI, and creates a unique partial index to enforce one active assignment. Historical assignment UPI values and pre-Task-8 payment UPI values are left blank when they cannot be reconstructed accurately.
- Fresh database: generate migrations from the complete models (`python manage.py makemigrations core`) and apply them (`python manage.py migrate`). The conditional unique constraint is included in the model and therefore in the generated migration.

### Security and attribution
- UPI format validation and Admin approval do not prove UPI ownership or payment settlement. Actual settlement verification still requires a payment gateway/bank integration and verified webhook.
- Each new payment retains the receiving Collector FK and UPI ID snapshot; changing the active Collector later does not rewrite old payment attribution.
- Only Admin or a Collector with both `is_supervisor=True` and `can_switch_receiver=True` may switch the active receiving Collector. Admin can configure these flags individually.

### Validation
- Python source compilation passed.
- The Task 8 SQLite SQL upgrade was executed against a representative schema; it added the columns, closed duplicate active rows, backfilled only the current assignment snapshot, and enforced the single-active-row index (duplicate active insertion was rejected).
- Django runtime checks and PostgreSQL integration tests could not be run in this environment because Django/PostgreSQL are unavailable. Run `python manage.py check`, generate/apply migrations on a fresh test DB, and execute the SQL upgrade on a backup copy of the existing DB before production use.

## Task 9 – Premium responsive UI redesign
- Rebuilt the shared `templates/base.html` shell with a rounded translucent navy navigation bar, brand mark, responsive collapse behaviour, cleaner account actions, semantic page regions and a flex-based footer that stays at the bottom without covering page content.
- Replaced `static/css/style.css` with a unified responsive design system using the UPAY navy/green palette, Inter typography, consistent spacing, rounded cards, refined dashboards, forms, tables, alerts, buttons, empty states and mobile/tablet breakpoints.
- Applied shared styling consistently across public, Customer, Collector, Super Admin, authentication and shared workspace templates without changing their business logic or routes.
- Added accessible navigation labels, focus states, reduced-motion support and mobile-friendly table scrolling.
- No database or migration changes in this task.


## Task 10 – Dynamic company branding, logo upload and footer refinements

### Updated existing files
- `apps/core/models.py` – added singleton-style `CompanySettings` with company name, tagline, logo and update timestamp; uses unique generated logo filenames and deletes the replaced logo after the database transaction commits.
- `apps/core/forms.py` – added `CompanySettingsForm` with accepted logo file types and clearable replacement support.
- `apps/core/views.py` – added Admin-only branding settings view with multipart upload handling and audit logging.
- `apps/core/admin.py` – registered company branding settings in Django Admin.
- `config/settings.py` – added the shared branding context processor.
- `config/urls.py` – added `/management/settings/branding/`.
- `templates/base.html` – displays the uploaded logo and configured company name/tagline in the navbar and footer across all portals; added Admin Settings navigation and footer quick links.
- `static/css/style.css` – added responsive logo sizing, brand preview and footer styling.

### New files
- `apps/core/validators.py` – 2 MB file-size limit; PNG/JPEG content verification; SVG XML validation rejecting script/active elements, event handlers, external references and CSS URL references.
- `apps/core/context_processors.py` – provides the singleton brand settings to templates; gracefully falls back while the table has not yet been migrated.
- `templates/admin/company_settings.html` – Admin logo/name/tagline management page with current preview.
- `database/task10_existing_sqlite.sql` and `database/task10_existing_postgresql.sql` – create and initialize the company settings table for existing migration-free databases.

### Database changes
- Adds `core_companysettings`. Existing database: back up first and execute only the SQL script matching the database. Fresh database: generate/apply Django migrations from the complete model definitions. The repository still has no committed initial migration, so follow the project's existing initial-migration/fake-initial procedure if creating migration history for an existing schema.
- Logo files are stored under `MEDIA_ROOT/branding/`; production deployments must configure persistent media storage and serve media securely.

### Security and validation
- Only Super Admins can upload or replace branding. File type is checked by extension and content; raster logos are verified with Pillow; SVG content is restricted to a conservative subset. The upload is capped at 2 MB.
- Logo replacement uses a unique filename and removes the prior file after a successful DB commit.
- No customer, Collector, loan, application or payment records are modified.
- Python syntax and archive integrity checks passed. Django runtime, browser rendering and actual file-upload tests must be completed locally.


## Task 11 – Security, integrity and compatibility audit

- Scoped Collector collection forms and customer directory to assigned loans/applications.
- Added payment amount, duplicate UPI reference and outstanding-balance validation; rechecks balance under a database transaction before recording/verifying.
- Prevented incomplete verified-payment allocation from committing.
- Made payment verification, Collector permission changes and logout POST-only.
- Added safe response headers for private application documents and forced PDF downloads.
- Hardened SVG logo validation against declarations, styles and embedded/external resource elements.
- Added safer production security defaults and disabled Django development media serving outside DEBUG.
- Made Django Admin views of financial, application, assignment, revision and audit records read-only; disabled user deletion.
- Added a regression-test suite and documented the remaining migration/production checks.

See `AUDIT_REPORT_TASK11.md` for the detailed findings, corrected files, validation limits and remaining production requirements.


## Task 11.1 – Customer EMI and next-payment calculation
- Customer My Loans now displays the next payable amount rather than pre-filling the full loan balance.
- The payment form defaults to the calculated next-payment amount while still allowing a smaller or larger payment up to the outstanding loan balance.
- Verified payments continue to allocate oldest-installment-first through the immutable payment allocation ledger.
- Underpayment carries the unpaid shortfall into the next suggested payment; overpayment is credited to the following installment.
- Original installment schedule rows are not rewritten.
- Added regression tests for normal, short and extra payments.


## Task 11.2 – Customer UPI payment experience
- Added a two-step customer payment flow with an explicit confirmation page.
- Generates a UPI deep link using the approved receiving Collector UPI snapshot and entered amount.
- Customer returns to the browser and submits the actual amount paid; UTR/reference is optional.
- Signed, short-lived payment intent binds the customer, loan, receiving Collector and UPI snapshot.
- Prevents duplicate submission of the same intent and duplicate non-empty UTR values.
- Payment remains PENDING until independently verified; app launch/return is not treated as settlement.


## Task 11.3 – Supervising Collector access and payment verification
- Supervising Collectors can view applications assigned to Collectors in their shared Collector Groups, subject to their own `can_view_applications` permission.
- Application detail, document access, notes, proposed-term edits and decisions use the same group-scoped access check; individual review, edit, approve, reject and activation permissions remain enforced.
- Added per-Collector `can_verify_payments` permission (default OFF).
- Added a Collector payment view scoped to payments received or recorded by the Collector or their supervised group.
- Authorized Collectors can verify/reject only payments in their scope; processing remains transactional and audited.
- Collector dashboard totals now use the Collector's own/group scope rather than global totals.
- Added Task 11.3 SQLite and PostgreSQL existing-database upgrade scripts.


## Task 11.3 – Supervising Collector access and payment verification
- Supervising Collectors can view applications assigned to Collectors in their shared Collector Groups, subject to their own `can_view_applications` permission.
- Application detail, document access, notes, proposed-term edits and decisions use the same group-scoped access check; individual review, edit, approve, reject and activation permissions remain enforced.
- Added per-Collector `can_verify_payments` permission (default OFF).
- Added a Collector payment view scoped to payments received or recorded by the Collector or their supervised group.
- Authorized Collectors can verify/reject only payments in their scope; processing remains transactional and audited.
- Collector dashboard and reports now use the Collector's own/group scope rather than global totals.
- Added Task 11.3 SQLite and PostgreSQL existing-database upgrade scripts.


## Task 11.4 — Cash Collection & Payment Ledger
- Added a dedicated customer-first cash collection workflow for Collector and Super Admin users.
- Added active-loan selection filtered by customer and role/team collection scope.
- Cash collection entries are pending until independent verification and are recorded with collector attribution, audit log, and customer notification.
- Verified cash payments use the existing immutable oldest-due-first allocation ledger and flow into Admin, Collector, and Customer payment histories.
- Updated Collector/Admin dashboard shortcuts and README. No schema changes or migrations required.


## Task 11.5 — Verified Payment PDF Receipts
- Added a downloadable PDF receipt for verified payments, including payment/customer/loan identifiers, amount, method, reference, receiving Collector and UPI snapshot, recorder/verifier, and installment allocation details.
- Added receipt links to the Customer payment history and Admin/Collector payment management views.
- Enforced ownership for Customers, own/team collection scope for Collectors, and full access for Super Admins.
- Pending, rejected, or otherwise unverified payments cannot produce a final receipt.
- Added private no-store response headers and `reportlab` as a dependency. No database schema changes or migrations required.
- Added receipt access regression tests.


## Task 11.6 – Customer Loan Statement & Account Ledger

### Updated files
- `apps/core/views.py`
  - Added a loan statement view with strict access checks: customers can view only their own loan; Collectors can view loans assigned to themselves or their supervised Collector group; Admin can view all loans.
  - Statement includes contract summary, immutable EMI schedule, payment history, allocation breakdown, verified paid total, pending verification total, and outstanding balance.
  - Added a private/no-store downloadable PDF statement generated from the same scoped loan data. Pending payments are clearly disclosed and excluded from paid/outstanding calculations.
  - Collector customer directory prefetches only loans within that Collector's scope.
- `config/urls.py`
  - Added `/loans/<loan_id>/statement/` route. Use `?format=pdf` to download the statement.
- `templates/customer/loans.html`
  - Added a View account statement link for each customer loan.
- `templates/customer/loan_statement.html` (new)
  - Added the responsive account statement with summary cards, EMI schedule, transactions, allocations and receipt links.
- `templates/collector/customers.html`
  - Added statement links for loans within the Collector's scope.
- `templates/admin/payments.html`
  - Added a statement link beside each loan reference.

### Database changes
- No model/schema changes; no migration required.

### Financial treatment
- Only `VERIFIED` payments are included in paid totals and reduce outstanding balances. `PENDING`, `REJECTED`, and `REVERSED` entries remain visible in transaction history but are not counted as received funds. Installment schedule rows and payment allocations are displayed as stored; the statement does not mutate ledger data.

### Validation
- Python source compilation passed.
- ZIP integrity checked.
- Django runtime checks and automated tests were not run because Django is not installed in this build environment. Run `python manage.py check` and the role-based statement/PDF flows locally after installing `requirements.txt`.

## Task 11.7 — Overdue EMI management and reminders

- Added a shared overdue calculation based on due date and remaining verified allocation balance; installment schedule rows remain immutable.
- Added scoped Collector / Super Admin overdue list, overdue amount totals, and manual in-app reminder action.
- Customer My Loans now highlights overdue installments and unpaid amounts.
- Added `send_emi_reminders` daily management command with per-installment audit-log deduplication.
- Reminder delivery is in-app only; no SMS/WhatsApp provider or schema migration was introduced.


## Task 11.8 – Payment Reconciliation & Financial Reports

- Expanded the shared reports page with date filters, daily verified collection totals, Collector-wise totals, Cash/UPI/other method summaries, pending and rejected payment totals, payment transaction history, and loan repayment performance.
- Added Excel (.xlsx) and PDF exports for the selected date range. Added `openpyxl` as an explicit dependency.
- Preserved role scoping: Collectors see only payments received/recorded by their team and loans assigned to their team; Super Admin sees all records.
- Added Reports navigation links for Collector and Super Admin. No database schema changes or migrations.
- Reconciliation totals reflect internal VERIFIED payment records; external bank/UPI settlement matching is not claimed.

## Task 11.9 – Notifications & Communication Management

### Updated existing files
- `apps/core/views.py`
  - Added a role-neutral personal notification inbox with All / Unread / Read filters.
  - Added recipient-only mark-as-read and mark-all-as-read POST actions.
  - Added an Admin-only announcement workflow for all active users, Customers or Collectors; every broadcast is recorded in the append-only audit log.
  - Customer UPI payment submissions now notify the snapshotted receiving Collector that a payment is awaiting independent verification.
  - Payment verification/rejection continues to notify the customer and now also notifies the recording/receiving Collector where applicable.
- `apps/core/context_processors.py` – exposes the signed-in user's unread notification count.
- `config/urls.py` – added inbox, read-status and Admin broadcast routes.
- `templates/base.html` – added a notification navigation link with an unread badge.

### New files
- `templates/shared/notifications.html` – responsive personal inbox, read/unread controls, Admin broadcast form and recent global delivery history.

### Security and delivery behaviour
- Users can only mark their own notifications as read.
- Only Admin can send broadcast announcements or view global notification delivery history.
- Broadcast recipients are limited to active accounts and the selected role scope.
- Existing loan decision, payment, Collector assignment and overdue EMI notification events are retained.
- Notifications are in-app only. Email, SMS and WhatsApp delivery are not represented as active integrations.
- No database schema changes or migrations are required.

### Validation
- Python syntax compilation and ZIP integrity checks passed. Django runtime checks and database integration tests must still be run in the local project environment.

## Task 11.10 – Audit Logs & Security Management
- Expanded the Super Admin audit dashboard with action, entity, actor ID and date-range filters, pagination, and Excel/PDF exports.
- Recorded successful and failed sign-in attempts and sign-outs. Failed-login records store account-match classification and request metadata only; passwords are never recorded.
- Added security middleware to record authenticated 403 authorization denials with endpoint, method, IP and user-agent metadata.
- Added an Audit & Security navigation entry for Super Admins.
- Preserved the existing append-only AuditLog model and financial/application audit events; no database schema changes or migrations required.
- Added tests for role restrictions, denied-access logging, audit filtering, login/logout events and password non-disclosure.

## Task 11.11 – Data Backup & Recovery Management

### Updated existing files
- `apps/core/views.py` – added an Admin-only backup dashboard, manual backup action, protected download endpoint, backup-file inventory and audit history.
- `config/urls.py` – added backup management and download routes.
- `templates/base.html` – added Admin-only Backups navigation.
- `README.md` – documented manual/daily backup setup, Windows Task Scheduler, cron, restore procedure and operational limitations.
- `.gitignore` – excludes local backup folders and database dump files.

### New files
- `apps/core/backup_utils/service.py` – consistent SQLite snapshot support and PostgreSQL custom-format `pg_dump`; guarded restore helper with SQLite integrity check.
- `apps/core/management/commands/create_upay_backup.py` – CLI backup command with audit history.
- `apps/core/management/commands/restore_upay_backup.py` – explicit-confirmation CLI restore command.
- `templates/admin/backups.html` – Admin backup and recovery dashboard.

### Security and recovery rules
- Only Super Admin can create backups through the UI or download listed backup files.
- Restore is intentionally CLI-only and requires `--confirm`; the source must be a file inside the configured backup directory.
- Backup directory permissions are tightened where supported; backup files are excluded from Git.
- PostgreSQL uses `pg_dump`/`pg_restore`; credentials are passed through `PGPASSWORD`, not command-line arguments.
- Backup history uses the existing append-only `AuditLog` model. No new model, database column or migration is required.
- Local backup storage alone is not disaster recovery. Production deployments should configure encrypted off-site copies, retention and periodic restore drills.

### Validation
- Python compilation and archive integrity checks passed.
- Django runtime checks, database integration and actual pg_dump/pg_restore execution were not run in the build environment because Django and configured database services/client binaries are not available here. Execute the documented backup and restore drill in a staging environment before production use.

## Task 11.12 – System Settings & Application Configuration
- Added singleton `SystemConfiguration` JSON-backed settings record.
- Added Admin-only System Settings page for currency/time zone, loan defaults, payment and notification switches, session timeout, upload limit and maintenance mode.
- Added maintenance-mode middleware with Super Admin bypass and safe authentication/health/static exemptions.
- Applied configured session expiry and recorded configuration updates in AuditLog.
- Added navigation entry and maintenance page; existing loan contracts and EMI schedules remain unchanged.
- New table is created using `python manage.py migrate --run-syncdb`; no existing financial tables are altered.

## Task 11.13 – Cross-role integration & regression testing

- Added regression tests for Customer loan-statement ownership and Admin-wide statement access.
- Added Supervisor group-scope and unrelated-Collector denial tests for statements and payment lists.
- Added notification inbox privacy and cross-user read-state protection tests.
- Added pending-payment accounting, Admin verification/allocation/notification, and Collector payment-verification permission tests.
- Added `TASK_11_13_INTEGRATION_TEST_PLAN.md` and documented automated/manual acceptance procedures in README.
- Confirmed the statement endpoint uses `_collector_team_ids()` for Supervising Collector team access.
- No database schema changes or migrations introduced.
- Build checks: Python compileall and AST parsing passed. Django test suite and `manage.py check` were not executable because Django is not installed and package installation is unavailable in the build environment.

## Task 12 — Final integration and production readiness
- Added a database-aware `/health/` endpoint returning HTTP 200 only when a database query succeeds, otherwise HTTP 503.
- Added a health endpoint regression test.
- Corrected `.env.example` inline comment parsing and added `.env.production.example` with deployment placeholders.
- Added `TASK_12_PRODUCTION_READINESS.md` covering role acceptance, end-to-end financial checks, security, backup/restore drills, deployment setup and release gates.
- No database schema changes or migrations introduced by Task 12.
- Runtime Django/PostgreSQL/browser/deployment tests remain to be run in the target environment.


## Task 12.1 – Approval sanction, payment verification and mobile fixes

- Changed new application approval into one atomic approval-and-sanction workflow: the loan account and complete immutable EMI schedule are created before the application is marked `ACTIVE`.
- Approval notification now confirms the sanctioned loan account number and directs the Customer to My Loans. The loan service no longer sends a duplicate activation notification.
- Made loan activation idempotent for an application and retained a restricted legacy sanction action for applications approved under the previous two-step workflow. Legacy approved applications without a loan are now visibly identified in the Customer My Loans page.
- Fixed the global form busy-state JavaScript to preserve the clicked submit button's name/value before disabling it. This protects `decision=verify` and `decision=reject` on payment review forms.
- Added regression tests for automatic loan creation and EMI schedule creation, payment verification/allocation/customer notification, and Collector approval permission without the legacy separate activation permission.
- Added mobile overflow/layout refinements and documented LAN-based phone testing, deployment settings and the manual acceptance sequence in `MOBILE_TESTING_AND_PAYMENT_FIXES.md`.
- No database schema changes or migrations introduced.
- Python compilation and AST parsing passed. JavaScript syntax check passed. Django runtime tests were not run because Django is unavailable and package installation failed due unavailable package-index network access. Real UPI settlement, PostgreSQL and physical-device tests remain required in the user's environment.

## Task 12.2 – Runtime test feedback fixes
- Fixed the Collector payment list template when `Payment.recorded_by` is null (customer-originated payments can legitimately have no recorded-by user). The template now displays `Customer` without dereferencing `None`.
- Updated Supervisor approval regression tests to match the selected automatic-sanction workflow: successful approval must result in an `ACTIVE` application, one linked loan, an EMI schedule matching the selected duration, activation timestamp, and customer notification.
- Added assertions for automatic sanction of unassigned applications approved by an authorized Supervisor; the new loan is assigned to the acting Supervisor.
- Added a regression assertion that the payment list renders customer-originated payments without a recorded-by user.
- No database schema changes or migrations.

## Task 12.5 – Company Merchant UPI QR and pending-payment fix
- Replaced customer-facing direct UPI deep-link launch and diagnostic variants with a dynamic company Merchant UPI QR and same-device Copy UPI ID workflow.
- Added company Merchant UPI ID and payee display name to Super Admin System Settings; customer funds are routed to this configured company VPA, not a Collector's personal UPI ID.
- Changed active Collector assignment semantics to payment-verification assignment only; it no longer determines the UPI destination.
- Customer payment submissions remain `PENDING` / **Verification Pending**, do not allocate EMI or reduce loan balance, and preserve the existing authorized Collector/Admin verification workflow.
- Applied the configured company Merchant VPA to staff-entered UPI records as well.
- Added QR/pending-payment regression tests and `TASK12_5_PAYMENT_PENDING_FIX.md`.
- Added `qrcode[pil]` dependency. No database schema changes or migrations required.
- Python compilation and QR generation smoke test passed. Full Django tests could not run because Django is not installed in this build environment and package installation is blocked by unavailable network access. Real bank/UPI acceptance still requires testing with the company's active merchant VPA.

## Task 12.6 — Same-phone UPI QR share and Gallery flow

### Updated files
- `templates/customer/upi_payment.html`
  - Added **Open UPI App / Share QR** using the Android/browser Web Share API with the generated QR PNG when file sharing is supported.
  - Added a direct **Download QR Image** fallback.
  - Added clear same-phone instructions: UPI app → Scan & Pay → Gallery → select QR image.
  - Preserved Copy UPI ID as a fallback for apps that do not import QR images from Gallery.
- `TASK_12_6_UNIVERSAL_UPI_QR_SHARE.md`
  - Documents compatibility limitations, HTTPS requirement, and payment-verification rules.

### Database changes
- None. No migration required.

### Compatibility note
- Android does not provide one universal public intent that opens the internal scanner/gallery in every UPI app. The implementation shares the QR image through the system share sheet where supported and provides a download/gallery fallback; app behavior varies.
- Web Share with files normally requires HTTPS. On HTTP, use Download QR.

### Validation
- JavaScript/template source review and Python syntax compilation are performed in this build. Full Django runtime tests require the project's installed dependencies and configured database.

## Version 12.6 – Active Collector UPI destination correction
- Customer QR payment initiation now uses the currently selected Active Collector's approved UPI ID.
- Admin must approve a Collector UPI ID before that Collector can be selected as the active receiver.
- Active Collector changes affect future QR initiations; each payment retains the receiving Collector and UPI ID snapshot from initiation.
- Removed the requirement to configure a separate Company Merchant UPI ID for this collection flow.
- Standard UPI QR sharing/download remains the cross-app fallback; there is no universal Android API to force-open every UPI app's internal QR scanner.


## Version 12.6.2 – Gallery QR fallback\n- Removed direct UPI intent as the primary payment action because the receiving bank/app is restricting that route.\n- Made Save QR to Phone the primary action and added supported image sharing.\n- Added explicit Scan & Pay → Gallery instructions.\n- Payment remains pending until independently verified.\n

## Task 12.6.3 – Payment verification lifecycle
- Clarified customer return/submission as Verification Pending, never automatically Paid.
- Clarified reviewer actions: Confirm received or Mark failed / not received with a reason.
- Displayed rejected records as Failed / Not received without changing stored status values or requiring a migration.
- Documented bank dispute/reversal handling when customer is debited but receiver is not credited.


## Version 12.6.4 – UPI Bill Review and App Handoff
- Added a bill-style review showing loan, active Collector payee, UPI ID and exact amount.
- Added Open UPI App using the existing standard pre-filled UPI payment URI.
- Added Decline / Cancel payment action that returns to My Loans without submitting payment.
- Preserved QR Gallery fallback and the existing Verification Pending → Collector/Admin bank check → Verified or Failed workflow.
- Documented that standard UPI intent is not a provider-generated collect request; true collect requests require an eligible PSP/acquirer integration.
- No database schema changes or migrations.


## Task 12.6.5 – Collector Personal UPI Profile
- Added Collector self-service UPI profile submission.
- UPI changes reset Admin approval; existing Active Collector and payment snapshots remain immutable.
- Reused existing User fields; no migration required.


## Version 12.6.6 – Customer-entered UPI amount and app chooser
- Pay Now opens Payment Bill directly, with no amount entry on Loan Review.
- Bill shows outstanding balance and Active Collector Personal UPI destination.
- Separate GPay, PhonePe, Paytm and BHIM best-effort app links; amount omitted from all app intents and QR.
- Customer enters amount in UPI app and submits actual amount/optional UTR after returning.
- Admin and authorized Supervisors can correct only pending amounts with mandatory reason and append-only audit logging.
- Verified/rejected payments remain immutable; EMI allocation remains after bank-credit verification only.
- No database schema changes.

## Version 12.7.1 – Customer Portal Redesign
- Reworked the customer My Loans page into a simplified responsive loan-card layout.
- Customer loan summaries expose only Principal Amount, Weekly Installment Amount (or Installment Amount for non-weekly legacy schedules), Current Outstanding, and the existing Pay Now action.
- Removed customer-visible interest, total repayment, amount paid, next due, overdue installment detail, installment schedule, payment history, account statement link, and PDF download link.
- Simplified the customer dashboard to show the same three allowed per-loan financial values; removed aggregate Total Paid and Remaining Balance cards.
- Blocked customer access to detailed loan statement HTML and PDF endpoints; management statement access remains scoped to Collector/Admin.
- Preserved loan application, payment submission route, existing records, and database schema.


## Task 12.7.2 – Customer Payment Amount & Dummy Checkout
- Replaced customer-facing Collector UPI bill/app handoff with a customer-entered payment amount page.
- Added a review-to-checkout flow and test-only dummy checkout outcomes: simulated success, pending, and failure.
- Dummy checkout creates immutable payment attempts using the existing Payment table; no database schema migration is required.
- Simulated success and pending remain `PENDING` and do not allocate funds or reduce outstanding. Simulated failure is recorded as `REJECTED`.
- Only the existing authorized payment verification workflow can mark a pending payment as verified and allocate it.
- Added signed-format idempotency token validation, duplicate submission protection, customer ownership checks, audit entries, and customer notifications.
- Added `DUMMY_CHECKOUT_ENABLED`; defaults to enabled only when `DEBUG=True`, and defaults off in production. Explicitly enable only in a controlled test environment.
- PhonePe and all live payment gateway integrations remain disabled/on hold.

## Version 12.7.3 – Payment Allocation & Outstanding Calculation
- Hardened verified-payment allocation with row locking and atomic rollback.
- Added oldest-due-first allocation for partial and excess payments.
- Added payment/installment boundary validation and allocation audit details.
- Added regression tests for partial, excess, pending, duplicate, cross-loan, and rollback cases.
- No database schema changes or migrations.


## Version 12.7.4 – Retire Active Collector and Personal UPI Dependencies\n- Removed personal UPI and Active Collector routing from active UI, forms, views, and URLs.\n- Kept historical database columns/tables and payment attribution snapshots intact to avoid data loss.\n- Kept company-level merchant UPI configuration separate from Collector personal UPI.\n- Added regression tests for removed routes, Collector form fields, and retained legacy history.\n
## Task 12.7.5 — Collector Permission Management
- Added individual Collector permission controls with least-privilege defaults for new accounts.
- Preserved legacy access for existing Collectors until Admin explicitly saves a revised permission set.
- Added audit history for complete permission updates and server-side checks for protected Collector workflows.
- No schema migration; expanded flags are persisted in the existing append-only AuditLog JSON details.

## Task 12.7.6 — Super Collector Management
- Added a separate Super Collector dashboard and delegated team-management page using the existing `is_supervisor` designation.
- Super Collectors can manage normal Collector membership, account status, and permissions only within their assigned groups.
- Added backend scope checks, delegated permission audit entries, and regression tests.
- Admin retains Super Collector designation and group assignment authority; no new role or database schema migration.

## 12.7.7 — Installment Term Management
- Enabled Admin and Super Collector editing of proposed installment terms before approval, subject to Super Collector group scope.
- Preserved normal Collector permission checks and immutable active/sanctioned schedules.
- Added actor/scope context to term-update audit entries.
- No schema migration.


## Task 12.7.8 – Installment Plan Configuration During Approval
- Removed customer control of installment frequency and duration from the application form.
- Added reviewer-entered installment amount and first due date to proposed terms.
- Approval requires frequency, amount, duration, and first due date; schedule uses the entered amount and frequency.
- Added additive SQL upgrade scripts for existing PostgreSQL and SQLite databases.

## Task 12.7.9 – Payment & Financial Audit Improvements

- Added an Admin-only per-payment audit trail with payment identity, recorder/verifier, timestamps, installment allocations, and chronological payment AuditLog events.
- Added an Audit trail link to each payment in the Admin payment management screen.
- Enriched payment verification audit entries with previous/new status, transaction identifiers, verifier role/time, rejection reason, and allocation total.
- Enriched pending amount-correction audit entries with payment ID, old/new amounts, correction reason, actor role, and timestamp.
- No database schema changes; existing append-only audit records and payment allocations are preserved.


## V12.9 (source build)
- Added Navi-targeted Android UPI intent with standard UPI fallback.
- Added responsive navigation/footer, branding integration in System Settings, session persistence, customer card updates, weekly-interest term entry and overdue notification recipients.
- See `V12_9_RELEASE_NOTES_AND_DEPLOYMENT.md` for verification and migration-dependent work not included.


## V12.9.1 – Customer/Admin/Collector and responsive UI updates
- Built incrementally from the V12.9 Direct Navi UPI archive.
- Added customer weekly-interest/current-balance display and payment confirmation notifications/redirect.
- Aligned loan display ID suffix with the linked global application ID.
- Tightened Collector payment, edit, and view permissions; added final-maturity overdue notification behavior.
- Added required Aadhaar/PAN image uploads, sticky navigation, responsive control wrapping, footer refinements, local network hosts, and Windows run command.
- See `V12_9_1_RELEASE_NOTES_AND_DEPLOYMENT.md` for limitations and deployment cautions.

## V12.9.1.2 – Customer Pay Now, signed-in navigation, and interest-first ledger
- Fixed Dashboard Pay Now availability context to match My Loans.
- Signed-in logo/company link and public/login/signup routes now return authenticated users to Dashboard.
- Added a verified-payment interest-first ledger: accrued interest first, then immediate principal reduction; future unearned interest stops when principal is fully repaid.
- Added staff-entered received date, immutable ledger snapshots, customer payment history, and pre-payment split preview.
- No database schema migration added; preserve live migration history and legacy records.
