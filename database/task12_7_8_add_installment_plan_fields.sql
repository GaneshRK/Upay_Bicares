-- Task 12.7.8: additive fields only. Take a database backup before applying.
-- PostgreSQL: run against the UPAY database.
ALTER TABLE core_loanapplication ADD COLUMN IF NOT EXISTS proposed_installment_amount numeric(12,2) NULL;
ALTER TABLE core_loanapplication ADD COLUMN IF NOT EXISTS proposed_first_due_date date NULL;
