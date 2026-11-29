-- Back up db.sqlite3 before applying this upgrade.
ALTER TABLE core_loanapplication ADD COLUMN assigned_collector_id bigint NULL REFERENCES core_user(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS core_collectorloanpermission (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collector_id BIGINT NOT NULL UNIQUE REFERENCES core_user(id) ON DELETE CASCADE,
    can_view_applications BOOL NOT NULL DEFAULT 1,
    can_review_applications BOOL NOT NULL DEFAULT 1,
    can_edit_applications BOOL NOT NULL DEFAULT 1,
    can_approve_applications BOOL NOT NULL DEFAULT 1,
    can_reject_applications BOOL NOT NULL DEFAULT 1,
    can_modify_terms BOOL NOT NULL DEFAULT 1,
    can_activate_loans BOOL NOT NULL DEFAULT 0,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by_id BIGINT NULL REFERENCES core_user(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS core_collectorloanpermission_updated_by_id_idx
    ON core_collectorloanpermission(updated_by_id);
