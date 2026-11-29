-- UPAY BICARES Task 8 schema upgrade for an existing PostgreSQL database.
-- Back up the database first. Run after Task 7's schema upgrade.
ALTER TABLE core_payment ADD COLUMN IF NOT EXISTS receiving_upi_id varchar(120) NOT NULL DEFAULT '';
ALTER TABLE core_activecollectorassignment ADD COLUMN IF NOT EXISTS upi_id_snapshot varchar(120) NOT NULL DEFAULT '';

-- Preserve the newest currently-active assignment and close accidental duplicates
-- before enforcing the single-active-receiver invariant.
WITH ranked AS (
  SELECT id, ROW_NUMBER() OVER (ORDER BY id DESC) AS rn
  FROM core_activecollectorassignment
  WHERE ended_at IS NULL
)
UPDATE core_activecollectorassignment AS a
SET ended_at = CURRENT_TIMESTAMP
FROM ranked AS r
WHERE a.id = r.id AND r.rn > 1;

UPDATE core_activecollectorassignment AS a
SET upi_id_snapshot = COALESCE(u.upi_id, '')
FROM core_user AS u
WHERE a.collector_id = u.id AND a.ended_at IS NULL AND a.upi_id_snapshot = '';

CREATE UNIQUE INDEX IF NOT EXISTS one_active_receiving_collector
ON core_activecollectorassignment ((1))
WHERE ended_at IS NULL;
