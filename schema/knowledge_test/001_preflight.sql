\set ON_ERROR_STOP on
BEGIN READ ONLY;

DO $$
BEGIN
    IF current_database() <> 'yhct_db' THEN
        RAISE EXCEPTION 'Expected yhct_db';
    END IF;
    IF to_regnamespace('yhct_knowledge_test') IS NOT NULL THEN
        RAISE EXCEPTION 'yhct_knowledge_test already exists';
    END IF;
    IF to_regclass('yhct_gold.document') IS NULL
       OR to_regclass('yhct_gold.disease_syndrome') IS NULL
       OR to_regclass('yhct_gold.herbal_formula') IS NULL
       OR to_regclass('yhct_gold.herb') IS NULL
       OR to_regclass('yhct_ops.document_version_history') IS NULL THEN
        RAISE EXCEPTION 'Required Gold/Ops tables are missing';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM yhct_ops.document_version_history
        WHERE document_id = 'SRC-05' AND version = 'v1.0'
    ) THEN
        RAISE EXCEPTION 'Missing registered version for SRC-05 v1.0';
    END IF;
END $$;

SELECT current_database() AS database, 'yhct_knowledge_test' AS migration_target,
       'preflight_ok' AS state;
ROLLBACK;
