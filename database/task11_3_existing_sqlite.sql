-- Task 11.3: execute once after backing up an existing SQLite database.
ALTER TABLE core_collectorloanpermission ADD COLUMN can_verify_payments BOOLEAN NOT NULL DEFAULT 0;
