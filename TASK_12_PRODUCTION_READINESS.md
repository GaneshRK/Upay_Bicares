# UPAY BICARES — Task 12 Production Readiness & Acceptance Plan

## Release scope

This task consolidates the existing Customer, Collector, Supervising Collector and Super Admin workflows into a final acceptance checklist. It adds a database-aware `/health/` readiness endpoint and corrects the sample environment file so `DEBUG=True` is parsed as a boolean rather than as a value containing an inline comment.

This package is **deployment preparation, not a certification that the application has passed runtime, security, load or financial acceptance testing**. Those checks require the target Python environment, a disposable database, configured services and realistic test accounts.

## 1. Local setup and smoke checks

Run from the project root in a clean virtual environment:

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# Linux/macOS
# source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env   # Windows; use cp on Linux/macOS
python manage.py migrate --run-syncdb
python manage.py check
python manage.py test apps.core
python manage.py runserver
```

Open `/health/`. A healthy response is HTTP 200 with `status=ok` and `database=connected`. If the database cannot execute a simple query, the endpoint returns HTTP 503 without exposing credentials or exception details.

`migrate --run-syncdb` is required for this project version because `apps.core` contains models without generated migration files and Task 11.12 introduced `SystemConfiguration`. For production, use a controlled database snapshot and rehearse this command against a staging copy first. Do not run schema synchronization blindly against a live database.

## 2. Role-based acceptance matrix

| Workflow | Customer | Collector | Supervisor | Super Admin |
|---|---|---|---|---|
| View own profile | Own only | Own only | Own only | Manage users |
| Submit loan application | Yes | No | No | Management review |
| Review/assign applications | No | Explicitly assigned scope | Configured team scope | All |
| View loan statement | Own loans | Assigned loans | Team loans | All |
| Record cash collection | No | Assigned/team scope | Team scope | All |
| Verify payment | No | Only with explicit permission | Only with explicit permission | Yes |
| View reports | Customer loan details | Own/team scope | Team scope | Global |
| Manage system settings/backups/audit | No | No | No | Yes |

For each role, test both allowed and denied access by entering another user's object URL directly. Hiding a link in the UI is not an access-control test.

## 3. End-to-end financial acceptance

1. Create a Customer and a loan application with valid product terms.
2. Submit required documents and confirm private documents are not publicly addressable.
3. Assign the application to a Collector; confirm out-of-scope Collectors cannot open it.
4. Review and approve the application; verify one loan and its installment schedule are created, with totals matching the approved contract.
5. Record a partial cash payment; confirm it remains pending and does not reduce paid/outstanding totals.
6. Verify the payment with an authorized user; confirm allocations are created once and do not exceed the installment due amounts.
7. Submit a UPI intent and verify that the return/redirect alone does not mark the payment as settled.
8. Confirm rejected and pending payments do not count as paid or generate final receipts.
9. Download a verified receipt and loan statement; reconcile their amounts with the ledger.
10. Confirm overdue amounts are based on due dates and verified allocations only.
11. Run the financial report for the same date range and reconcile daily, method-wise and Collector-wise totals against verified records.
12. Confirm audit history records sensitive actions and that financial records cannot be hard-deleted or silently rewritten.

## 4. Security and operational acceptance

- Set a unique high-entropy `SECRET_KEY`; never use the sample placeholder.
- Set `DEBUG=False`, exact `ALLOWED_HOSTS`, and HTTPS `CSRF_TRUSTED_ORIGINS`.
- Use PostgreSQL in production; use a least-privilege database account and restrict network access.
- Terminate TLS at a trusted reverse proxy and preserve secure cookie / HTTPS settings.
- Keep `.env`, uploaded documents, database files and backups outside public static directories and source control.
- Verify private document authorization and file type/size validation with harmless test files.
- Configure SMTP only after testing delivery, sender authentication and password-reset flows.
- Configure Windows Task Scheduler or cron for EMI reminder and backup commands; monitor their logs and failures.
- Store encrypted off-site backups and conduct a restore drill in staging before production launch.
- Review `python manage.py check --deploy` output after installing dependencies and configuring production environment variables.
- Run dependency vulnerability scanning and a security review before handling real customer identity or financial data.

## 5. Production environment

Use `.env.production.example` as a checklist, not as a file to deploy unchanged. Copy it to a protected `.env`, replace every placeholder, and ensure it is excluded by `.gitignore`. PostgreSQL is recommended for production. Configure SMTP credentials through the server's secret-management mechanism where possible.

Collect static files during deployment:

```bash
python manage.py collectstatic --noinput
```

Serve static assets through the chosen web server/static host. Do not expose the private media directory or `backups/` as public web paths. Run Django behind a production WSGI/ASGI server; do not use `runserver` in production.

## 6. Release gate — evidence required before go-live

- [ ] `python manage.py check` passes.
- [ ] `python manage.py check --deploy` reviewed; all relevant warnings resolved or documented.
- [ ] `python manage.py test apps.core` passes on the release database backend.
- [ ] Fresh-database setup and upgrade from a copy of the existing database both succeed.
- [ ] PostgreSQL-specific tests pass (SQLite tests alone are insufficient).
- [ ] All role and object-level access tests pass.
- [ ] Financial totals reconcile against independently prepared test cases.
- [ ] UPI settlement verification is integrated with a trusted provider webhook before real UPI payment confirmation is enabled.
- [ ] Backup restoration is successfully rehearsed.
- [ ] HTTPS, SMTP, static/media storage, scheduled jobs, logging and monitoring are configured.
- [ ] Stakeholder acceptance is recorded.

## Validation performed while packaging Task 12

- Python bytecode compilation and AST parsing are run against all project Python files.
- ZIP archive integrity is checked.
- Django runtime checks, Django tests, PostgreSQL integration, browser/UI testing and deployment checks are **not claimed as passed** unless run in the target environment with dependencies and services configured.
