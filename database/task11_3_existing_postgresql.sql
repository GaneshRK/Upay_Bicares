-- Task 11.3: execute once after backing up an existing PostgreSQL database.
ALTER TABLE core_collectorloanpermission ADD COLUMN IF NOT EXISTS can_verify_payments BOOLEAN NOT NULL DEFAULT FALSE;
