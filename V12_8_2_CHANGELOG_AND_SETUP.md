# UPAY BICARES V12.8.2

## Loan restructuring and repayment allocation

- Restructuring now creates a new schedule version. Prior installment rows and their allocation ledger are retained and marked non-current, not deleted.
- The current schedule is split to exact paise. Any remainder paise are distributed across the earliest installments so the schedule total exactly equals principal plus interest.
- Verified payments are replayed oldest-first against the new schedule. One payment can cover multiple installments and multiple transactions can contribute to one installment.
- Payment transaction records (amount, timestamp, reference, status, receipt identity) are not edited during restructuring.
- Old schedule allocations remain attached to their original historical installments. Current balance and installment calculations use the active schedule.
- The audit log stores before/after contract and schedule snapshots, payment-to-installment reallocation details, actor, role, and any unapplied credit.
- The loan statement and customer/collector schedule views use current schedule rows only.

## Upgrade an existing PostgreSQL installation

1. Back up the database.
2. Extract this release over a separate copy of your existing project.
3. Run `psql` against the UPAY database and execute `UPAY_V12_8_2_DB_UPGRADE.sql`.
4. Install dependencies with `pip install -r requirements.txt`.
5. Run `python manage.py check`.
6. Run `python manage.py migrate --run-syncdb`.
7. Restart the Django application.

The SQL upgrade is required for an existing database because this project version uses Django's syncdb path for its unmigrated `apps.core` app. For a brand-new database, `python manage.py migrate --run-syncdb` creates the updated schema directly; the SQL upgrade is not needed.

## Verification

Run the pure repayment arithmetic tests from the project root:

`python -m unittest discover -s tests -v`

These cover exact paise splitting, FIFO allocation across multiple installments and transactions, and leftover payment credit. Run the Django system check and your deployment's database integration tests after applying the database upgrade.
