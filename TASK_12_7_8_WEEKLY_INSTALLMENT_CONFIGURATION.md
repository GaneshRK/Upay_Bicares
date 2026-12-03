# Task 12.7.8 – Installment Plan Configuration During Approval

## Behavior
- Customers submit a product application without choosing installment frequency, amount, duration, or first due date.
- Admin or an authorized Super Collector/Collector with the required application approval and term-edit permissions enters weekly/monthly frequency, approved installment count, installment amount, and first due date before approval.
- The installment amount multiplied by the count must cover the approved purchase amount.
- Approval and activation create the immutable schedule. Weekly dates are spaced seven days apart; monthly dates use 30-day intervals.
- Existing schedules and payment allocation history are not rewritten.
- The legacy approved-application activation path also requires a complete proposed plan.

## Database update
This project has no existing `apps.core` migration history. Apply the additive SQL in `database/task12_7_8_add_installment_plan_fields.sql` to the existing database before deploying this code. Back up the database first. The SQL only adds nullable columns and preserves existing records.

## Validation
Python syntax compilation and ZIP integrity are checked at build time. Run Django checks and the project test suite against a copy of the production database before deployment.
