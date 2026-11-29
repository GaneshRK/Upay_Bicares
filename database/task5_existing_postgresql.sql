-- Back up the database first. Run after Task 4 SQL on the existing PostgreSQL schema.
ALTER TABLE core_loanapplication ADD COLUMN proposed_amount numeric(12,2) NULL;
ALTER TABLE core_loanapplication ADD COLUMN proposed_interest_rate numeric(6,2) NULL;
ALTER TABLE core_loanapplication ADD COLUMN proposed_duration integer NULL;
ALTER TABLE core_loanapplication ADD COLUMN proposed_frequency varchar(10) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN last_reviewed_by_id bigint NULL REFERENCES core_user(id) ON DELETE SET NULL;
ALTER TABLE core_loanapplication ADD COLUMN rejected_by_id bigint NULL REFERENCES core_user(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS core_loanapplication_rejected_by_id_idx ON core_loanapplication(rejected_by_id);
ALTER TABLE core_loanapplication ADD COLUMN review_started_at timestamp with time zone NULL;
ALTER TABLE core_loanapplication ADD COLUMN approved_at timestamp with time zone NULL;
ALTER TABLE core_loanapplication ADD COLUMN rejected_at timestamp with time zone NULL;
ALTER TABLE core_loanapplication ADD COLUMN activated_at timestamp with time zone NULL;
CREATE INDEX IF NOT EXISTS core_loanapplication_last_reviewed_by_id_idx ON core_loanapplication(last_reviewed_by_id);
CREATE TABLE IF NOT EXISTS core_applicationreviewnote (id bigserial PRIMARY KEY, application_id bigint NOT NULL REFERENCES core_loanapplication(id) ON DELETE RESTRICT, author_id bigint NOT NULL REFERENCES core_user(id) ON DELETE RESTRICT, note_type varchar(12) NOT NULL DEFAULT 'INTERNAL', note text NOT NULL, created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS core_applicationreviewnote_application_id_idx ON core_applicationreviewnote(application_id);
CREATE INDEX IF NOT EXISTS core_applicationreviewnote_author_id_idx ON core_applicationreviewnote(author_id);
CREATE TABLE IF NOT EXISTS core_applicationrevision (id bigserial PRIMARY KEY, application_id bigint NOT NULL REFERENCES core_loanapplication(id) ON DELETE RESTRICT, actor_id bigint NULL REFERENCES core_user(id) ON DELETE SET NULL, changed_fields jsonb NOT NULL DEFAULT '[]'::jsonb, snapshot jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS core_applicationrevision_application_id_idx ON core_applicationrevision(application_id);
CREATE INDEX IF NOT EXISTS core_applicationrevision_actor_id_idx ON core_applicationrevision(actor_id);
