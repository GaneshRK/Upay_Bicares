-- Back up db.sqlite3 first. Run after Task 4 SQL on the existing SQLite schema.
ALTER TABLE core_loanapplication ADD COLUMN proposed_amount decimal NULL;
ALTER TABLE core_loanapplication ADD COLUMN proposed_interest_rate decimal NULL;
ALTER TABLE core_loanapplication ADD COLUMN proposed_duration integer NULL;
ALTER TABLE core_loanapplication ADD COLUMN proposed_frequency varchar(10) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN last_reviewed_by_id bigint NULL REFERENCES core_user(id) ON DELETE SET NULL;
ALTER TABLE core_loanapplication ADD COLUMN rejected_by_id bigint NULL REFERENCES core_user(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS core_loanapplication_rejected_by_id_idx ON core_loanapplication(rejected_by_id);
ALTER TABLE core_loanapplication ADD COLUMN review_started_at datetime NULL;
ALTER TABLE core_loanapplication ADD COLUMN approved_at datetime NULL;
ALTER TABLE core_loanapplication ADD COLUMN rejected_at datetime NULL;
ALTER TABLE core_loanapplication ADD COLUMN activated_at datetime NULL;
CREATE INDEX IF NOT EXISTS core_loanapplication_last_reviewed_by_id_idx ON core_loanapplication(last_reviewed_by_id);
CREATE TABLE IF NOT EXISTS core_applicationreviewnote (id integer PRIMARY KEY AUTOINCREMENT, application_id bigint NOT NULL REFERENCES core_loanapplication(id) ON DELETE RESTRICT, author_id bigint NOT NULL REFERENCES core_user(id) ON DELETE RESTRICT, note_type varchar(12) NOT NULL DEFAULT 'INTERNAL', note text NOT NULL, created_at datetime NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS core_applicationreviewnote_application_id_idx ON core_applicationreviewnote(application_id);
CREATE INDEX IF NOT EXISTS core_applicationreviewnote_author_id_idx ON core_applicationreviewnote(author_id);
CREATE TABLE IF NOT EXISTS core_applicationrevision (id integer PRIMARY KEY AUTOINCREMENT, application_id bigint NOT NULL REFERENCES core_loanapplication(id) ON DELETE RESTRICT, actor_id bigint NULL REFERENCES core_user(id) ON DELETE SET NULL, changed_fields text NOT NULL DEFAULT '[]', snapshot text NOT NULL DEFAULT '{}', created_at datetime NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS core_applicationrevision_application_id_idx ON core_applicationrevision(application_id);
CREATE INDEX IF NOT EXISTS core_applicationrevision_actor_id_idx ON core_applicationrevision(actor_id);
