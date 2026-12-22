-- UPAY BICARES V12.8.2 PostgreSQL upgrade
-- Back up the database before running. Safe to run more than once.
BEGIN;

ALTER TABLE core_loan
    ADD COLUMN IF NOT EXISTS current_schedule_version integer NOT NULL DEFAULT 1;

ALTER TABLE core_installment
    ADD COLUMN IF NOT EXISTS schedule_version integer NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS is_current boolean NOT NULL DEFAULT TRUE;

CREATE INDEX IF NOT EXISTS core_installment_is_current_idx
    ON core_installment (is_current);

-- Replace the legacy (loan_id, number) uniqueness with versioned uniqueness.
DO $$
DECLARE constraint_name text;
BEGIN
    FOR constraint_name IN
        SELECT c.conname
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE t.relname = 'core_installment'
          AND c.contype = 'u'
          AND n.nspname = current_schema()
          AND (
              SELECT array_agg(a.attname ORDER BY a.attname)
              FROM unnest(c.conkey) AS key(attnum)
              JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = key.attnum
          ) = ARRAY['loan_id', 'number']::name[]
    LOOP
        EXECUTE format('ALTER TABLE core_installment DROP CONSTRAINT %I', constraint_name);
    END LOOP;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'core_installment_loan_version_number_uniq'
          AND conrelid = 'core_installment'::regclass
    ) THEN
        ALTER TABLE core_installment
            ADD CONSTRAINT core_installment_loan_version_number_uniq
            UNIQUE (loan_id, schedule_version, number);
    END IF;
END $$;

COMMIT;
