-- Back up the database first. Run once on an existing PostgreSQL database.
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS must_change_password boolean NOT NULL DEFAULT FALSE;
