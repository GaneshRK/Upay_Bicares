# UPAY BICARES v12.8.0 – Stage 3: Active Loan Term Management

## Included
- Admin can edit active loan terms from the loan statement.
- Super Collector can edit only loans assigned to their authorized group/team.
- Normal Collectors cannot modify loan terms.
- Editable fields: principal, total interest, total payout, annual interest rate, weekly/monthly frequency, total duration, future installment amount, and next due date.
- Validates total payout = principal + total interest.
- Prevents total payout from being lower than verified payments already received.
- Preserves installments with payment allocations and does not modify payment transaction rows.
- Recalculates only unallocated future installments; unused schedule rows are retained with zero amount rather than deleted.
- Writes before/after values and preserved installment IDs to append-only AuditLog.
- Notifies the customer when the plan changes.
- Stage 1 and Stage 2 changes are retained.

## Important implementation note
This stage uses existing database tables and does not add a schema migration. Existing installment rows with allocations are preserved. Unallocated rows are adjusted using a controlled queryset update; any surplus unallocated rows are neutralized with zero scheduled amount and hidden from the statement display rather than deleted.

## Validation limits
Python compilation and ZIP integrity are checked. Full Django runtime, browser, database-backend, and end-to-end payment allocation tests have not been run. Back up the database before deployment and test the revised schedule against a staging copy first.
