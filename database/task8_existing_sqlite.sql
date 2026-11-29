-- UPAY BICARES Task 8 schema upgrade for an existing SQLite database.
-- Back up the database first. Run after Task 7's schema upgrade.
ALTER TABLE core_payment ADD COLUMN receiving_upi_id varchar(120) NOT NULL DEFAULT '';
ALTER TABLE core_activecollectorassignment ADD COLUMN upi_id_snapshot varchar(120) NOT NULL DEFAULT '';

-- Preserve the newest currently-active assignment and close any accidental duplicates
-- before enforcing the single-active-receiver invariant.
UPDATE core_activecollectorassignment
SET ended_at = CURRENT_TIMESTAMP
WHERE ended_at IS NULL
  AND id <> (SELECT MAX(id) FROM core_activecollectorassignment WHERE ended_at IS NULL);

-- Only the currently active assignment can be safely initialized from the current
-- Collector profile. Historical UPI destinations cannot be reconstructed reliably.
UPDATE core_activecollectorassignment
SET upi_id_snapshot = COALESCE((SELECT upi_id FROM core_user WHERE core_user.id = core_activecollectorassignment.collector_id), '')
WHERE ended_at IS NULL AND upi_id_snapshot = '';

CREATE UNIQUE INDEX IF NOT EXISTS one_active_receiving_collector
ON core_activecollectorassignment ((1))
WHERE ended_at IS NULL;
