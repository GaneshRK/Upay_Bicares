# UPAY BICARES – Loan & EMI Management Web Application

Responsive Django application scaffold implementing the SRS's three roles: Customer, Collector and Super Admin. Supervising Collector is represented as staff permission flags, not a fourth role.

## Included
- Customer signup and email / Customer ID login
- Customer dashboard, loan request and loan schedule view
- Collector dashboard, customer directory and pending manual collection entry
- Super Admin application assignment, full application review/notes/proposed terms/approval/activation, collector creation, payment verification, active receiving Collector, reports and audit log
- Loan product configuration through Django Admin
- Flat and reducing-balance loan calculation service
- Weekly/monthly installment generation, partial payment allocation ledger
- Decimal money fields, protected financial records, transaction-aware verification
- Responsive Bootstrap 5 UI using UPAY navy/green brand palette
- SQLite default for quick local evaluation; PostgreSQL supported via environment variables

## Quick start (Windows PowerShell)
1. Install Python 3.11+ (3.12 recommended).
2. Extract the ZIP and open the `upay_bicares` folder in PowerShell.
3. Create environment and install packages:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

4. Create database tables and admin account:

```powershell
python manage.py makemigrations core
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

5. Open http://127.0.0.1:8000/ . Django Admin: http://127.0.0.1:8000/django-admin/ .

A Django superuser is automatically assigned the `ADMIN` role.

## Create demo roles and sample product
After migrations, run:

```powershell
python manage.py bootstrap_upay
```

Demo credentials printed by the command: admin `admin@upay.local` / `UpayAdmin!234`; collector `collector@upay.local` / `Collector!234`; customer `customer@upay.local` / `Customer!234`.

## PostgreSQL setup
1. Create a PostgreSQL database named `upay_bicares`.
2. Edit `.env`: set `DB_ENGINE=postgres`, database name/user/password/host/port.
3. Run migrations and bootstrap command.

## Important implementation boundaries before real deployment
- This is a runnable MVP foundation, not a certified lending or production payment platform.
- UPI gateway integration is deliberately not faked. The app records collections as pending and requires Super Admin verification. A UPI deep link or client redirect is not proof of settlement. Integrate an approved gateway with signed webhooks, idempotency and settlement reconciliation before accepting online payments.
- Email OTP, SMS, PDF receipts/exports, group UI, calendar, advanced filters, rate limiting and background reminders remain extension work. Customer profile editing, private KYC storage and permission-checked staff document viewing are included; configure compliance, retention, privacy and production-grade malware scanning before handling real KYC.
- Admin may approve loan applications and verify manual collection records. Payment history is retained; use reversals with audit records rather than deleting successful transactions.
- Set a strong `SECRET_KEY`, `DEBUG=False`, HTTPS, secure cookies, allowed hosts, database backups and production storage before deployment.

## Core routes
Public `/`; customer `/dashboard/`, `/customer/loans/`, `/customer/apply/`; collector `/collector/customers/`, `/collector/collect/`; admin `/management/applications/` and `/management/applications/<id>/` (review), `/management/collectors/`, `/management/payments/`, `/management/active-collector/`, `/management/reports/`, `/management/audit-logs/`.

## Existing database upgrades
For an existing database from the prior ZIP, back up first and apply the matching SQL scripts in order: Task 3, Task 4, then Task 5. Do not apply these upgrade scripts to a fresh database; use Django migrations instead.

## Task 9 – Premium responsive interface
The shared UI now uses a floating rounded navy glass-style navigation bar, UPAY green accents, Inter typography, refined cards/forms/tables and responsive layouts for desktop, tablet and mobile. The shared footer uses the page shell layout and does not overlay page content. These are presentation-layer changes; no database migration is needed.


## Task 10 – Company branding
Super Admins can update the shared logo, company name and tagline at `/management/settings/branding/`. Accepted formats are PNG, JPG, JPEG and conservative SVG, up to 2 MB. Existing databases must first be backed up and upgraded with the matching `database/task10_existing_*.sql` script. Uploaded brand assets are stored in `MEDIA_ROOT/branding/`; configure persistent media storage and web-server media serving for production.

## Task 11 – Security and integrity audit

- Collector collection entry is restricted to loans assigned to that Collector; Admin can record against any active loan.
- Payment amounts are checked against the current outstanding balance and rechecked inside a database transaction. Duplicate UPI references are rejected by application validation. Payment records are protected against edits to their identity/amount fields and cannot be deleted. A controlled reversal/void endpoint is not yet implemented; do not use direct database edits to reverse a payment. This is not a replacement for gateway idempotency or signed settlement webhooks.
- Verified payment allocations must cover the complete payment amount; incomplete allocation raises an error so the surrounding transaction rolls back.
- Financial records, application history and audit records are read-only in Django Admin. Use the application's controlled workflows for decisions and payment verification; do not delete financial history.
- Logout is POST-only. Private KYC documents are served only through the permission-checked view, with no-store and content security headers. PDFs are downloaded as attachments.
- Production defaults now disable DEBUG, require an explicitly configured secret key, use secure cookies, enable HTTPS redirect/HSTS by default, and do not expose MEDIA_ROOT through Django's development media route.

### Existing database and migrations – important

This project does not include a committed `0001_initial.py`. Do not run `makemigrations` and `migrate --fake-initial` against a valuable existing database without first comparing the actual schema to the generated initial migration. Back up the database, test the upgrade on a copy, and reconcile every existing Task 3–10 SQL change before applying migration state. A fresh database can use `python manage.py makemigrations core` followed by `python manage.py migrate`. Production migration history should be committed and version-controlled before deployment.

### Remaining production controls

Before handling real customer data or money, add and test: payment-gateway integration with signed webhooks and idempotency keys; independent bank/UPI settlement reconciliation; malware scanning and retention policy for KYC files; PostgreSQL concurrency tests; rate limiting for login/password reset; SMTP/SMS delivery; database backup/restore drills; monitoring and alerting; legal/compliance review; and HTTPS/reverse-proxy configuration. The current app is an MVP and does not independently verify a UPI transfer from a customer-provided UTR.

### Customer UPI payment flow (Task 11.2)

1. On My Loans, the customer enters the amount to pay and continues.
2. The application displays a confirmation page with the amount, receiving Collector and approved UPI ID.
3. The customer taps **Confirm & Open UPI App**. The page launches a standard `upi://pay` intent with the payee UPI ID, payee name, amount and INR currency.
4. After completing payment, the customer returns to the browser (some UPI apps/devices require manually switching back), enters the amount actually paid and may optionally enter the UTR/reference.
5. The application records a **Pending Verification** payment. It does not mark payment successful based on the app launch or browser return. Loan balances update only after an authorized person verifies the payment.

The UPI intent is signed and expires after 30 minutes. It binds the customer, loan, receiving Collector and UPI ID snapshot. A repeated submission of the same intent is rejected. UPI app deep-link behaviour and automatic return are controlled by the Android device and installed UPI app; automatic redirect/callback is not guaranteed. Production settlement confirmation requires an integrated payment provider and verified server-side webhook.


### Task 11.3 – Collector permissions and verification
For an existing database, back up the database and execute exactly one matching script from `database/task11_3_existing_sqlite.sql` or `database/task11_3_existing_postgresql.sql`. The new `can_verify_payments` permission defaults to OFF. Enable it per Collector in Admin → Collector Management. For Supervising Collector application visibility, add the Supervisor and team Collectors to the same Collector Group; supervisory visibility is group-scoped and does not grant Admin-wide access.


### Task 11.3 – Collector permissions and verification
For an existing database, back up the database and execute exactly one matching script from `database/task11_3_existing_sqlite.sql` or `database/task11_3_existing_postgresql.sql`. The new `can_verify_payments` permission defaults to OFF. Enable it per Collector in Admin → Collector Management. For Supervising Collector application visibility, add the Supervisor and team Collectors to the same Collector Group; supervisory visibility is group-scoped and does not grant Admin-wide access.


## Task 11.4 — Cash collection workflow

- Collectors and Super Admins can open **Cash Collection**, select a customer, load that customer's active loans, and record the amount received in cash.
- Collector loan/customer choices are restricted to their own assigned loans or their supervised Collector Group scope.
- Cash records are created as **Pending Verification** and appear in the common Admin/Collector payment management list and the customer's loan payment history.
- An authorized verifier confirms actual receipt. The existing immutable payment-allocation ledger then allocates the verified amount oldest-installment-first. The next payment amount and outstanding balance are recalculated from verified allocations; scheduled EMI rows are not edited.
- No database migration is required for this task.


### Verified payment receipts
Install dependencies from `requirements.txt` (including ReportLab). After a payment is verified, the Customer can download its PDF receipt from My Loans; Admins and in-scope Collectors can download it from Payment Management. Receipts are not available for pending or rejected payments.


### Task 11.6 – Loan account statements
Customers can open a statement from My Loans. Collectors can open statements for loans in their assigned/supervised group from the customer directory and payment list; Admin can open statements from payment management. Download a PDF using the Download PDF statement action (route query `?format=pdf`). Pending payments are displayed separately and do not reduce the balance until verified.

### Task 11.7 — Overdue EMI management and reminders

- An installment is overdue when its due date is earlier than the server's local date and its verified-allocation outstanding amount is greater than zero. A partially paid installment is overdue only for its remaining unpaid amount.
- The original EMI schedule and payment allocation ledger are not edited. Pending/rejected payments do not reduce overdue amounts.
- Customers see overdue installment details and the total overdue amount on **My Loans**. Collectors see overdue installments only for loans assigned to them or their supervised Collector Group; Super Admin sees all active-loan overdue installments at **Management → Overdue EMIs**.
- Authorized Collectors and Super Admins can create an in-app reminder from the overdue list. Reminder creation is recorded in the customer's Notifications and the append-only Audit Log. A reminder is created at most once per installment; the audit entry is the deduplication key.
- Daily batch: run `python manage.py send_emi_reminders`. Configure this command in Windows Task Scheduler (or cron on Linux) to run once daily. In Windows Task Scheduler, use the project's virtual-environment Python executable as **Program/script**, `manage.py` as the first **Add arguments** value followed by `send_emi_reminders`, and the project root as **Start in**. Example arguments: `manage.py send_emi_reminders`.
- Delivery in this task is in-app only. SMS, WhatsApp, email gateway delivery, retries and provider delivery receipts are not included; configure a trusted provider before promising external notifications.
- No database schema changes or migrations are required for Task 11.7.


## Task 11.8 – Payment reconciliation and financial reports

- Management → Reports supports a date range (defaults to the current month) and shows verified daily collections, Collector-wise totals, Cash/UPI/other method totals, pending and rejected payment totals, transaction details, and loan repayment performance.
- Collectors see only payments received or recorded by themselves and their supervised Collector Group, and loans assigned within that team scope. Super Admin sees all records.
- Export the selected period using **Export Excel** or **Export PDF**. Excel export requires `openpyxl` (included in `requirements.txt`).
- The reconciliation report is based on internal payment records marked VERIFIED. It does not represent independent bank statement matching or UPI gateway settlement confirmation. Production settlement reconciliation requires provider/bank statement imports and verified webhook or settlement data.

### Task 11.9 – Notifications & Communication
- Open **Notifications** from the authenticated navigation to view personal alerts and filter All / Unread / Read.
- Use the per-item action or **Mark all as read** to update your own read status.
- Super Admin can send in-app announcements to all active users, Customers or Collectors and review recent global delivery history.
- Notification delivery is currently in-app only; configure a separate approved email/SMS/WhatsApp provider before enabling external messaging.

### Audit & Security Management (Task 11.10)
Super Admins can open **Audit & Security** to review append-only activity records. Filter by action, entity, actor user ID and date range; export the filtered results to Excel or PDF. Successful/failed sign-ins, sign-outs and authenticated authorization denials are recorded with limited request metadata. Passwords and authentication secrets are never written to audit details. The existing AuditLog model remains append-only and this task introduces no schema migration.

## Task 11.11 – Database backup and recovery

UPAY includes admin-only backup management at `/management/backups/`. The page can create a database snapshot, list local backup files, show backup activity recorded in the append-only audit log, and download a selected backup. Restore is deliberately a command-line operation rather than a browser action.

### Create a backup

From the project root (with the virtual environment activated):

```bash
python manage.py create_upay_backup
```

- SQLite: uses SQLite's online backup API to create a consistent `.sqlite3` snapshot, including committed WAL data.
- PostgreSQL: runs `pg_dump` in custom format. Ensure PostgreSQL client tools are installed and the configured database credentials have dump privileges.
- Backups are stored in `backups/` by default. Set `UPAY_BACKUP_DIR` to a dedicated protected location to change this. Restrict access to this directory and copy backups to encrypted off-site storage for production.

### Daily automated backup

Windows Task Scheduler action:
- Program: `C:\path\to\upay_bicares\venv\Scripts\python.exe`
- Arguments: `manage.py create_upay_backup`
- Start in: `C:\path\to\upay_bicares`
- Trigger: Daily at a low-traffic time. Run under a dedicated OS account with access only to the project and backup destination.

Linux cron example (adjust paths and time):

```cron
30 2 * * * cd /opt/upay_bicares && /opt/upay_bicares/venv/bin/python manage.py create_upay_backup
```

### Restore procedure – destructive operation

1. Put the application into maintenance mode and stop web workers/background jobs so no writes occur.
2. Create and verify a fresh backup of the current database before replacing it.
3. Copy the chosen backup into the configured backup directory (`backups/` by default).
4. Verify the backup file and available disk space. For SQLite, restore performs `PRAGMA integrity_check`; for PostgreSQL, ensure `pg_restore` is installed and database credentials can restore objects.
5. Run the explicit confirmation command:

```bash
python manage.py restore_upay_backup --file upay_sqlite_YYYYMMDD_HHMMSS.sqlite3 --confirm
```

For PostgreSQL, use the matching `upay_postgresql_YYYYMMDD_HHMMSS.dump` filename. The restore command replaces existing database contents; PostgreSQL uses `pg_restore --clean --if-exists`. Restart the application only after checking database connectivity, users, loans, installments, payments and audit history.

**Operational limits:** Local backup files are not a substitute for encrypted off-site backups, retention policies, tested disaster recovery, or point-in-time recovery. PostgreSQL point-in-time recovery requires WAL archiving and server-side configuration outside this Django feature. The application does not automatically schedule backups; use Windows Task Scheduler or cron. No database schema changes or migrations are introduced by Task 11.11.

## Task 11.12 – System Settings & Application Configuration

Super Admins can open **System Settings** from the navigation menu to maintain a singleton configuration record. It includes currency/time-zone labels, loan defaults, payment availability flags, notification options, session timeout, document upload limit and maintenance mode. Changes are recorded in the audit log. Existing loan contracts and installment schedules are not modified by changing defaults.

The first run creates the `SystemConfiguration` table through Django's normal unmigrated-app table synchronization. Run:

```bash
python manage.py migrate --run-syncdb
```

Maintenance mode blocks non-admin portal requests with HTTP 503 while allowing login, password reset, health checks, static/media assets and Super Admin access. Session lifetime is applied from the stored setting. Email delivery still requires SMTP configuration. Payment availability flags are configuration controls and must be enforced in payment endpoints before enabling/disabling methods in a production deployment.

## Task 11.13 – Cross-role integration and regression testing

This release adds cross-role regression tests for:

- Customer loan-statement ownership (own loan allowed; another customer's loan denied).
- Collector and Supervising Collector statement/payment scope (team members allowed; outside-team records denied).
- Super Admin access to statements and payment verification.
- Private notification inboxes and prevention of marking another user's notification as read.
- Pending payments remaining outside the paid total and loan balance calculation.
- Verified payment allocation, customer notification, and Collector verification permission enforcement.

Run the automated suite from the project root after installing `requirements.txt`:

```bash
python manage.py test apps.core
python manage.py check
```

For a fresh development database, generate and apply migrations only after reviewing the model schema:

```bash
python manage.py makemigrations core
python manage.py migrate
```

### Manual end-to-end acceptance sequence

1. Register a Customer and submit a loan application with the required details/documents.
2. Sign in as Super Admin, review the application, optionally revise proposed terms, approve it, and activate it.
3. Assign the loan to a Collector; add that Collector and a Supervising Collector to the same Collector Group.
4. Sign in as the Customer and confirm only their own loans, EMI schedule, notifications and statement are visible.
5. Record a cash collection as the assigned Collector. Confirm it remains pending and does not reduce the loan balance.
6. Sign in as Super Admin (or a specifically authorized Collector) and verify the payment. Confirm the immutable allocation ledger, updated balance, notification and receipt.
7. Submit a UPI intent through the customer flow. Confirm the record remains pending until independent verification; a UPI app return is not proof of settlement.
8. Check the overdue EMI list, send an in-app reminder, and verify duplicate reminder prevention.
9. Review date-filtered financial reports and PDF/Excel exports. Confirm Collector reports exclude records outside their team.
10. Review Audit & Security, notification history, system settings and backup management as Super Admin.
11. Repeat access checks using a second Customer and an unrelated Collector; confirm cross-account and cross-team access is denied.
12. Test responsive layouts at desktop, tablet and mobile widths; test PostgreSQL separately from SQLite before deployment.

### Validation status for this packaged build

Python source compilation and ZIP integrity are checked during packaging. Django runtime tests and `manage.py check` must be run in an environment with Django and the project's dependencies installed; they were not executable in the build environment used to prepare this archive. PostgreSQL concurrency, real gateway settlement, SMTP/SMS delivery, production backup restoration and external penetration testing remain deployment acceptance activities, not claims of completed automated tests.

## Task 12 — Final application integration and production readiness

Task 12 adds a database-aware `/health/` readiness probe. It returns HTTP 200 only when the application can execute a simple database query; database connection failures return HTTP 503 without exposing exception details. The local `.env.example` was corrected so dotenv parses `DEBUG=True` as a boolean. `.env.production.example` provides a production configuration checklist with PostgreSQL, HTTPS, host, CSRF and SMTP settings.

Read `TASK_12_PRODUCTION_READINESS.md` before deployment. It contains the role acceptance matrix, end-to-end financial checks, security and operational requirements, setup commands and explicit release gates. This is a readiness checklist, not a claim that runtime, PostgreSQL, browser or production security testing has already passed. In particular, configure a trusted payment provider's verified settlement webhook before treating real UPI payments as settled.


## Task 12.1 – Approval, payment verification and mobile fixes

New approvals now sanction the loan automatically. Approval creates the loan contract and its complete EMI schedule in one transaction, then marks the application `ACTIVE` and notifies the customer with the loan account number. Existing `APPROVED` applications created under the former separate activation workflow are identified in My Loans and can be sanctioned once from the authorized application detail page. Review their terms before using the legacy sanction action.

Payment verification forms now preserve the clicked action value (`verify` or `reject`) while the global form script displays its busy state. Verification remains pending until a reviewer independently confirms receipt; UPI app redirection or return to the website is not proof of settlement.

Responsive mobile layout refinements and phone-on-Wi-Fi local testing instructions are in `MOBILE_TESTING_AND_PAYMENT_FIXES.md`. For a phone to reach a local Django server, run `python manage.py runserver 0.0.0.0:8000` and browse to the PC's LAN IPv4 address, not `127.0.0.1`. Use development-only HTTP/debug settings for that test; never use them in production.

Regression tests were added for automatic sanction, EMI schedule creation, payment verification/allocation/notification, and Collector approval permissions. Run `python manage.py test apps.core` and `python manage.py check` after installing `requirements.txt` in the target environment.
