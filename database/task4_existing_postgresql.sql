-- Back up the database before applying this upgrade.
ALTER TABLE core_loanapplication
    ADD COLUMN IF NOT EXISTS assigned_collector_id BIGINT NULL
    REFERENCES core_user(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS core_collectorloanpermission (
    id BIGSERIAL PRIMARY KEY,
    collector_id BIGINT NOT NULL UNIQUE REFERENCES core_user(id) ON DELETE CASCADE,
    can_view_applications BOOLEAN NOT NULL DEFAULT TRUE,
    can_review_applications BOOLEAN NOT NULL DEFAULT TRUE,
    can_edit_applications BOOLEAN NOT NULL DEFAULT TRUE,
    can_approve_applications BOOLEAN NOT NULL DEFAULT TRUE,
    can_reject_applications BOOLEAN NOT NULL DEFAULT TRUE,
    can_modify_terms BOOLEAN NOT NULL DEFAULT TRUE,
    can_activate_loans BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by_id BIGINT NULL REFERENCES core_user(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS core_collectorloanpermission_updated_by_id_idx
    ON core_collectorloanpermission(updated_by_id);
