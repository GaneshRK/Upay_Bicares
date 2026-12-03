# Task 12.7.3 – Payment Allocation & Outstanding Calculation

## Implemented
- Allocation service re-fetches and locks the payment, loan, and installment rows inside an atomic transaction.
- Only VERIFIED payments can be allocated.
- Allocates oldest due installment first.
- Partial payment leaves the unpaid portion of that installment outstanding.
- Excess payment is distributed across subsequent installments until fully allocated.
- Allocation fails and rolls back if the schedule cannot absorb the full payment.
- Allocation ledger rows validate positive amounts, verified payment status, same-loan relationship, payment-total cap, and installment-balance cap.
- Allocation records remain immutable and cannot be deleted.
- A `PAYMENT_ALLOCATED` audit event records the installment split and total allocated amount.
- No database schema change or migration is introduced.

## Added automated tests
- Partial payment and remaining installment balance.
- Excess payment across multiple installments.
- Pending payment cannot be allocated.
- Duplicate allocation prevention.
- Installment over-allocation prevention.
- Cross-loan allocation prevention.
- Atomic rollback when schedule capacity is insufficient.
- Allocation audit detail.

## Verification
- Python syntax compilation: run during packaging.
- Django test suite: not executable in this build environment because Django is not installed. Run `python manage.py test apps.core` in the configured application environment before production deployment.
- No live database was modified. No production database is included in this ZIP.
