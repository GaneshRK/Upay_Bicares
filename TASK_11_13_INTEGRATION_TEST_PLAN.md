# UPAY BICARES – Task 11.13 Integration Test Plan

## Automated regression coverage added

| Area | Test coverage |
|---|---|
| Customer statement access | Own loan allowed; another customer's loan denied |
| Collector statement access | Supervisor can view group-member loan; unrelated Collector loan denied |
| Admin statement access | Admin can view any loan statement |
| Notification privacy | Inbox only shows own notifications; another user's notification cannot be marked read |
| Collector payment visibility | Team payment visible to Supervisor; outside-team payment hidden |
| Payment accounting | Pending payment does not reduce verified paid total or loan balance |
| Payment verification | Admin verification allocates to installment and notifies customer |
| Verification permission | Collector without `can_verify_payments` receives HTTP 403 and payment remains pending |

## Run commands

```bash
python -m pip install -r requirements.txt
python manage.py test apps.core
python manage.py check
```

## Manual acceptance sequence

1. Customer signup and login using email; verify Customer ID login also works.
2. Submit a loan application and KYC documents.
3. Admin reviews, assigns, approves and activates the application.
4. Verify generated loan contract and installment schedule.
5. Customer checks My Loans, next payment amount, statement and PDF statement.
6. Collector records a cash payment; it must remain pending.
7. Admin verifies it; allocation, balance, notification, audit record and PDF receipt are checked.
8. Customer submits UPI intent and returns; payment remains pending until independently verified.
9. Verify Collector and Supervisor team scoping on customers, payments, overdue lists, statements and reports.
10. Check overdue reminder deduplication and notification read/unread behavior.
11. Check financial report date filters and Excel/PDF exports.
12. Check admin audit filters, system settings, maintenance mode and backup/restore procedure in a disposable test database.
13. Repeat tests with a second Customer and unrelated Collector to check horizontal access controls.
14. Validate responsive UI and run the suite against PostgreSQL in a staging environment.

## Not certified by this test plan

- Real UPI gateway or bank settlement confirmation.
- Live SMTP, SMS or WhatsApp provider delivery.
- PostgreSQL race/concurrency behavior unless separately executed against PostgreSQL.
- Backup restoration in production.
- Formal security penetration test or regulatory/compliance approval.
