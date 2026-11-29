# UPAY BICARES – Task 11 Security & Compatibility Audit

## Scope inspected

The audit inspected the Task 10 project archive, including the Django models, forms, views, services, storage, validators, middleware, URL configuration, settings, Django Admin registrations, templates, SQL upgrade scripts and project documentation.

## Corrections made

| Area | Finding | Correction |
|---|---|---|
| Collector object access | Collector collection form exposed all active loans | Collector form now lists only loans assigned to that Collector; Admin can see all active loans |
| Customer directory | Collector directory was not scoped to assigned customers | Collector sees customers connected to their assigned loans or assigned applications |
| Payment validation | Staff payment form did not enforce positive amount or current balance | Added server-side validation and rechecked under a locked loan transaction |
| UPI reference | Duplicate UPI references could be submitted | Added case-insensitive duplicate reference validation in customer and staff workflows |
| UPI attribution | Cash/bank entries inherited active UPI receiver attribution | Cash/bank entries are attributed to the recording Collector; UPI entries snapshot the active approved receiving Collector and UPI ID |
| Payment allocation | A verified amount could exceed remaining installment schedule and leave unallocated money | Allocation now raises a validation error; payment verification rolls back atomically if allocation is incomplete |
| Payment decision | Rejection had no required reason | Rejection now requires a reason and records it in the payment notes/audit log |
| HTTP methods | Logout and some permission/verification endpoints accepted non-POST requests | Logout, permission changes and payment verification now require POST |
| Private KYC files | Document response lacked explicit cache and content security controls | Added no-store, nosniff and sandbox headers; PDF documents are attachments |
| SVG validation | SVG declarations and active style/resource elements were insufficiently restricted | Rejects DTD/entity declarations, style/foreign content, image/use elements and unsafe references |
| Django Admin | Financial and audit objects were editable/deletable through generic Admin registrations | Financial, application, assignment, revision and audit records are read-only; user deletion is disabled |
| Production settings | Development defaults could be used accidentally in production | DEBUG defaults off; production requires a non-placeholder secret, secure cookies, HTTPS redirect and HSTS defaults |
| Media serving | Django URL configuration exposed MEDIA_ROOT regardless of DEBUG | Development media route is now enabled only when DEBUG=True |

## Files changed

- `apps/core/forms.py`
- `apps/core/views.py`
- `apps/core/services.py`
- `apps/core/validators.py`
- `apps/core/admin.py`
- `apps/core/tests.py` (new regression tests)
- `config/settings.py`
- `config/urls.py`
- `templates/base.html`
- `templates/admin/payments.html`
- `.env.example`
- `README.md`
- `TASK_CHANGELOG.md`

## Database and migration impact

No model fields or database constraints were added in Task 11, so this task does not require a database migration or Task 11 SQL script. The project archive still has no committed initial migration file. This is a pre-existing migration-management risk: for an existing database, the schema must be compared against the generated initial migration and the prior Task 3–10 upgrade scripts on a backup copy before migration state is faked or applied. Do not run the legacy ALTER scripts twice; several are intentionally one-time scripts and are not idempotent.

## Validation performed in this build environment

- Python `compileall` completed successfully.
- Python AST parsing completed successfully.
- The ZIP archive was checked for integrity.
- Django runtime tests could not be executed because Django is not installed in this build environment and package installation is unavailable. The new regression tests must be run locally after installing `requirements.txt`.

## Remaining production requirements (not claimed as implemented)

1. Real payment gateway integration with signed webhook verification, idempotency keys and settlement reconciliation.
2. Malware scanning and documented retention/deletion policy for uploaded KYC documents.
3. Login/password-reset rate limiting and abuse monitoring.
4. PostgreSQL concurrency and migration tests against a copy of the actual production schema.
5. Automated database backup, restore drills, monitoring and incident response.
6. SMTP/SMS provider setup and end-to-end delivery tests.
7. HTTPS reverse-proxy configuration and deployment-specific `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS`.
8. Legal, lending, privacy and payment compliance review before handling real customer money or KYC documents.
