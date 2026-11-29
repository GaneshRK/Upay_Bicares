-- Back up the database first. Run once on an existing SQLite database.
ALTER TABLE core_user ADD COLUMN must_change_password bool NOT NULL DEFAULT 0;
