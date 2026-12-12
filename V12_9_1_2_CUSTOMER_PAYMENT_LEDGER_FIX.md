# UPAY BICARES V12.9.1.2 – Customer Payment & Ledger Fix

Base: the V12.9.1.1 Dashboard Hotfix ZIP supplied in this conversation.

## Customer-facing fixes

- Dashboard now receives the same UPI checkout availability setting as My Loans. The Dashboard Pay Now link is enabled when the same configured UPI route is available.
- The company logo/name link opens the signed-in user's Dashboard. The public landing page redirects authenticated users to Dashboard; direct visits to Sign In or Sign Up also redirect authenticated users to Dashboard.
- Dashboard and My Loans both show a transaction history with received date, amount, interest applied, principal reduction, and verification status.
- Payment review shows the estimated interest-first split before the customer continues.

## Interest-first principal ledger

The financial balance is now calculated from verified payment records, not by subtracting all payments from the original total-payable amount:

1. Interest for periods that have reached their due date is accrued at the fixed per-period amount stored in the loan schedule.
2. Each verified payment first clears the oldest accrued unpaid interest.
3. Any remaining amount immediately reduces principal.
4. The current outstanding balance is remaining principal plus accrued unpaid interest.
5. Future weekly interest is not accrued after principal reaches zero.
6. Pending, rejected, and reversed payments do not reduce the balance.

### Worked example matching the supplied figures

Principal ₹1,000; five weekly periods; scheduled interest ₹67 per week; scheduled principal component ₹200 per week.

- First-week payment ₹967 = ₹67 interest + ₹900 principal reduction.
- Principal remaining = ₹100.
- When the second week becomes due, the amount due is ₹167 = ₹67 interest + ₹100 remaining principal.
- A second verified payment of ₹167 clears the remaining principal and that week's interest; no later unearned weekly interest is charged.

A partial payment is split the same way: interest first, then principal. For example, ₹165 in the first week is ₹67 interest + ₹98 principal reduction.

## Received date and audit trail

- Staff verification now includes a Received date field. Staff should enter the date shown on the bank statement / actual collection record, not merely the date they click Verify. Payments for one loan must be verified in received-date order; a backdated transaction after a later reconciled transaction is blocked for Admin reconciliation.
- The received date is stored in the existing Payment.notes field; no database column is added.
- Each verification appends a full loan-ledger snapshot to the existing append-only AuditLog table. Loan term revisions snapshot the old split before switching schedules so earlier payment splits are retained.
- Staff must verify a loan’s payments in actual received-date order. A received date earlier than an already reconciled payment is blocked and requires Admin reconciliation, preventing silent retroactive reallocation.
- Existing Payment rows and old PaymentAllocation rows are not deleted or rewritten. Existing historical payments without a received-date marker fall back to their verified timestamp (or created timestamp if they were never given one).
- The customer history shows pending payments as pending and does not allocate them until staff verifies the funds.

## Compatibility note

The existing PaymentAllocation table is retained for older installment-oriented screens and compatibility. The interest-first financial ledger is now the source of truth for principal remaining, accrued interest, current outstanding balance, Pay Now validation, and repayment completion. The older installment schedule view is labelled as a legacy schedule reference; do not use it alone to reconcile principal and interest.

## Database and deployment

- This release adds **no model fields and no schema migration**. It uses the existing Payment.notes and AuditLog JSON fields.
- Back up the live database and media directory before replacing code.
- Overlay the updated project files onto the existing deployment. Preserve the live `apps/core/migrations/` directory and its migration history; this archive still contains only the migration package initializer.
- Do not overwrite the live `.env`, database, media, virtual environment, or production service configuration.
- Run `python manage.py check` and the existing test suite in the target virtual environment before restarting the service.

## Validation performed in the build environment

- Python `compileall`: passed.
- Repayment arithmetic unit tests: 7 passed, including the ₹1,000 / ₹67 / ₹967 / ₹167 examples and a partial-payment case.
- Django system checks, database-backed tests, and physical mobile/browser tests were not run in this build environment because Django is not installed here.

## Business-rule assumption

This release follows the examples supplied in the conversation: weekly interest is the fixed per-period amount stored in the loan schedule (for example ₹67), rather than a reducing-balance percentage. Only interest accrued for periods reached by the received date is charged; future unearned interest stops when principal is fully repaid. Confirm this matches the written loan agreement before applying to live accounts.
