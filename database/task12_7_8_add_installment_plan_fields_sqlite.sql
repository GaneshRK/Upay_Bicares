-- Task 12.7.8: SQLite additive update. Back up db.sqlite3 first.
ALTER TABLE core_loanapplication ADD COLUMN proposed_installment_amount decimal NULL;
ALTER TABLE core_loanapplication ADD COLUMN proposed_first_due_date date NULL;
